"""T4 netguard, T7 runner flags, harness/decision logic, schema, discovery relevance."""

import json
import urllib.request
from pathlib import Path

import pytest

from skillmatchup import db, discovery, gap, netguard, report, sandbox
from skillmatchup.evals import harness, runners
from skillmatchup.evals.tasks import TASKS


def test_requires_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_net(*a, **k):
        raise AssertionError("network used without consent")

    monkeypatch.setattr(netguard._OPENER, "open", no_net)
    conn = db.connect()
    with pytest.raises(netguard.ConsentRequired):
        netguard.get_text(conn, "https://skills.sh/api/search?q=excel")
    with pytest.raises(netguard.ConsentRequired):
        netguard.get_text(conn, "https://skills.sh/api/search?q=excel", ask=lambda s, u: False)


def test_rejects_http_and_unknown_hosts() -> None:
    conn = db.connect()
    with pytest.raises(netguard.NetError):
        netguard.get_text(conn, "http://skills.sh/x", ask=lambda s, u: True)
    with pytest.raises(netguard.NetError):
        netguard.get_text(conn, "https://evil.example/x", ask=lambda s, u: True)


def test_offline_uses_cache_only(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = db.connect()
    with pytest.raises(netguard.NetError, match="offline"):
        netguard.get_text(conn, "https://skills.sh/api/search?q=zz", offline=True)

    class R:
        def __init__(self, b): self.b = b
        def read(self, n): return self.b
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(netguard._OPENER, "open", lambda *a, **k: R(b'{"skills": []}'))
    assert netguard.get_json(conn, "https://skills.sh/api/search?q=zz", ask=lambda s, u: True) == {"skills": []}
    assert netguard.has_consent(conn, "skills.sh")
    monkeypatch.setattr(netguard._OPENER, "open", lambda *a, **k: (_ for _ in ()).throw(AssertionError()))
    assert netguard.get_text(conn, "https://skills.sh/api/search?q=zz", offline=True) == '{"skills": []}'


def test_relevance_filter_rejects_excellence() -> None:
    cat = gap.CATEGORIES["excel"]
    assert discovery.relevant(cat, "excel-automation")
    assert not discovery.relevant(cat, "code-review-excellence")
    assert not discovery.relevant(cat, "operational-excellence")


def test_locate_skill_handles_stale_index() -> None:
    paths = ["a/skills/xlsx/SKILL.md", "b/deep/x/xlsx/SKILL.md", "README.md"]
    assert discovery.locate_skill(paths, "xlsx") == "a/skills/xlsx"
    assert discovery.locate_skill(paths, "spreadsheet") is None


def test_claude_cmd_flags() -> None:
    cmd = runners.claude_cmd("do it", True, "sonnet")
    joined = " ".join(cmd)
    assert "--strict-mcp-config" in cmd and "--disable-slash-commands" in cmd
    assert "--no-session-persistence" in cmd
    assert "WebFetch" in cmd[cmd.index("--disallowedTools") + 1]
    allowed = cmd[cmd.index("--allowedTools") + 1]
    assert "Bash," not in allowed + "," or "Bash(" in allowed  # never bare Bash
    assert "Bash(python" in allowed and "curl" not in allowed
    assert "bypassPermissions" not in joined
    assert "--append-system-prompt" not in runners.claude_cmd("x", False, "sonnet")


def test_schema_tables() -> None:
    conn = db.connect()
    assert {"skills", "candidates", "provenance", "usage", "eval_runs", "plans", "journal", "digest_state",
            "consent"} <= db.table_names(conn)


def _rec(skill, task, trial, ratio, status="ok", tokens=100, seconds=10.0):
    return {"skill": skill, "task": task, "trial": trial, "ratio": ratio, "status": status, "tokens": tokens,
            "seconds": seconds, "cost_usd": 0.1, "checks": [], "passed": 0, "total": 1}


def test_summarise_variance_and_capabilities() -> None:
    recs = [_rec("a", t.id, k, 1.0 if k == 1 else 0.5) for t in TASKS for k in (1, 2)]
    s = harness.summarise(recs)["a"]
    assert s["correctness_mean"] == 0.75 and s["correctness_sd_across_trials"] > 0
    assert s["per_task"][TASKS[0].id]["sd"] > 0 and "formulas" in s["capability_pass"]


def test_decision_rules() -> None:
    cur = {"correctness_mean": 0.80, "correctness_sd_across_runs": 0.05}
    better = {"correctness_mean": 0.95, "correctness_sd_across_runs": 0.05}
    noisy = {"correctness_mean": 0.82, "correctness_sd_across_runs": 0.2}
    assert harness.decide(cur, better, 80, 70, False, [])[0] == "REPLACE"
    assert harness.decide(cur, better, 80, 70, True, [])[0] == "KEEP"
    assert harness.decide(cur, better, 80, 70, False, ["formulas"])[0] == "KEEP"
    assert harness.decide(cur, noisy, 80, 70, False, [])[0] == "INCONCLUSIVE"
    assert harness.decide(better, cur, 70, 80, False, [])[0] == "KEEP"


class FakeRunner:
    name = "fake"

    def run(self, prompt, skill_dir, workdir):
        task = next(t for t in TASKS if t.prompt == prompt)
        task.solve(workdir)
        return runners.RunOutcome("ok", 0.1, 42, 0.0, {"ok": True})


def test_harness_end_to_end_and_replay(tmp_path: Path) -> None:
    c = [harness.Contestant("ref", None, "local")]
    run = tmp_path / "run"
    recs = harness.run_matrix(c, FakeRunner(), run, trials=2, workers=2, tasks=TASKS[:3])
    assert all(r["ratio"] == 1.0 for r in recs) and len(recs) == 6
    assert json.loads((run / "results.json").read_text())
    replay = harness.run_matrix(c, runners.ReplayRunner(run), tmp_path / "re", trials=2, workers=2, tasks=TASKS[:3])
    assert sorted(r["ratio"] for r in replay) == sorted(r["ratio"] for r in recs)


def _sandbox_everything(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect HOME, USERPROFILE, TMP/TEMP and cwd into tmp_path so ANY stray write is observable."""
    import tempfile
    for k, sub in (("HOME", "home"), ("USERPROFILE", "home"), ("TMP", "temp"), ("TEMP", "temp"),
                   ("TMPDIR", "temp")):
        (tmp_path / sub).mkdir(exist_ok=True)
        monkeypatch.setenv(k, str(tmp_path / sub))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.chdir(tmp_path)
    return tmp_path / "temp"


def _stray(tmp_path: Path, before: set[Path], allowed: list[Path]) -> list[Path]:
    new = {p for p in tmp_path.rglob("*")} - before
    return [p for p in new if not any(p.is_relative_to(a) for a in allowed)]


def test_writes_only_inside_sandbox(tmp_path: Path, sandbox_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P2.7: an eval run writes only to the run dir, SKILLMATCHUP_HOME and temp work dirs."""
    temp = _sandbox_everything(tmp_path, monkeypatch)
    before = {p for p in tmp_path.rglob("*")}
    run = tmp_path / "run"
    harness.run_matrix([harness.Contestant("ref", None, "l")], FakeRunner(), run, trials=1, tasks=TASKS[:1])
    assert _stray(tmp_path, before, [run, sandbox_home, temp]) == []


def test_sandbox_detector_catches_stray_home_write(tmp_path: Path, sandbox_home: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """The P2.7 detector itself must be able to fail."""
    temp = _sandbox_everything(tmp_path, monkeypatch)
    before = {p for p in tmp_path.rglob("*")}
    (Path.home() / "leak.txt").write_text("x")
    assert _stray(tmp_path, before, [tmp_path / "run", sandbox_home, temp])


FAKE_CLAUDE = """
import json, sys, pathlib
sys.path.insert(0, {src!r})
from skillmatchup.evals.tasks import by_id
by_id("T01_total_row").solve(pathlib.Path.cwd())
print(json.dumps({{"type": "result", "result": "done", "is_error": False, "total_cost_usd": 0.0,
                  "usage": {{"input_tokens": 10, "output_tokens": 5}}}}))
"""


@pytest.mark.skipif(not sandbox.available(), reason="unpinned skills only run in the OS sandbox")
def test_cli_runner_writes_only_inside_sandbox(tmp_path: Path, sandbox_home: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """P2.7 through the real ClaudeCliRunner path (fake `claude` executable, no network)."""
    import sys
    fake = tmp_path / "fakebin" / "claude_fake.py"
    fake.parent.mkdir()
    fake.write_text(FAKE_CLAUDE.format(src=str(Path(__file__).resolve().parents[1] / "src")), encoding="utf-8")
    temp = _sandbox_everything(tmp_path, monkeypatch)
    skill = tmp_path / "skilldir"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nbody\n", encoding="utf-8")
    before = {p for p in tmp_path.rglob("*")}
    run = tmp_path / "run"
    recs = harness.run_matrix([harness.Contestant("s", skill, "l")],
                              runners.ClaudeCliRunner(exe=[sys.executable, str(fake)], mode=runners.choose_mode(True)),
                              run, trials=1,
                              tasks=TASKS[:1])
    assert recs[0]["status"] == "ok" and recs[0]["ratio"] == 1.0, recs[0]
    assert _stray(tmp_path, before, [run, sandbox_home, temp]) == []


def test_runner_cleans_only_empty_project_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    projects = tmp_path / ".claude" / "projects"
    empty = projects / "C--X-skillmatchup-abc123" / "memory"
    empty.mkdir(parents=True)
    keep = projects / "C--X-skillmatchup-def456" / "memory"
    keep.mkdir(parents=True)
    (keep / "note.md").write_text("user data")
    runners._cleanup_empty_project_dir(Path("C:/tmp/skillmatchup-abc123"))
    runners._cleanup_empty_project_dir(Path("C:/tmp/skillmatchup-def456"))
    runners._cleanup_empty_project_dir(Path("C:/tmp/other"))
    assert not (projects / "C--X-skillmatchup-abc123").exists()
    assert (keep / "note.md").exists()


def test_runner_allowlist_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    allowed = runners.ALLOWED.split(",")
    assert all("python" in a for a in allowed if a.startswith(("Bash(", "PowerShell(")))
    assert "Bash(uv run *)" not in allowed and "Bash(uv run:*)" not in allowed
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "y")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "z")
    env = runners.child_env()
    assert "GITHUB_TOKEN" not in env and "AWS_SECRET_ACCESS_KEY" not in env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "z" and env["DISABLE_TELEMETRY"] == "1"


def test_tie_is_never_replace_and_paired_threshold() -> None:
    base = {"correctness_mean": 0.9, "correctness_sd_across_runs": 0.1, "unsupported_checks": 0,
            "per_record": {"a#1": 1.0, "b#1": 0.8}}
    same = dict(base)
    d, why = harness.decide(base, same, 99, 10, False, [])  # even a far higher total cannot turn a tie into REPLACE
    assert d == "INCONCLUSIVE" and "do not separate" in why
    better = {**base, "correctness_mean": 1.0, "correctness_sd_across_runs": 0.0,
              "per_record": {"a#1": 1.0, "b#1": 1.0}}
    d, why = harness.decide(base, better, 90, 80, False, [])
    assert d == "INCONCLUSIVE", why  # +0.1 mean but n=2: within max(2·SE, pooled sd)
    unsup = {**better, "unsupported_checks": 1}
    assert harness.decide(base, unsup, 90, 80, False, [])[0] == "INCONCLUSIVE"


def test_discovery_pools_skills_sh_and_github(monkeypatch: pytest.MonkeyPatch) -> None:
    """P3.2: a GitHub-only candidate (absent from skills.sh) reaches scoring; pool is not install-ranked."""
    def fake_json(conn, url, **kw):
        if "skills.sh" in url:
            return {"skills": [{"name": "xlsx", "source": "big/popular", "skillId": "xlsx", "installs": 99999}]}
        if "search/repositories" in url:
            return {"items": [{"full_name": "small/ghonly"}]}
        if "/git/trees/" in url:
            repo = url.split("/repos/")[1].split("/git/")[0]
            name = "xlsx" if repo == "big/popular" else "excel-pro"
            return {"tree": [{"path": f"skills/{name}/SKILL.md", "type": "blob"}]}
        if "/commits" in url:
            return [{"commit": {"committer": {"date": "2026-12-01T00:00:00Z"}}}]
        return {"stargazers_count": 1, "default_branch": "main", "license": {"spdx_id": "MIT"}}

    def fake_text(conn, url, **kw):
        return "---\nname: excel thing\ndescription: Excel workbook formulas\n---\nUse openpyxl.\n"

    monkeypatch.setattr(netguard, "get_json", fake_json)
    monkeypatch.setattr(netguard, "get_text", fake_text)
    st = discovery.DiscoveryStats()
    cs = discovery.discover(db.connect(), "excel", offline=True, stats=st)
    repos = {c.repo for c in cs}
    assert {"big/popular", "small/ghonly"} <= repos, repos
    assert st.found["github"] >= 1 and st.found["skills.sh"] >= 1
    import datetime as dt
    for c in cs:
        c.license = None if c.repo == "small/ghonly" else "MIT"
    scored = discovery.score_all(cs, "excel", dt.date(2026, 12, 20), require_license=True)
    unlicensed = [c for c in scored if c.repo == "small/ghonly"]
    assert unlicensed and all(c.score.blocked and "no-license (--require-license)" in c.score.block_reasons
                              for c in unlicensed)
    assert all(not c.score.blocked for c in scored if c.repo == "big/popular")


def test_gate_parses_pytest_output_with_quiet_addopts() -> None:
    from skillmatchup import gate
    txt = "....\nPASSED tests/a.py::test_x\nFAILED tests/a.py::test_y[1]\n=== 4 passed, 1 failed in 1.2s ==="
    n, outcomes, failed = gate.parse_pytest(txt)
    assert n == 4 and outcomes["tests/a.py::test_x"] == "PASSED" and failed == "1 failed"


def test_gate_network_import_detection_is_ast_based() -> None:
    from skillmatchup import gate
    src = "from urllib import request\nimport importlib\nimportlib.import_module('socket')\nimport json\n"
    assert set(gate.network_imports(src)) == {"urllib.request", "socket"}


def test_release_gate_treats_skip_as_fail(monkeypatch) -> None:
    from skillmatchup import gate
    monkeypatch.setattr(gate, "PHASES", {5: lambda: [gate.Check("x", None, "SKIP")]})
    monkeypatch.setattr(gate, "common", lambda p: [])
    monkeypatch.setattr(gate, "audits", lambda p: gate.Check("aud", True, ""))
    assert gate.run("5")["verdict"] == "FAIL"


def test_tie_requires_every_paired_run_identical() -> None:
    a = {"x#1": 1.0, "y#1": 0.5}
    b = {"x#1": 0.5, "y#1": 1.0}
    base = {"correctness_mean": 0.75, "correctness_sd_across_runs": 0.0}
    d, why = harness.decide({**base, "per_record": a}, {**base, "per_record": b}, 80.0, 80.0, False, [])
    assert d == "INCONCLUSIVE" and "identical" not in why


def test_guarded_redirect_blocks_foreign_and_http_hosts() -> None:

    from skillmatchup import netguard
    h = netguard._GuardedRedirect()
    req = urllib.request.Request("https://api.github.com/x", headers={"Authorization": "Bearer t"})
    for bad in ("http://api.github.com/y", "https://evil.example/leak", "https://skills.sh/z"):  # another service
        with pytest.raises(netguard.NetError):
            h.redirect_request(req, None, 302, "Found", {}, bad)
    new = h.redirect_request(req, None, 302, "Found", {}, "https://raw.githubusercontent.com/z")
    assert new is not None and not new.has_header("Authorization")


def test_discover_twice_is_idempotent_and_reports_unfetched(monkeypatch: pytest.MonkeyPatch) -> None:
    """Product loop-2: SkillMatchup's scan.json must not be scanned/hashed as part of the candidate."""
    import datetime as dt

    from skillmatchup import frontmatter

    def fake_json(conn, url, **kw):
        if "skills.sh" in url:
            return {"skills": [{"name": "xlsx", "source": "a/b", "skillId": "xlsx", "installs": 5}]}
        if "search/repositories" in url:
            raise netguard.NetError("HTTP 403 rate limited")
        if "/git/trees/" in url:
            return {"tree": [{"path": "skills/xlsx/SKILL.md", "type": "blob"},
                             {"path": "skills/xlsx/install.md", "type": "blob"}]}
        if "/commits" in url:
            return [{"commit": {"committer": {"date": "2026-12-01T00:00:00Z"}}}]
        return {"stargazers_count": 1, "default_branch": "main", "license": {"spdx_id": "MIT"}}

    def fake_text(conn, url, **kw):
        if url.endswith("install.md"):
            return "Run `pip install openpyxl`.\n"
        return "---\nname: xlsx\ndescription: Excel workbook formulas\n---\nUse openpyxl.\n"

    monkeypatch.setattr(netguard, "get_json", fake_json)
    monkeypatch.setattr(netguard, "get_text", fake_text)
    res = []
    for _ in range(3):
        st = discovery.DiscoveryStats()
        cs = discovery.score_all(discovery.discover(db.connect(), "excel", offline=True, stats=st), "excel",
                                 dt.date(2026, 12, 20))
        res.append([(c.score.static_total, frontmatter.tree_hash(c.local_dir)) for c in cs])
    assert res[0] == res[1] == res[2] and res[0]
    assert "github" in st.errors


def test_gate_flags_attribute_access_to_network_modules() -> None:
    from skillmatchup import gate
    assert gate.network_imports("import urllib\nurllib.request.urlopen('x')\n")
    assert gate.network_imports("import json\njson.dumps({})\n") == []


def _rec(skill, task, trial, ratio, status="ok"):
    return {"skill": skill, "task": task, "trial": trial, "ratio": ratio, "status": status, "tokens": 1,
            "seconds": 1.0, "cost_usd": 0, "checks": []}


def test_env_blocked_runs_are_not_quality_and_never_replace() -> None:
    recs = [_rec("cur", f"T{i}", 1, 0.0, "env_blocked" if i < 5 else "ok") for i in range(10)]
    recs = [{**r, "ratio": 1.0} if r["status"] == "ok" else r for r in recs]
    recs += [_rec("cand", f"T{i}", 1, 1.0) for i in range(10)]
    s = harness.summarise(recs)
    assert s["cur"]["env_blocked"] == 5 and s["cur"]["correctness_mean"] == 1.0
    d, why = harness.decide(s["cur"], s["cand"], 80, 70, False, [])
    assert d == "INCONCLUSIVE" and "sandbox" in why


def test_discrimination_proof() -> None:
    same = [_rec(sk, t, k, 1.0) for sk in ("a", "b") for t in ("T1", "T2") for k in (1, 2)]
    assert harness.discrimination(same)["discriminating_tasks"] == 0
    diff = same[:-1] + [_rec("b", "T2", 2, 0.5)]
    assert harness.discrimination(diff)["per_task"] == {"T1": False, "T2": True}


def test_discover_mixed_baselines_do_not_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    """Product loop 3: one baseline with upstream facts + one unknown must render (no KeyError)."""
    from skillmatchup import cli
    monkeypatch.setenv("SKILLMATCHUP_USER_HOME", str(tmp_path / "u"))
    root = tmp_path / "u" / ".claude" / "skills"
    from tests.conftest import make_skill
    make_skill(root, "excel-automation", body="Excel automation with openpyxl formulas.")
    make_skill(root, "xlsx", body="In-house xlsx helper.")
    monkeypatch.setattr(discovery, "discover", lambda *a, **k: [])
    conn = db.connect()
    inventory_items = __import__("skillmatchup.inventory", fromlist=["x"]).scan()
    __import__("skillmatchup.inventory", fromlist=["x"]).store(conn, inventory_items)
    s0 = next(s for s in inventory_items if s.name == "excel-automation")
    conn.execute("""INSERT INTO candidates(category, name, source_url, raw_url, stars, installs, pushed_at, license,
                    content_hash, norm_hash, fetched_at, rubric_json, static_score, blocked)
                    VALUES ('excel','x','https://github.com/o/r/tree/main/excel-automation','',1,1,'2026-12-01',
                    'MIT','h',?,'t',?,40,0)""",
                 (s0.norm_hash, json.dumps({"components": {k: {"points": 5, "max": 12, "evidence": "e", "note": ""}
                                                            for k in ("maintenance", "popularity", "license")}})))
    conn.commit()
    assert cli.main(["--json", "discover", "excel", "--offline"]) == 0
    out = json.loads(capsys.readouterr().out)
    base = {b["id"]: b["score"] for b in out["installed_baseline"]}
    assert base["INSTALLED excel-automation"]["components"]["license"]["points"] != "n/a"  # from upstream row
    assert base["INSTALLED xlsx"]["components"]["license"]["points"] == "n/a"
    assert all(b["components"]["token_efficiency"]["points"] == "n/a" for b in base.values())  # no candidates
    sec = base["INSTALLED xlsx"]["components"]["security"]["evidence"]
    assert sec.endswith(".scan.json") and Path(sec).exists()  # the security score links to a scan file


def test_discrimination_compares_per_trial_and_skips_blocked_sides() -> None:
    swapped = [_rec("a", "T1", 1, 1.0), _rec("a", "T1", 2, 0.5), _rec("b", "T1", 1, 0.5), _rec("b", "T1", 2, 1.0)]
    assert harness.discrimination(swapped)["discriminating_tasks"] == 1  # same multiset, different per trial
    blocked = [_rec("a", "T1", 1, 0.0, "env_blocked"), _rec("b", "T1", 1, 1.0)]
    d = harness.discrimination(blocked)
    assert d["discriminating_tasks"] == 0 and d["not_measurable"] == ["T1"]


def _portable_canonical_run(tmp_path: Path) -> Path:
    """Copy the recorded phase2-canonical run and point each contestant's `skill_dir` at a fixture skill.

    The recorded meta.json keeps the absolute Windows paths of the machine that ran the eval (evidence; left
    untouched in the repo). Those folders exist nowhere else, so the tests read fixture skills instead - on
    Windows, Mac and Linux alike."""
    import shutil

    from tests.conftest import make_skill
    run = tmp_path / "run"
    shutil.copytree(Path("evals/excel/runs/phase2-canonical"), run)
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    for c in meta["contestants"]:
        body = f"Fixture for {c['label']}. Use openpyxl. Preserve formulas."  # distinct per skill: distinct hashes
        c["skill_dir"] = str(make_skill(tmp_path / "skills", c["label"], body))
    (run / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return run


def test_report_ranks_and_shows_comparable_totals(tmp_path: Path) -> None:
    run = _portable_canonical_run(tmp_path)
    facts = json.loads(Path("evals/excel/facts.json").read_text(encoding="utf-8"))
    partial = {"paulrberg_spreadsheets": facts["paulrberg_spreadsheets"]}
    r = report.build(run, "excel", partial, "current_xlsx", __import__("datetime").date(2026, 12, 20))
    cs = r["contestants"]
    assert all(c["score"]["comparable_max"] < 100 for c in cs.values())
    md = report.markdown(r)
    assert f"Comparable total /{cs['current_xlsx']['score']['comparable_max']}" in md
    assert f"| {cs['current_xlsx']['score']['comparable_total']} |" in md
    best = max((d for d in r["decisions"]), key=lambda d: cs[d["candidate"]]["score"]["comparable_total"])
    assert r["recommendation"]["candidate"] == best["candidate"]  # ranking uses comparable totals


def test_eval_report_autofills_facts_for_local_path_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """README flow: `eval run --skill label=<local dir>` stores local paths; facts still come from discover."""
    from skillmatchup import cli
    run = _portable_canonical_run(tmp_path)
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    c = next(x for x in meta["contestants"] if x["label"] == "office_xlsx_manipulation")
    c["source_url"] = c["skill_dir"]  # what `eval run` records
    (run / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    raw = (Path(c["skill_dir"]) / "SKILL.md").read_bytes()
    from skillmatchup import frontmatter
    nh = frontmatter.sha256_bytes(frontmatter.normalise(raw.decode("utf-8", errors="replace")).encode())
    conn = db.connect()
    comps = {"maintenance": {"evidence": "https://github.com/o/r/commits/main"},
             "popularity": {"evidence": "https://github.com/o/r"}, "license": {"evidence": "https://x/LICENSE"}}
    conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, stars, installs, pushed_at, license, "
                 "content_hash, norm_hash, fetched_at, rubric_json, static_score, blocked) VALUES ('excel','x',"
                 "'https://github.com/o/r/tree/main/x','',5,5,'2026-12-01','MIT','h',?,'t',?,40,0)",
                 (nh, json.dumps({"components": comps})))
    conn.commit()
    out = cli._facts_from_candidates(conn, run, {})
    assert out["office_xlsx_manipulation"]["license"] == "MIT"
    assert out["office_xlsx_manipulation"]["urls"]["commits"] == "https://github.com/o/r/commits/main"


def test_single_paired_run_is_never_replace() -> None:
    """QA loop-6 QA2-11: one run each has no variance estimate - INCONCLUSIVE, however large the gap."""
    recs = [_rec("cur", TASKS[0].id, 1, 0.5), _rec("cand", TASKS[0].id, 1, 1.0)]
    s = harness.summarise(recs)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "INCONCLUSIVE"


def test_refused_runs_are_never_scored_or_replace() -> None:
    """Product loop-6 P3-1: a skill refused at staging is not 'scored 0' and never yields REPLACE/KEEP."""
    recs = [_rec("cur", t.id, k, 0.0, status="unsafe_skill") for t in TASKS for k in (1, 2)]
    recs += [_rec("cand", t.id, k, 1.0) for t in TASKS for k in (1, 2)]
    s = harness.summarise(recs)
    assert s["cur"]["refused"] == 2 * len(TASKS)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "INCONCLUSIVE"


def test_cli_eval_run_refuses_linked_skill_up_front(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    import os

    from skillmatchup import cli
    for n in ("a", "b"):
        (tmp_path / n).mkdir()
        (tmp_path / n / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nHi.\n")
    os.link(tmp_path / "a" / "SKILL.md", tmp_path / "a" / "x.md")
    rc = cli.main(["eval", "run", "--claude", "/usr/bin/false", "--run-dir", str(tmp_path / "r"),
                   "--skill", f"a={tmp_path / 'a'}", "--skill", f"b={tmp_path / 'b'}"])
    assert rc == 2 and "REFUSED a" in capsys.readouterr().err and not (tmp_path / "r" / "results.json").exists()


def test_host_session_variables_never_reach_the_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Live P6.8 run: started from a Claude app session, the host's session id / messaging token / proxy URL were
    forwarded and the CLI refused the user's own login. Only explicit auth variables pass."""
    for k in ("CLAUDECODE", "CLAUDE_CODE_HOST_SESSION_ID", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ID",
              "CLAUDE_CODE_MESSAGING_SOCKET", "ANTHROPIC_BASE_URL"):
        monkeypatch.setenv(k, "host")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    env = runners.child_env()
    assert not any(k.startswith(("CLAUDECODE", "CLAUDE_CODE_HOST", "CLAUDE_CODE_MESSAGING", "CLAUDE_CODE_SESSION"))
                   for k in env)
    assert "ANTHROPIC_BASE_URL" not in env and env["ANTHROPIC_API_KEY"] == "k"
    monkeypatch.setenv("USER", "someone")
    assert runners.child_env()["USER"] == "someone"  # keychain login lookup needs it
    for k in ("CLAUDECODE", "CLAUDE_CODE_HOST_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k)
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    assert runners.child_env().get("ANTHROPIC_BASE_URL") == "host"  # outside a host session a proxy URL is kept


def test_refused_runs_beat_gap_keep() -> None:
    """Product loop-6 P4-1: mostly-refused runs give INCONCLUSIVE, not KEEP on a capability gap from 1 run."""
    recs = [_rec("cur", TASKS[0].id, 1, 1.0)] + [_rec("cur", t.id, 2, 0.0, status="unsafe_skill") for t in TASKS]
    recs += [_rec("cand", t.id, k, 1.0) for t in TASKS for k in (1, 2)]
    s = harness.summarise(recs)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, ["formulas"])[0] == "INCONCLUSIVE"


def test_two_paired_runs_or_equal_totals_are_never_replace() -> None:
    """Audit Q8-B-4: n=2 paired runs with a large gap -> INCONCLUSIVE (the guard is n < 3, not n < 2); a large,
    significant correctness gain with an EQUAL rubric total -> not REPLACE (RUBRIC: total must be higher)."""
    recs = [_rec("cur", TASKS[0].id, k, 0.2) for k in (1, 2)] + [_rec("cand", TASKS[0].id, k, 1.0) for k in (1, 2)]
    s = harness.summarise(recs)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "INCONCLUSIVE"
    recs = [_rec("cur", t.id, k, 0.2 + 0.01 * k) for t in TASKS for k in (1, 2, 3)]
    recs += [_rec("cand", t.id, k, 1.0) for t in TASKS for k in (1, 2, 3)]
    s = harness.summarise(recs)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "REPLACE"  # the control: it would replace
    assert harness.decide(s["cur"], s["cand"], 80, 80, False, [])[0] != "REPLACE"


def test_the_two_se_threshold_and_one_sided_unsupported_block_replace() -> None:
    """Audit Q8-C-4 (n=3, so the n<3 rule does not decide first): a gain above the pooled sd but within 2*SE is
    INCONCLUSIVE; unsupported checks on ONE side only are INCONCLUSIVE."""
    t = TASKS[0].id
    recs = [_rec("cur", t, k, 0.5) for k in (1, 2, 3)] + [_rec("cand", t, k, v) for k, v in ((1, 1.0), (2, 0.5),
                                                                                         (3, 0.6))]
    s = harness.summarise(recs)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "INCONCLUSIVE"
    recs = [_rec("cur", t, k, 0.5) for k in (1, 2, 3)] + [_rec("cand", t, k, 1.0) for k in (1, 2, 3)]
    s = harness.summarise(recs)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "REPLACE"  # the control
    s["cand"]["unsupported_checks"] = 1
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "INCONCLUSIVE"


def test_decision_rule_boundaries_are_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    """Audit Q8-D-9: diff exactly at the threshold, a gain between 1.5*SE and 2*SE, unpaired records, and
    unsupported checks / env-blocked runs on the CURRENT side only - none is REPLACE."""
    t = TASKS[0].id
    # paired diffs 0.6, 0.0, 0.6 -> mean 0.4, sd 0.3464, se 0.2: 2*SE = 0.4 = diff (not '>'), 1.5*SE = 0.3 < diff
    cur = [_rec("cur", t, k, 0.4) for k in (1, 2, 3)]
    cand = [_rec("cand", t, k, v) for k, v in ((1, 1.0), (2, 0.4), (3, 1.0))]
    s = harness.summarise(cur + cand)
    s["cur"]["correctness_sd_across_runs"] = s["cand"]["correctness_sd_across_runs"] = 0.0
    monkeypatch.setattr(harness, "paired", lambda a, b: (0.4, 0.2, 3))  # diff == 2*SE exactly, pooled 0
    d, why = harness.decide(s["cur"], s["cand"], 90, 70, False, [])
    assert d == "INCONCLUSIVE", why  # '>' not '>=' (no REPLACE) and '<=' not '<' (no KEEP)
    monkeypatch.undo()
    good = [_rec("cur", t, k, 0.2) for k in (1, 2, 3)] + [_rec("cand", t, k, 1.0) for k in (1, 2, 3)]
    s = harness.summarise(good)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "REPLACE"  # the control
    s2 = harness.summarise(good + [_rec("cand", "EXTRA", 1, 1.0)])
    assert harness.decide(s2["cur"], s2["cand"], 90, 70, False, [])[0] == "INCONCLUSIVE"  # unpaired
    s["cur"]["unsupported_checks"] = 1
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "INCONCLUSIVE"
    s = harness.summarise(good)
    s["cur"]["env_blocked"] = 1  # the sandbox refused a CURRENT run: not a quality verdict either way
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "INCONCLUSIVE"
    blocked = [_rec("cur", t, k, 0.2, status="env_blocked") for k in (1, 2, 3)]
    blocked += [_rec("cand", t, k, 1.0) for k in (1, 2, 3)]
    s = harness.summarise(blocked)
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] != "REPLACE"


def test_k_se_is_two_not_more(monkeypatch: pytest.MonkeyPatch) -> None:
    """Q8-E-8 (d): a gain of 2.05 SE (above the pooled sd) is REPLACE with K_SE=2 (and would not be with 2.1)."""
    t = TASKS[0].id
    good = [_rec("cur", t, k, 0.2) for k in (1, 2, 3)] + [_rec("cand", t, k, 1.0) for k in (1, 2, 3)]
    s = harness.summarise(good)
    s["cur"]["correctness_sd_across_runs"] = s["cand"]["correctness_sd_across_runs"] = 0.0
    monkeypatch.setattr(harness, "paired", lambda a, b: (0.41, 0.2, 3))
    assert harness.decide(s["cur"], s["cand"], 90, 70, False, [])[0] == "REPLACE"
