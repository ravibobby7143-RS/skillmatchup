"""`skillmatchup gate --phase N`: PASS/FAIL JSON + human report. Green gate = phase done.

The gate never runs the live LLM runner; it re-scores recorded eval outputs with the
replay runner so the deterministic checks are re-verified offline.
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_RUN = ROOT / "evals" / "excel" / "runs" / "phase2-canonical"
AUDITORS = ("architect", "security", "qa", "product")
MIN_TESTS = {1: 10, 2: 40, 3: 55, 4: 65, 5: 65, 6: 450, 7: 600, 8: 690, 9: 1180, 10: 1350, 11: 1700, 12: 1700, 13: 1860,
             14: 2050, 15: 2200}


@dataclass
class Check:
    id: str
    ok: bool | None  # None = SKIP
    detail: str = ""


def _run(cmd: list[str], timeout: int = 900, env: dict[str, str] | None = None) -> tuple[int, str]:
    cp = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                        timeout=timeout, check=False, env=env)
    return cp.returncode, (cp.stdout + cp.stderr)


def _py(*args: str) -> list[str]:
    return [sys.executable, "-m", *args]


_PYTEST: dict[str, Any] = {}


def parse_pytest(txt: str) -> tuple[int, dict[str, str], str | None]:
    """(passed count, {node id: outcome} from -rA, failure summary). Robust to addopts (-q is forced via -o)."""
    m = re.search(r"(\d+) passed", txt)
    # a parametrised name may hold spaces: `t.py::test_x[no route]`
    outcomes = {mm.group(2): mm.group(1) for mm in re.finditer(
        r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL) (\S+?\[.*?\](?= - |$)|\S+)", txt, re.M)}
    failed = re.search(r"(\d+) (failed|errors?)\b", txt)
    return (int(m.group(1)) if m else 0), outcomes, (failed.group(0) if failed else None)


def pytest_run() -> dict[str, Any]:
    if not _PYTEST:
        import os
        import tempfile
        env = dict(os.environ)
        for var, args in (("UV_CACHE_DIR", ["cache", "dir"]), ("UV_PYTHON_INSTALL_DIR", ["python", "dir"])):
            uv = shutil.which("uv")
            if var not in env and uv:  # keep uv's own cache and Pythons where they are
                env[var] = subprocess.run([uv, *args], capture_output=True, text=True, check=False).stdout.strip()
        with tempfile.TemporaryDirectory(prefix="skillmatchup-emptyhome-") as empty:
            # the suite runs with an EMPTY home: a test that reads this machine's own files fails here, not only on
            # every other machine (audit P8-B-1)
            env["HOME"] = env["USERPROFILE"] = empty
            rc, txt = _run([sys.executable, "scripts/test_parts.py", "-rA"], env=env)
        n, outcomes, failed = parse_pytest(txt)
        _PYTEST.update(rc=rc, n=n, outcomes=outcomes, failed=failed)
    return _PYTEST


def _deepest(detail: str) -> str:
    """The innermost failing check of a nested phase check, whole (audit P8-B-4: it was cut mid-word)."""
    while "; failing: " in detail:
        detail = detail.split("; failing: ", 1)[1]
    return detail[:400]


def nodes_passed(label: str, ids: list[str]) -> Check:
    """Every listed test id (or every parametrisation of it) must have PASSED in this gate's pytest run."""
    res = pytest_run()["outcomes"]
    bad = []
    for i in ids:
        hits = [o for k, o in res.items() if k == i or k.startswith(i + "[")]
        if not hits or any(o != "PASSED" for o in hits):
            bad.append(i)
    return Check(label, bool(ids) and not bad, f"{len(ids) - len(bad)}/{len(ids)} named tests passed"
                 + (f"; missing/failed: {bad[:4]}" if bad else ""))


ONLINE = False  # set by `gate --online`: pip-audit sends package names+versions to PyPI's vulnerability service


def common(phase: int) -> list[Check]:
    out: list[Check] = []
    r = pytest_run()
    out.append(Check("G0.1 pytest", r["rc"] == 0 and r["n"] >= MIN_TESTS[phase] and not r["failed"],
                     f"{r['n']} passed (min {MIN_TESTS[phase]}); rc={r['rc']}"
                     + (f"; {r['failed']}" if r["failed"] else "")))
    rc, txt = _run(_py("ruff", "check"))  # the whole repository, as the frozen criterion says (audit Q8-E-6)
    out.append(Check("G0.2 ruff", rc == 0, txt.strip().splitlines()[-1] if txt.strip() else ""))
    rc, txt = _run(_py("mypy"))
    out.append(Check("G0.3 mypy --strict", rc == 0, txt.strip().splitlines()[-1] if txt.strip() else ""))
    from . import security
    f = security.scan_dir(ROOT, security.SECRET_RULES, skip=security.SELF_SKIP)
    out.append(Check("G0.4 secret scan", not f, f"{len(f)} findings" + (f": {f[0].file}" if f else "")))
    if not ONLINE:
        out.append(Check("G0.5 pip-audit", None, "SKIP: needs `gate --online` (sends package names+versions to "
                                                 "PyPI); a release verdict (phase 5 and later, all) requires it"))
    elif shutil.which("pip-audit") or _run(_py("pip_audit", "--version"))[0] == 0:
        rc, txt = _run(_py("pip_audit", "--progress-spinner", "off", "--skip-editable"), timeout=300)
        if "No known vulnerabilities" in txt or rc == 0:
            out.append(Check("G0.5 pip-audit", True, "no known vulnerabilities"))
        elif re.search(r"(ConnectionError|Max retries|Name or service|getaddrinfo)", txt):
            out.append(Check("G0.5 pip-audit", None, "SKIP: offline"))
        else:
            out.append(Check("G0.5 pip-audit", False, txt.strip()[-300:]))
    else:
        out.append(Check("G0.5 pip-audit", None, "SKIP: pip-audit not installed"))
    bad: list[str] = []
    net: list[str] = []
    for p in (ROOT / "src").rglob("*.py"):
        t = p.read_text(encoding="utf-8")
        bad += [f"{p.name}:{x}" for x in dangerous_calls(t)]
        if p.name != "netguard.py":
            net += [f"{p.name}:{m}" for m in network_imports(t)]
    out.append(Check("G0.6 no eval/exec/shell", not bad, ", ".join(bad)))
    out.append(Check("G0.7 network only via netguard", not net, ", ".join(net)))
    return out


def dangerous_calls(src: str) -> list[str]:
    """Token-based (ignores strings/comments): eval(, exec(, os.system(, shell=True."""
    import io
    import tokenize

    toks = [t for t in tokenize.generate_tokens(io.StringIO(src).readline)
            if t.type not in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)]
    found = []
    for i, t in enumerate(toks[:-1]):
        nxt = toks[i + 1]
        prev = toks[i - 1] if i else None
        if t.type == tokenize.NAME and t.string in ("eval", "exec") and nxt.string == "(" and \
                not (prev and prev.string in (".", "def")):
            found.append(f"{t.string}( line {t.start[0]}")
        if t.string == "shell" and nxt.string == "=" and i + 2 < len(toks) and toks[i + 2].string == "True":
            found.append(f"shell=True line {t.start[0]}")
        if t.string == "os" and nxt.string == "." and i + 2 < len(toks) and toks[i + 2].string == "system":
            found.append(f"os.system line {t.start[0]}")
    return found


def audits(phase: int) -> Check:
    adir = ROOT / "audits" / f"phase{phase}"
    verdicts = {}
    for a in AUDITORS:
        fp = adir / f"{a}.json"
        try:
            verdicts[a] = json.loads(fp.read_text(encoding="utf-8")).get("verdict")
        except (OSError, json.JSONDecodeError):
            verdicts[a] = None
    return Check("G0.8 four auditors PASS", all(v == "PASS" for v in verdicts.values()), json.dumps(verdicts))


def _git_tracked(paths: list[str]) -> list[str]:
    rc, txt = _run(["git", "ls-files", *paths])
    tracked = set(txt.split())
    return [p for p in paths if p not in tracked]


def phase1() -> list[Check]:
    from . import db, rubric
    docs = ["docs/ARCHITECTURE.md", "docs/RUBRIC.md", "docs/DATA_MODEL.md", "docs/THREAT_MODEL.md"]
    untracked = _git_tracked(docs)
    total = sum(rubric.STATIC_WEIGHTS.values()) + sum(rubric.EVAL_WEIGHTS.values())
    with tempfile.TemporaryDirectory() as td:
        conn = db.connect(Path(td) / "t.db")
        tables = db.table_names(conn)
        conn.close()
    dm = (ROOT / "docs/DATA_MODEL.md").read_text(encoding="utf-8")
    named = set(re.findall(r"^\| `(\w+)` \|", dm, re.M))
    tm = (ROOT / "docs/THREAT_MODEL.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (T\d+) \|(.*)$", tm, re.M)
    ids = sorted({i for _, rest in rows for i in re.findall(r"`(tests/[\w/]+\.py::\w+)`", rest)})
    unmapped = [t for t, rest in rows if not re.search(r"`tests/[\w/]+\.py::\w+`", rest)]
    return [
        Check("P1.1 docs committed", not untracked, f"untracked: {untracked}" if untracked else ""),
        Check("P1.2 rubric = 100, popularity <= 10", total == 100 and rubric.STATIC_WEIGHTS["popularity"] <= 10,
              f"total={total}"),
        Check("P1.3 schema has DATA_MODEL tables", named <= tables, f"missing {named - tables}"),
        Check("P1.4a >= 8 threats, each mapped to a test id", len(rows) >= 8 and not unmapped,
              f"{len(rows)} threats; unmapped {unmapped}"),
        nodes_passed("P1.4b every threat-model test id exists and passes", ids),
    ]


def phase2() -> list[Check]:
    from .evals import harness, runners, tasks
    from .evals.checks import Ctx
    per_task: dict[str, set[str]] = {}
    with tempfile.TemporaryDirectory() as td:
        for t in tasks.TASKS:
            d = Path(td) / t.id
            d.mkdir()
            t.build(d)
            t.solve(d)
            per_task[t.id] = {r.family for r in t.check(Ctx(d / "out.xlsx"))}
    thin = [k for k, v in per_task.items() if len(v) < 3]
    out = [Check("P2.1 ten tasks, >=3 families each (measured on reference results), all 4 overall",
                 len(tasks.TASKS) == 10 and not thin and set().union(*per_task.values()) >=
                 {"formula", "values", "formatting", "integrity"}, f"{len(tasks.TASKS)} tasks; <3 families: {thin}"),
           nodes_passed("P2.2 every checker has a passing positive and a failing negative", [
               "tests/test_checks.py::test_known_good_passes",
               "tests/test_checks.py::test_every_checker_has_failing_negative",
               "tests/test_checks.py::test_every_checker_is_covered_by_a_negative"]),
           nodes_passed("P2.3 safe evaluator, typed Unsupported", [
               "tests/test_fxeval.py::test_no_python_eval",
               "tests/test_fxeval.py::test_unsupported_is_typed_not_guessed",
               "tests/test_checks.py::test_unsupported_checks_are_excluded_not_failed"]),
           nodes_passed("P2.7 writes only inside sandbox (detector proven able to fail)", [
               "tests/test_netguard_runners_harness.py::test_writes_only_inside_sandbox",
               "tests/test_netguard_runners_harness.py::test_cli_runner_writes_only_inside_sandbox",
               "tests/test_netguard_runners_harness.py::test_sandbox_detector_catches_stray_home_write"]),
           nodes_passed("P2.8 provenance exact/fuzzy/one-time confirm", [
               "tests/test_provenance_inventory.py::test_exact_match_ignores_whitespace_and_crlf",
               "tests/test_provenance_inventory.py::test_fuzzy_match_on_edited_copy",
               "tests/test_provenance_inventory.py::test_one_time_confirmation_is_stored_and_reused"])]
    res = CANONICAL_RUN / "results.json"
    if not res.exists():
        return [*out, Check("P2.4 real run recorded", False, f"missing {res}")]
    recs: list[dict[str, Any]] = json.loads(res.read_text(encoding="utf-8"))
    skills = {r["skill"] for r in recs}
    per = {(r["skill"], r["task"]) for r in recs}
    trials = {r["trial"] for r in recs}
    by_cell: dict[tuple[str, str], set[int]] = {}
    for r in recs:
        by_cell.setdefault((r["skill"], r["task"]), set()).add(r["trial"])
    meta0 = json.loads((CANONICAL_RUN / "meta.json").read_text(encoding="utf-8"))
    srcs = [str(c.get("source_url", "")) for c in meta0["contestants"]]
    mixed = any(u.startswith("installed:") for u in srcs) and any(u.startswith("https://github.com/") for u in srcs)
    out.append(Check("P2.4 real run: installed vs GitHub skills x 10 tasks x >=2 trials in every (skill, task)",
                     len(skills) >= 2 and len(per) >= 10 * len(skills) and mixed
                     and all(len(v) >= 2 for v in by_cell.values())
                     and all((CANONICAL_RUN / r["skill"] / r["task"] / f"t{r['trial']}" / "agent.json").exists()
                             for r in recs),
                     f"skills={sorted(skills)} trials={sorted(trials)} records={len(recs)}"))
    meta = json.loads((CANONICAL_RUN / "meta.json").read_text(encoding="utf-8"))
    contestants = [harness.Contestant(c["label"], None, c["source_url"]) for c in meta["contestants"]]
    with tempfile.TemporaryDirectory() as td:
        replay = harness.run_matrix(contestants, runners.ReplayRunner(CANONICAL_RUN), Path(td),
                                    trials=max(trials), workers=4)
    def sig(r: dict[str, Any]) -> tuple[float, tuple[tuple[str, bool], ...], str | None]:
        return (round(float(r["ratio"]), 9), tuple((c["name"], bool(c["ok"])) for c in r["checks"]),
                r.get("output_sha256"))
    rec_map = {(r["skill"], r["task"], r["trial"]): sig(r) for r in recs}
    mism = [(x["skill"], x["task"], x["trial"]) for x in replay
            if rec_map.get((x["skill"], x["task"], x["trial"])) != sig(x)]
    out.append(Check("P2.4b replay reproduces recorded ratio, per-check results and output hashes", not mism,
                     f"mismatches {mism[:3]}"))
    rep = CANONICAL_RUN / "report.json"
    ok5 = rep.exists()
    rec_ok = False
    if ok5:
        r = json.loads(rep.read_text(encoding="utf-8"))
        ok5 = all("correctness_sd_across_runs" in c["eval"] and "per_task" in c["eval"] and
                  all(comp.get("evidence") for comp in c["score"]["components"].values())
                  for c in r["contestants"].values())
        rec = r.get("recommendation") or {}
        rec_ok = rec.get("decision") in ("KEEP", "REPLACE", "INCONCLUSIVE")
        if rec.get("decision") == "REPLACE":
            c = r["contestants"][rec["candidate"]]
            rec_ok = not c["score"]["blocked"] and not c["gap_missing_required"]
    out.append(Check("P2.5 report with variance + evidence", ok5, str(rep)))
    out.append(Check("P2.6 recommendation valid", rec_ok, ""))
    out.append(nodes_passed("P2.6b decision rules (blocked/missing/tie/threshold)", [
        "tests/test_netguard_runners_harness.py::test_decision_rules",
        "tests/test_netguard_runners_harness.py::test_tie_is_never_replace_and_paired_threshold"]))
    return out


def phase3() -> list[Check]:
    from . import gap
    cats = set(gap.CATEGORIES)
    need = {"coding", "memory", "finance", "design", "data", "automation", "excel"}
    hyg = ROOT / "evals" / "machine" / "hygiene.json"
    hyg_ok, detail = False, f"missing {hyg} (run `skillmatchup hygiene --out {hyg.relative_to(ROOT)}`)"
    if hyg.exists():
        h = json.loads(hyg.read_text(encoding="utf-8"))
        hyg_ok = all(k in h for k in ("duplicates", "unused_90d", "token_budget", "usage_coverage")) and h["skills"] > 0
        detail = f"{h.get('skills')} skills, generated {h.get('generated')}"
        if not h.get("skills"):  # audit P8-C-1: say what to do
            detail += (" - no installed skills were found: P3.5 needs a report of a machine with at least one skill;"
                       " run `skillmatchup hygiene --out evals/machine/hygiene.json` there (or point"
                       " SKILLMATCHUP_USER_HOME at a home whose ~/.claude/skills has one)")
    t = "tests/test_"
    return [Check("P3.1 categories", need <= cats, f"{sorted(cats)}"),
            nodes_passed("P3.2 skills.sh + GitHub behind netguard, consent, offline", [
                f"{t}netguard_runners_harness.py::test_requires_consent",
                f"{t}netguard_runners_harness.py::test_offline_uses_cache_only",
                f"{t}netguard_runners_harness.py::test_discovery_pools_skills_sh_and_github"]),
            nodes_passed("P3.3 components with evidence; stars never win", [
                f"{t}rubric_gap.py::test_stars_never_win", f"{t}rubric_gap.py::test_every_component_has_evidence"]),
            nodes_passed("P3.4 gap check; missing required loses", [
                f"{t}rubric_gap.py::test_missing_required_loses",
                f"{t}rubric_gap.py::test_eval_evidence_dominates_text"]),
            Check("P3.5 hygiene report on real inventory", hyg_ok, detail),
            nodes_passed("P3.5b duplicates/unused/token budget logic", [
                f"{t}provenance_inventory.py::test_duplicates_exact_fuzzy_same_name",
                f"{t}provenance_inventory.py::test_usage_from_transcripts_and_unused",
                f"{t}provenance_inventory.py::test_token_budget"]),
            nodes_passed("P3.6 plan is dry-run", [f"{t}apply_digest.py::test_plan_changes_nothing"])]


def phase4() -> list[Check]:
    t = "tests/test_apply_digest.py::"
    return [nodes_passed("P4.1 apply needs a plan; evidence-gated; shows scripts", [
                f"{t}test_apply_requires_plan", f"{t}test_manual_plan_needs_explicit_override",
                f"{t}test_replace_refused_when_gap_missing", f"{t}test_evidence_from_report_and_hash_pin"]),
            nodes_passed("P4.2 quarantine + byte-identical rollback, never delete, failure restores", [
                f"{t}test_rollback_byte_identical", f"{t}test_never_deletes",
                f"{t}test_failed_install_restores_original"]),
            nodes_passed("P4.3 copy-only install; unscannable refused", [
                f"{t}test_install_executes_nothing", f"{t}test_unscannable_candidate_refused"]),
            nodes_passed("P4.4 change-only digest", [
                f"{t}test_digest_change_only", f"{t}test_digest_deprecation_and_security",
                f"{t}test_digest_silent_writes_nothing", f"{t}test_report_decision_reaches_digest_via_cli"]),
            nodes_passed("P4.5 schedule printed, absolute interpreter", [
                f"{t}test_schedule_is_printed_not_created", f"{t}test_schedule_uses_absolute_interpreter"])]


def phase5() -> list[Check]:
    need = ["README.md", "CONTRIBUTING.md", "LICENSE", "docs/RELEASE_CHECKLIST.md", "docs/NAMES.md", "scripts/demo.sh"]
    missing = [p for p in need if not (ROOT / p).exists()]
    names = (ROOT / "docs/NAMES.md").read_text(encoding="utf-8") if (ROOT / "docs/NAMES.md").exists() else ""
    demo = ROOT / "evals" / "demo" / "demo-output.txt"
    txt = demo.read_text(encoding="utf-8") if demo.exists() else ""
    dm = re.search(r"DEMO OK in (\d+)s", txt)
    sha = re.search(r"== commit ([0-9a-f]{40})", txt)
    fresh = "fresh-venv: yes" in txt
    same = False
    if sha:  # the recorded run must be of code identical to HEAD (evidence-only commits may follow it)
        base = sha.group(1)
        known = subprocess.run(["git", "cat-file", "-e", f"{base}^{{commit}}"], cwd=ROOT, capture_output=True,
                               check=False).returncode == 0
        if not known:  # a fresh public export (one commit): its message vouches that the demo commit's code is
            # identical to the exported files (scripts/export_public.sh checks that before it commits; audit A8-1)
            log = subprocess.run(["git", "log", "--format=%H %B"], cwd=ROOT, capture_output=True, text=True,
                                 check=False).stdout
            m = re.search(r"^([0-9a-f]{40}) [^\n]*(?:\n(?![0-9a-f]{40} ).*)*?\nDemo code identical to "
                          + base + r"\b", log, re.M)
            base = m.group(1) if m else ""
        r = subprocess.run(["git", "diff", "--quiet", base, "HEAD", "--", *DEMO_CODE], cwd=ROOT,
                           capture_output=True, check=False) if base else None
        same = r is not None and r.returncode == 0
    ok51 = bool(dm) and int(dm.group(1)) < 300 and fresh and same if dm else False
    return [Check("P5.1 timed demo < 300 s, clean clone + fresh venv, of the code at HEAD", ok51,
                  f"{demo.relative_to(ROOT)}: {dm.group(0) if dm else 'missing (run bash scripts/demo.sh)'}; "
                  f"fresh venv={fresh}; recorded commit={sha.group(1)[:10] if sha else None} code==HEAD={same}"),
            Check("P5.2/5.3 release files", not missing, f"missing {missing}"),
            Check("P5.3 five names with evidence", len(re.findall(r"^\| [1-5] \| \*\*", names, re.M)) == 5, "")]


DEMO_CODE = ["src", "tests", "scripts", "pyproject.toml", "uv.lock", "evals/excel/runs", "README.md"]


NET_MODULES = ("urllib.request", "http.client", "requests", "httpx", "socket", "urllib3", "aiohttp", "ftplib",
               "smtplib", "telnetlib")


def network_imports(src: str) -> list[str]:
    """AST scan: every import (any form, incl. `from urllib import request` and importlib/__import__ with a
    literal name) of a networking module."""
    import ast

    def is_net(name: str) -> bool:
        return any(name == m or name.startswith(m + ".") for m in NET_MODULES)
    def dotted(n: ast.AST) -> str:
        parts: list[str] = []
        while isinstance(n, ast.Attribute):
            parts.append(n.attr)
            n = n.value
        return ".".join([n.id, *reversed(parts)]) if isinstance(n, ast.Name) else ""
    hits: list[str] = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Attribute) and is_net(dotted(node)):
            hits.append(dotted(node))  # e.g. `import urllib` then urllib.request.urlopen(...)
        if isinstance(node, ast.Import):
            hits += [a.name for a in node.names if is_net(a.name) or a.name in ("urllib", "http")]
        elif isinstance(node, ast.ImportFrom) and node.module:
            hits += [f"{node.module}.{a.name}" for a in node.names
                     if is_net(node.module) or is_net(f"{node.module}.{a.name}")]
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str) and is_net(node.args[0].value):
            f = node.func
            fname = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
            if fname in ("import_module", "__import__"):
                hits.append(node.args[0].value)
    return hits


T = "tests/test_trust.py::"
S = "tests/test_sandbox.py::"
SEC = "tests/test_security.py::"
HARD_RUNS = "evals/excel/runs"


def live_separation(root: Path | None = None, *, prefix: str = "phase6-", suite: tuple[str, ...] | None = None,
                    model: str | None = None, same_skills_as: str | None = None,
                    label: str = "P6.8 live separation run (>=2 skills x hard suite x >=3 trials, sandboxed)") -> Check:
    """P6.8: a recorded phase6-* run: >= 2 skills (with tree hashes) x every hard task x >= 3 trials from the
    claude-cli runner, EVERY trial's agent.json recording mode == sandbox, >= 1 ok run per skill, tokens and
    seconds on every ok run, and a report.json whose decisions obey the tie/unsupported => INCONCLUSIVE rule."""
    from .evals.hard_tasks import PHASE6_IDS
    base = (root or ROOT) / HARD_RUNS
    hard = set(suite or PHASE6_IDS)  # phase 6 is frozen to its own six tasks; phase 7 passes the full suite
    want_hashes: dict[str, str] | None = None
    if same_skills_as is not None:
        try:
            m0 = json.loads((base / same_skills_as / "meta.json").read_text(encoding="utf-8"))
            want_hashes = {c["label"]: c["tree_hash"] for c in m0["contestants"]}
        except (OSError, json.JSONDecodeError, KeyError):
            return Check(label, False, f"reference run {same_skills_as} unreadable")
    runs = sorted(base.glob(f"{prefix}*/results.json"))
    if not runs:
        return Check(label, False, f"no evals/excel/runs/{prefix}*/results.json - BLOCKER: a live run needs a "
                     "logged-in `claude` CLI (`claude auth login`), then `skillmatchup eval run --suite hard --trials "
                     "3 --run-dir evals/excel/runs/phase6-live --skill current_xlsx=<dir> --skill cand=<dir> "
                     "--claude <path>` and `skillmatchup eval report --run-dir evals/excel/runs/phase6-live`")
    details = []
    for res in reversed(runs):
        d = res.parent
        problems: list[str] = []
        try:
            recs = json.loads(res.read_text(encoding="utf-8"))
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            details.append(f"{d.name}: unreadable ({type(e).__name__})")
            continue
        skills = {r["skill"] for r in recs}
        cells: dict[tuple[str, str], set[int]] = {}
        for r in recs:
            cells.setdefault((r["skill"], r["task"]), set()).add(r["trial"])
        if len(skills) < 2 or not all(len(cells.get((sk, t), set())) >= 3 for sk in skills for t in hard):
            problems.append("incomplete (needs >= 2 skills x every hard task x >= 3 trials)")
        if meta.get("runner") != "claude-cli" or not meta.get("model") or (model and meta.get("model") != model):
            problems.append(f"runner={meta.get('runner')!r} model={meta.get('model')!r}")
        if set(meta.get("tasks") or []) != hard:
            problems.append(f"tasks {sorted(meta.get('tasks') or [])} != the suite")
        if want_hashes is not None and \
                {c["label"]: c.get("tree_hash") for c in meta.get("contestants", [])} != want_hashes:
            problems.append(f"skills/tree hashes differ from {same_skills_as}")
        if not all(c.get("tree_hash") for c in meta.get("contestants", [])):
            problems.append("contestant without tree_hash")
        modes = set()
        for r in recs:  # same layout the harness writes: <run>/<skill>/<task>/t<trial>/agent.json
            ag = d / r["skill"] / r["task"] / f"t{r['trial']}" / "agent.json"
            try:
                modes.add(json.loads(ag.read_text(encoding="utf-8")).get("mode"))
            except (OSError, json.JSONDecodeError):
                modes.add(None)
        if modes != {"sandbox"}:
            problems.append(f"modes={sorted(map(str, modes))} (every trial must be sandboxed)")
        bad_agent = []
        for r in recs:  # agent.json must be the claude CLI's own result record, matching the run's tokens
            if r["status"] != "ok":
                continue
            try:
                raw = json.loads((d / r["skill"] / r["task"] / f"t{r['trial']}" / "agent.json").read_text("utf-8"))
            except (OSError, json.JSONDecodeError):
                raw = {}
            u = raw.get("usage") if isinstance(raw.get("usage"), dict) else None
            toks = sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                                     "cache_read_input_tokens")) if u else None
            if raw.get("type") != "result" or toks is None or toks != r.get("tokens") or not \
                    (d / r["skill"] / r["task"] / f"t{r['trial']}" / "out.xlsx").is_file():
                bad_agent.append(f"{r['skill']}/{r['task']}/t{r['trial']}")
        if bad_agent:
            problems.append(f"ok runs without a CLI result record/matching tokens/out.xlsx: {bad_agent[:3]}")
        problems += _replay_mismatch(d, recs, meta)
        ok = [r for r in recs if r["status"] == "ok"]
        if {r["skill"] for r in ok} != skills:
            problems.append("a skill has no successful run")
        if not all(r.get("tokens") is not None and r.get("seconds") is not None for r in ok):
            problems.append("ok run without tokens/seconds")
        try:
            rep = json.loads((d / "report.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            rep = None
            problems.append("no report.json (run `skillmatchup eval report`)")
        if rep is not None:
            problems += _decisions_mismatch(rep, recs, skills, sorted(hard))
        if not problems:
            return Check(label, True, f"{d.relative_to(root or ROOT)}: "
                         f"skills={sorted(skills)} trials>=3 sandboxed ok")
        details.append(f"{d.name}: " + "; ".join(problems))
    return Check(label, False, " | ".join(details))


def _replay_mismatch(d: Path, recs: list[dict[str, Any]], meta: dict[str, Any]) -> list[str]:
    """Re-score every recorded out.xlsx (as P2.4b does): ratio, per-check results and output hash must match."""
    from .evals import harness, runners, tasks
    try:
        suite = [tasks.by_id(t) for t in meta["tasks"]]
    except KeyError as e:
        return [f"unknown task {e}"]
    cs = [harness.Contestant(c["label"], None, c.get("source_url", "")) for c in meta.get("contestants", [])]
    try:
        with tempfile.TemporaryDirectory() as td:
            replay = harness.run_matrix(cs, runners.ReplayRunner(d), Path(td), trials=int(meta["trials"]),
                                        workers=4, tasks=suite)
    except (OSError, KeyError, ValueError, json.JSONDecodeError) as e:
        return [f"replay failed: {type(e).__name__}"]

    def sig(r: dict[str, Any]) -> tuple[Any, ...]:
        return (round(float(r["ratio"]), 9), tuple((c["name"], bool(c["ok"])) for c in r["checks"]),
                r.get("output_sha256"))
    want = {(r["skill"], r["task"], r["trial"]): sig(r) for r in recs}
    got = {(r["skill"], r["task"], r["trial"]): sig(r) for r in replay}
    mism = [k for k in want if got.get(k) != want[k]]
    return [f"replay of recorded outputs disagrees with results.json: {mism[:3]}"] if mism else []


def _decisions_mismatch(rep: dict[str, Any], recs: list[dict[str, Any]], skills: set[str],
                        suite: list[str] | None = None) -> list[str]:
    """report.json must hold one decision per candidate, each equal to harness.decide() recomputed from
    results.json and the report's own totals - so tie/unsupported => INCONCLUSIVE is enforced, not trusted."""
    from .evals import harness, tasks
    from .evals.hard_tasks import PHASE6_IDS
    decs = rep.get("decisions") or []
    cons = rep.get("contestants") or {}
    curs = {x.get("current") for x in decs}
    if len(curs) != 1 or set(cons) != skills:
        return ["report.json decisions/contestants do not match the run"]
    cur = next(iter(curs))
    if {x.get("candidate") for x in decs} != skills - {cur}:
        return ["report.json lacks a decision for some candidate"]
    summ = harness.summarise(recs, [tasks.by_id(t) for t in (suite or PHASE6_IDS)])
    out = []
    for x in decs:
        c, k = cons[x["candidate"]], cons[cur]
        want, _ = harness.decide(summ[cur], summ[x["candidate"]], c["score"]["comparable_total"],
                                 k["score"]["comparable_total"], c["score"]["blocked"], c["gap_missing_required"])
        measured = {r.capability: r.status == "MISSING" for r in harness.gap_from_eval(
            str(rep.get("category") or "excel"), "", summ[x["candidate"]]) if r.required and r.eval_pass is not None}
        if {m for m, bad in measured.items() if bad} != set(c["gap_missing_required"]) & set(measured):  # Q9-I-4
            out.append(f"{x['candidate']}: missing required capabilities do not follow from the recorded results")
        if c.get("changed_since_eval") or k.get("changed_since_eval"):
            want = "INCONCLUSIVE"
        if x.get("decision") != want:
            out.append(f"decision {x['candidate']}={x.get('decision')} but recomputed {want}")
    return out


def phase6() -> list[Check]:
    from . import sandbox
    mac = sandbox.available()
    p64 = nodes_passed("P6.4 OS sandbox escape tests (net, home, keychain, env, writes, tamper, LaunchServices)",
                       [S + n for n in ("test_sandbox_runs_python_with_openpyxl_and_writes_inside",
                                        "test_no_network_internet_localhost_or_dns",
                                        "test_no_read_of_home_or_outside_files",
                                        "test_no_keychain_access", "test_no_environment_leak",
                                        "test_writes_only_inside_workdir_and_wrapper_is_tamperproof",
                                        "test_no_escape_via_launch_services",
                                        "test_control_dir_must_not_overlap_workdir",
                                        "test_no_environment_of_other_processes_via_procargs",
                                        "test_guard_accepted_commands_really_run_inside_sandbox",
                                        "test_no_access_to_user_terminals",
                                        "test_sandbox_cannot_plant_claude_project_settings")]
                       + [S + n for n in ("test_linked_output_never_copied_into_run_dir",
                                          "test_guard_accepts_inert_wrapper_commands",
                                          "test_guard_refuses_anything_the_outer_shell_could_interpret",
                                          "test_guard_hook_script_matches_and_blocks_non_bash",
                                          "test_linked_skill_file_is_never_staged",
                                          "test_decompression_bomb_output_is_refused")]
                       + [T + "test_trusted_unsandboxed_refuses_skill_changed_after_check"]
                       + [T + "test_untrusted_eval_refused_without_sandbox"]) if mac else nodes_passed(
        "P6.4 no supported sandbox here: untrusted live eval refused",
        [T + "test_untrusted_eval_refused_without_sandbox", T + "test_cli_eval_run_refuses_untrusted_without_sandbox"])
    prior: list[Check] = []
    for p in (1, 2, 3, 4, 5):
        prior += [Check(f"p{p} {c.id}", c.ok, c.detail) for c in PHASES[p]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]  # deepest cause shown (P8-1)
    return [
        nodes_passed("P6.1 every file code-carrying; scan labelled advisory everywhere",
                     [T + "test_every_file_is_code_carrying_and_scan_is_advisory",
                      T + "test_scan_shown_anywhere_is_labelled_advisory",
                      T + "test_committed_reports_label_the_scan_advisory"]),
        nodes_passed("P6.2 deny by default (apply + eval), clean scan never allows",
                     [T + "test_apply_denies_untrusted_even_with_clean_scan",
                      T + "test_cli_eval_run_refuses_untrusted_without_sandbox",
                      T + "test_sandbox_mode_preferred_whenever_available",
                      T + "test_sandboxed_claude_cmd_allows_only_the_wrapper",
                      T + "test_sandboxed_runner_end_to_end_with_fake_agent",
                      T + "test_untrusted_plan_says_trust_first_and_apply_denies_before_prompt",
                      "tests/test_netguard_runners_harness.py::test_cli_eval_run_refuses_linked_skill_up_front"]),
        nodes_passed("P6.3 explicit pins only; any byte change voids trust",
                     [T + "test_pin_allows_exact_content_and_any_byte_change_voids_it",
                      T + "test_plan_after_pin_then_edit_is_refused", T + "test_pinned_and_clean_applies",
                      T + "test_trust_add_rejects_bad_input_and_symlinks", T + "test_nothing_adds_trust_implicitly",
                      T + "test_trust_cli_needs_review_confirmation",
                      T + "test_candidate_changed_during_copy_is_never_installed"]),
        p64,
        nodes_passed("P6.5 loop-5 payload forms contained by architecture (executed in sandbox) and denied by apply",
                     ([S + "test_loop5_payload_forms_are_contained"] if mac else [])
                     + [T + "test_apply_denies_untrusted_even_with_clean_scan",
                        SEC + "test_loop5_asset_exec_forms_are_high",
                        SEC + "test_loop5_shell_lines_in_binary_beyond_verb_list"]),
        nodes_passed("P6.6 loop-5 mediums: provenance, ISBLANK/ISERROR, download-then-run, linear+bounded scan",
                     ["tests/test_provenance_inventory.py::test_removed_lock_entry_stops_winning_across_processes",
                      "tests/test_provenance_inventory.py::test_confirm_after_lock_removed_replaces_stale_lock",
                      "tests/test_checks.py::test_isblank_iserror_correct_formulas_score_full",
                      "tests/test_checks.py::test_unevaluable_correct_formula_is_unsupported_not_wrong",
                      "tests/test_checks.py::test_unsupported_probe_never_passes",
                      "tests/test_checks.py::test_definite_failure_beats_unsupported_in_aggregate",
                      "tests/test_checks.py::test_no_inf_from_division",
                      SEC + "test_loop5_download_then_run_mediums_are_flagged", SEC + "test_ordinary_lines_stay_clean",
                      SEC + "test_scanner_linear_on_1mb_adversarial_inputs",
                      SEC + "test_decompression_bombs_end_as_oversize_quickly"]),
        nodes_passed("P6.7 hard suite: >=6 tasks, reference 1.0, naive < 1.0, deterministic",
                     ["tests/test_hard_tasks.py::" + n for n in (
                         "test_suite_shape", "test_reference_scores_full", "test_naive_solution_is_separated",
                         "test_checker_is_deterministic", "test_untouched_input_fails",
                         "test_hard_tie_and_unsupported_are_inconclusive",
                         "test_alternative_correct_outputs_score_full",
                         "test_wrong_outputs_score_below_full", "test_loop6_2_checker_fixes",
                         "test_loop6_3_checker_fixes")]
                     + ["tests/test_fxeval.py::test_lookup_functions_exact_match_and_case_insensitive_refs",
                        "tests/test_fxeval.py::test_loop6_2_semantics_never_a_wrong_number",
                        "tests/test_netguard_runners_harness.py::test_single_paired_run_is_never_replace",
                        "tests/test_netguard_runners_harness.py::test_refused_runs_are_never_scored_or_replace",
                        "tests/test_netguard_runners_harness.py::test_refused_runs_beat_gap_keep",
                        "tests/test_netguard_runners_harness.py::test_host_session_variables_never_reach_the_cli",
                        "tests/test_fxeval.py::test_arithmetic_on_empty_text_is_value_error",
                        "tests/test_gate_p68.py::test_genuine_sandboxed_run_is_accepted",
                        "tests/test_gate_p68.py::test_incomplete_or_unsandboxed_runs_are_rejected",
                        "tests/test_gate_p68.py::test_fabricated_layout_is_rejected",
                        "tests/test_gate_p68.py::test_replay_of_hard_suite_run",
                        "tests/test_gate_p68.py::test_summary_has_per_task_variance_tokens_seconds"]),
        live_separation(),
        Check("P6.9 phase 1-5 machine checks still pass (G0.8 superseded by phase 6)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]


# P7.7: a home-folder path with a real user name. `<user>`, `%USERPROFILE%` and `~` never match (the name must start
# with a letter/digit); a few well-known non-personal folder names are allowed.
HOME_PATH = re.compile(r"(?<![\w.-])(?:[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)|/Users/|/home/)"
                       r"([A-Za-z0-9][\w.-]*)")
HOME_OK = {"Shared", "Public", "Default", "someone", "example"}


def home_paths(root: Path | None = None) -> list[str]:
    """Tracked text files containing a user-home path with a real-looking user name (binary files skipped)."""
    base = root or ROOT
    rc, txt = _run(["git", "-C", str(base), "ls-files", "-z"])
    hits: list[str] = []
    for rel in txt.split("\0"):
        if not rel:
            continue
        try:
            data = (base / rel).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue  # binary (xlsx, png): not text evidence
        for m in HOME_PATH.finditer(data.decode("utf-8", errors="replace")):
            if m.group(1) not in HOME_OK:
                hits.append(f"{rel}: ...{m.group(0)[-24:]}")
                break
    return hits


def _demo_shows_check() -> Check:
    """P7.9: the recorded demo (P5.1 checks it ran on HEAD code) shows the one-command report."""
    f = ROOT / "evals" / "demo" / "demo-output.txt"
    txt = f.read_text(encoding="utf-8") if f.is_file() else ""
    ok = "== check" in txt and "SkillMatchup check - " in txt and "Legend: UPDATE" in txt and "DEMO OK in" in txt
    return Check("P7.9a recorded demo shows `skillmatchup check`", ok, f"{f.relative_to(ROOT)}")


def phase7() -> list[Check]:
    from .evals.hard_tasks import HARD_TASKS
    H = "tests/test_hard_tasks.py::"
    P = "tests/test_phase7.py::"
    prior = [Check(f"p6 {c.id}", c.ok, c.detail) for c in PHASES[6]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]  # deepest cause shown (P8-1)
    hp = home_paths()
    return [
        Check("P7.1a hard suite has >= 12 tasks (>= 6 new)", len(HARD_TASKS) >= 12, f"{len(HARD_TASKS)} tasks"),
        nodes_passed("P7.1 new tasks: reference 1.0, naive < 1.0, alternatives 1.0, deterministic, untouched fails",
                     [H + n for n in ("test_suite_shape", "test_reference_scores_full",
                                      "test_naive_solution_is_separated",
                                      "test_checker_is_deterministic", "test_untouched_input_fails",
                                      "test_alternative_correct_outputs_score_full",
                                      "test_wrong_outputs_score_below_full")]
                     + [P + n for n in ("test_new_tasks_present_with_naive_and_alternatives",
                                        "test_displayed_value_counts_not_how_it_was_typed",
                                        "test_evaluator_phase7_functions",
                                        "test_text_approximate_lookup_never_guesses_around_empty_text",
                                        "test_unsupported_never_scored_wrong_in_new_tasks")]),
        live_separation(prefix="phase7-", suite=tuple(t.id for t in HARD_TASKS), model="haiku",
                        same_skills_as="phase6-live",
                        label="P7.2 live run: same 3 pinned skills x full hard suite x >=3 trials, haiku, sandboxed"),
        nodes_passed("P7.2b separation reported (any-trial and beyond-noise), tie never REPLACE",
                     [P + "test_separation_beyond_noise_is_reported", P + "test_report_shows_refused_runs",
                      "tests/test_gate_p68.py::test_phase7_run_full_suite_same_skills_weaker_model",
                      "tests/test_gate_p68.py::test_phase7_run_rejects_partial_suite_other_model_or_skills",
                      "tests/test_gate_p68.py::test_phase6_check_still_uses_its_frozen_six_tasks"]),
        nodes_passed("P7.3 `skillmatchup check`: read-only plain report, allowed actions only, REPLACE only from eval",
                     [P + n for n in ("test_check_is_read_only", "test_check_replace_only_from_eval_replace",
                                      "test_check_update_available_from_upstream",
                                      "test_check_remove_old_only_for_user_managed_duplicates",
                                      "test_check_json_and_plain_text", "test_check_says_what_it_did_not_check",
                                      "test_printed_commands_are_shell_safe",
                                      "test_printed_commands_have_no_prose_and_use_the_invocation",
                                      "test_check_never_tells_you_to_change_app_managed_copies",
                                      "test_synced_copies_name_the_app", "test_check_json_flag_after_the_command",
                                      "test_digest_and_check_agree_on_the_source",
                                      "test_printed_commands_use_the_working_invocation",
                                      "test_control_characters_never_reach_the_terminal",
                                      "test_eval_suggestions_only_where_an_eval_suite_exists",
                                      "test_eval_evidence_is_category_aware",
                                      "test_symlinked_skills_are_listed_as_not_checked",
                                      "test_clone_hint_for_tree_urls",
                                      "test_prog_survives_a_deleted_working_directory",
                                      "test_every_printed_path_is_quoted_and_displayed_safely",
                                      "test_keep_line_is_the_copy_remove_old_keeps",
                                      "test_replace_commands_start_with_trust_add",
                                      "test_printed_replace_sequence_runs_end_to_end",
                                      "test_replace_never_prints_a_local_path_as_source",
                                      "test_apply_confirmation_shows_trust_as_it_is_now")]),
        nodes_passed("P7.4 remove-old = quarantine plan -> apply -> byte-identical rollback; never deletes",
                     [P + n for n in ("test_retire_plan_apply_rollback_roundtrip",
                                      "test_retire_refuses_changed_or_app_managed", "test_no_delete_calls",
                                      "test_app_managed_guard_is_by_containment",
                                      "test_rollback_after_retiring_the_installed_copy_is_a_clear_error",
                                      "test_plan_name_cannot_escape_or_hit_an_app_folder",
                                      "test_app_guard_covers_all_plugins_and_unicode_spellings",
                                      "test_relative_plan_paths_are_stored_absolute")]),
        nodes_passed("P7.5 scheduled digest local-first, change-only, one notification on change",
                     [P + n for n in ("test_scheduled_digest_is_silent_when_nothing_changed",
                                      "test_notification_only_on_change", "test_update_available_reaches_digest",
                                      "test_launchd_agent_offline_by_default", "test_status_note_is_change_only",
                                      "test_update_is_not_repeated_when_only_the_fetch_time_changes",
                                      "test_notify_survives_control_characters",
                                      "test_digest_with_nul_name_is_silent_the_second_time",
                                      "test_after_following_update_the_upstream_is_not_a_new_candidate",
                                      "test_digest_candidate_lines_name_a_runnable_next_step",
                                      "test_exact_match_source_respects_declines_and_ambiguity")]),
        nodes_passed("P7.6 cheap lows fixed (XLOOKUP lazy, INT, approximate lookup, refused shown, voided pin, "
                     "override order, RUBRIC label)",
                     [P + n for n in ("test_evaluator_phase7_functions", "test_report_shows_refused_runs",
                                      "test_voided_pin_says_content_changed",
                                      "test_manual_override_refused_before_prompt",
                                      "test_rubric_labels_scan_advisory")]),
        Check("P7.7 no real user-home paths in tracked text files", not hp,
              f"{len(hp)} files" + (f": {hp[:3]}" if hp else " (git history not rewritten - see CHANGELOG)")),
        _demo_shows_check(),
        Check("P7.8 phase 1-6 machine checks still pass (G0.8 superseded by phase 7)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]


def _export_check() -> Check:
    """P8.6: scripts/export_public.sh builds a one-commit, remote-less export with no owner identifier or secret,
    and FAILS when the export contains a forbidden identifier (proved with a word every export contains)."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        ex = Path(td) / "ok"
        # a RELATIVE destination, given from another folder (audit S8-L2-2: it must resolve against the caller)
        cp = subprocess.run(["bash", str(ROOT / "scripts" / "export_public.sh"), "ok"], cwd=td, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=900, check=False)
        rc, txt = cp.returncode, cp.stdout + cp.stderr
        n = _run(["git", "-C", str(ex), "rev-list", "--count", "HEAD"])[1].strip() if rc == 0 else "?"
        remotes = _run(["git", "-C", str(ex), "remote"])[1].strip() if rc == 0 else "?"
        extra: list[str] = []
        if rc == 0:  # private evidence stays out; the export's OWN gate accepts its demo record (audits A8-1, S8-2/3)
            if (ex / "audits" / "raw").exists():
                extra.append("audits/raw exported")
            for f in ex.rglob("*"):
                if f.is_file() and f.suffix in (".json", ".md", ".txt") and re.search(  # a real per-user temp id
                        r"/var/folders/[A-Za-z0-9_+-]{2}/[A-Za-z0-9_+-]{20,}", f.read_text(encoding="utf-8",
                                                                                           errors="ignore")):
                    extra.append(f"temp-folder id in {f.relative_to(ex)}")
                    break
                if f.name == "agent.json" and not re.search(r'"session_id": "redacted(-[0-9a-f]{12})?"',
                                                            f.read_text(encoding="utf-8")):
                    extra.append(f"session id kept in {f.relative_to(ex)}")
                    break
                if f.is_file() and f.suffix in (".json", ".md", ".txt") and re.search(  # Claude scratch ids
                        r"/tmp/claude-\d+/s/\d+|Temp\\+claude\\+[\w-]+\\+[0-9a-f]{8}-",  # noqa: S108 (a pattern)
                        f.read_text(encoding="utf-8", errors="ignore")):
                    extra.append(f"scratch-folder id in {f.relative_to(ex)}")
                    break
                if f.is_file() and f.suffix in (".json", ".md", ".txt") and re.search(  # Desktop account ids (B5-2)
                        r"(skills-plugin[/\\]+|synced[/\\]+)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-",
                        f.read_text(encoding="utf-8", errors="ignore")):
                    extra.append(f"Desktop account id in {f.relative_to(ex)}")
                    break
            own = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'src'); "
                                  "from skillmatchup import gate; print(gate.phase5()[0].ok and "
                                  "all(c.ok is not False for c in gate.live_packs()))"], cwd=ex,
                                 capture_output=True, text=True, timeout=300, check=False).stdout.strip()
            if own != "True":
                extra.append(f"export's own P5.1 and P9.3={own or 'error'}")
        env_rc = subprocess.run(["bash", str(ROOT / "scripts" / "export_public.sh"), str(Path(td) / "bad")],
                                env={**os.environ, "SKILLMATCHUP_EXPORT_EXTRA": "openpyxl"}, capture_output=True,
                                text=True, timeout=900, check=False).returncode
        if (Path(td) / "bad" / ".git").exists() or not (Path(td) / "bad" / "EXPORT_FAILED.txt").is_file():
            extra.append("a failed export still looks finished (has .git or no EXPORT_FAILED.txt)")
    ok = rc == 0 and n == "1" and remotes == "" and env_rc != 0 and not extra
    return Check("P8.6 clean export: one commit, no remote, no identifiers/secrets; a hit fails it", ok,
                 f"rc={rc} commits={n} remotes={remotes or 0} negative-control rc={env_rc}"
                 + (f"; {extra}" if extra else "; own P5.1 and P9.3 ok, no raw audits / temp ids / session ids")
                 + ("" if rc == 0 else f"; {txt.strip().splitlines()[-1:]}"))


def _docs_check() -> list[Check]:
    def has(rel: str, *words: str) -> list[str]:
        f = ROOT / rel
        t = f.read_text(encoding="utf-8") if f.is_file() else ""
        return [w for w in words if w not in t] if t else [f"{rel} missing"]
    readme = ROOT / "README.md"
    rt = readme.read_text(encoding="utf-8")
    lim = rt[rt.find("## Limits"):rt.find("\n## ", rt.find("## Limits") + 3)] if "## Limits" in rt else ""
    miss = [w for w in ("macOS", "INCONCLUSIVE", "deleted", "history") if w not in lim] or ([] if lim else ["Limits"])
    miss += has("SECURITY.md", "Reporting a vulnerability", "In scope", "Out of scope", "THREAT_MODEL")
    miss += has("CONTRIBUTING.md", "uv sync", "gate", "network", "SECURITY.md")
    miss += has("docs/LICENSE_DECISION.md", "owner", "provisional", "Apache-2.0", "MIT")
    miss += has("docs/PUBLISH_PLAN.md", "export_public.sh", "--public",
                "Never make the private development repository", "yes")
    names = ROOT / "docs" / "NAMES.md"
    nt = names.read_text(encoding="utf-8") if names.is_file() else ""
    rows = re.findall(r"^\| [1-9] \| \*\*([a-z-]+)\*\* \| \[404\].*\[404\].*\[404\]", nt, re.M)
    pyname = re.search(r'^name = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    install = re.search(r"<!-- install:begin.*?```bash\n(.*?)```.*?<!-- install:end", rt, re.S)
    demo = (ROOT / "evals" / "demo" / "demo-output.txt")
    dt_ = demo.read_text(encoding="utf-8") if demo.is_file() else ""
    return [
        Check("P8.3 README install block runs verbatim in the recorded clean-clone demo",
              bool(install) and "== install (the README install block" in dt_ and "installed command:" in dt_
              and "SkillMatchup check - " in dt_ and "DEMO OK in" in dt_,
              "README install block " + ("found" if install else "MISSING") + "; demo/demo-output.txt"),
        Check("P8.4 release documents (Limits, SECURITY, CONTRIBUTING, license decision, publish plan)", not miss,
              "ok" if not miss else f"missing: {miss[:5]}"),
        Check("P8.5 >= 5 checked candidate names with a recommendation; renamed as the owner chose", len(rows) >= 5
              and "## Recommendation" in nt and "Checked **" in nt and bool(pyname) and pyname is not None
              and pyname.group(1) == "skillmatchup", f"{len(rows)} names free on GitHub/PyPI/npm; package name "
              f"{pyname.group(1) if pyname else '?'}"),
    ]


def phase8() -> list[Check]:
    P = "tests/test_phase8.py::"
    prior = [Check(f"p7 {c.id}", c.ok, c.detail) for c in PHASES[7]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]  # deepest cause shown (P8-1)
    return [
        nodes_passed("P8.1 open phase-7 mediums and lows fixed (named regression tests)",
                     [P + n for n in ("test_candidate_names_with_control_characters_are_refused",
                                      "test_ambiguity_hint_and_not_checked_names_are_escaped",
                                      "test_hygiene_scan_and_retire_output_is_escaped",
                                      "test_xlookup_has_no_255_limit_and_falls_back_only_on_not_found",
                                      "test_identical_copies_share_one_source_and_keep_the_one_with_it",
                                      "test_exact_match_source_survives_an_upstream_change",
                                      "test_review_skips_candidates_identical_to_an_installed_copy",
                                      "test_replace_links_never_show_a_local_folder",
                                      "test_eval_report_next_step_is_runnable",
                                      "test_digest_better_candidate_only_for_an_installed_copy",
                                      "test_logical_lookup_keys_and_empty_if_not_found",
                                      "test_saved_exact_source_is_rechecked_against_forks",
                                      "test_invisible_tag_and_filler_characters_are_escaped_and_refused",
                                      "test_digest_and_check_agree_on_categories_keys_and_other_skills_upstreams",
                                      "test_plan_untrusted_hint_uses_the_known_https_source",
                                      "test_a_stale_fork_never_takes_over_a_saved_source",
                                      "test_vlookup_column_below_one_is_value_error",
                                      "test_blank_padded_names_are_refused",
                                      "test_eval_report_without_a_run_stops_clearly",
                                      "test_apply_denial_hint_uses_the_plans_https_source",
                                      "test_check_into_a_closed_pipe_exits_quietly",
                                      "test_identical_from_the_start_never_elects_the_fork_later",
                                      "test_provenance_command_does_not_auto_accept_one_of_two_identical",
                                      "test_xlookup_shape_rules_and_blank_fallback",
                                      "test_trust_hints_never_echo_a_url_with_control_characters",
                                      "test_lookalike_file_names_are_refused",
                                      "test_check_final_flush_into_a_closed_pipe_exits_quietly",
                                      "test_ambiguity_survives_copies_moves_whitespace_edits_and_reverts",
                                      "test_a_provenance_run_never_erases_your_confirmation",
                                      "test_ambiguous_provenance_lists_every_upstream_and_asks_about_none",
                                      "test_a_declined_single_exact_match_is_not_the_source",
                                      "test_provenance_and_check_agree_once_content_is_ambiguous",
                                      "test_a_candidates_own_metadata_source_is_never_its_upstream",
                                      "test_online_digest_survives_an_invalid_upstream",
                                      "test_trust_add_pins_only_what_you_reviewed",
                                      "test_retire_apply_rollback_never_print_raw_escapes",
                                      "test_scanner_flags_macos_persistence_and_credential_reads",
                                      "test_ordinary_mistakes_give_one_line_errors_not_tracebacks",
                                      "test_small_ux_fixes", "test_same_size_byte_flip_in_any_file_voids_pin",
                                      "test_rollback_refuses_a_tampered_quarantine_copy",
                                      "test_retire_apply_rechecks_app_managed",
                                      "test_more_secret_formats_and_evaluate_cell",
                                      "test_unmovable_skill_is_refused_before_anything_changes",
                                      "test_apply_killed_at_any_point_is_fully_rolled_back",
                                      "test_interrupted_rollback_can_be_finished",
                                      "test_rollback_checks_everything_before_moving",
                                      "test_apply_rollback_and_digest_take_one_lock",
                                      "test_network_and_cache_failures_are_could_not_check",
                                      "test_corrupt_state_gives_one_line_errors",
                                      "test_latest_user_confirmation_wins_whatever_the_clock",
                                      "test_relative_claude_path_is_resolved",
                                      "test_frontmatter_parse_is_linear_and_bom_safe",
                                      "test_scanner_line_numbers_are_linear",
                                      "test_unreadable_files_and_bad_state_never_stop_inventory",
                                      "test_a_bad_output_zip_is_one_runs_status_and_workbooks_are_capped",
                                      "test_evaluator_matches_documented_excel_or_says_unsupported",
                                      "test_canonical_is_case_insensitive_and_a_bad_report_is_one_line",
                                      "test_chained_plans_roll_back_newest_first_or_refuse",
                                      "test_rollback_after_you_removed_the_installed_copy_restores_the_original",
                                      "test_interrupt_right_after_the_install_rename_leaves_a_working_rollback",
                                      "test_double_fault_in_undo_is_finished_by_rollback",
                                      "test_check_reads_lock_sources_live",
                                      "test_a_skill_named_staging_can_be_replaced",
                                      "test_gate_runs_the_suite_with_an_empty_home",
                                      "test_aborts_and_missing_folders_say_why",
                                      "test_evaluator_blank_criteria_subtotal_and_date_text_are_never_wrong",
                                      "test_chained_plans_are_detected_through_a_symlinked_root",
                                      "test_out_of_order_rollback_of_an_emptied_folder_is_refused",
                                      "test_rollback_of_a_replace_with_identical_bytes_works",
                                      "test_inventory_and_eval_facts_use_the_one_source_rule",
                                      "test_retire_install_retire_through_a_link_or_other_case_is_refused_out_of_order",
                                      "test_date_cells_unary_plus_and_filtered_subtotal",
                                      "test_an_empty_hygiene_report_says_what_to_do",
                                      "test_chained_plans_are_detected_through_a_parent_case_or_firmlink_spelling",
                                      "test_backstop_only_considers_plans_on_the_same_folder",
                                      "test_chained_plans_are_detected_through_nfc_and_nfd_names",
                                      "test_case_sensitivity_is_judged_inside_the_folders_own_volume",
                                      "test_nested_skill_plans_roll_back_newest_first_or_refuse",
                                      "test_formula_patterns_accept_equivalent_spellings",
                                      "test_evaluator_shapes_criteria_text_scoped_names_and_more",
                                      "test_nested_skill_through_a_symlinked_skill_folder_is_one_place",
                                      "test_empty_folder_left_by_a_rolled_back_install_does_not_block_a_restore",
                                      "test_apply_and_rollback_keep_the_folder_names_spelling",
                                      "test_folders_left_by_a_nested_install_or_finder_do_not_block_a_restore",
                                      "test_tidy_never_sets_aside_a_folder_an_open_plan_needs",
                                      "test_an_interrupted_tidy_resumes",
                                      "test_evaluator_reversed_ranges_number_and_range_criteria_relative_names_arrays",
                                      "test_pattern_checks_handle_sheet_names_with_quotes_and_dots_and_array_formulas",
                                      "test_a_folder_left_for_another_plan_is_tidied_once_that_plan_is_rolled_back",
                                      "test_a_folder_you_make_later_at_a_tidied_path_is_never_moved",
                                      "test_a_refused_install_creates_no_folders",
                                      "test_apply_of_an_applied_or_rolled_back_plan_refuses_before_asking")]
                     + ["tests/test_netguard_runners_harness.py::test_k_se_is_two_not_more"]
                     + ["tests/test_netguard_runners_harness.py::test_decision_rule_boundaries_are_pinned"]
                     + ["tests/test_netguard_runners_harness.py::"
                        "test_the_two_se_threshold_and_one_sided_unsupported_block_replace"]
                     + ["tests/test_netguard_runners_harness.py::"
                        "test_two_paired_runs_or_equal_totals_are_never_replace"]
                     + ["tests/test_apply_digest.py::test_report_decision_reaches_digest_via_cli"]),
        nodes_passed("P8.2 every printed command sequence runs end to end (UPDATE, REPLACE, REMOVE-OLD, trust hint)",
                     [P + "test_update_sequence_runs_end_to_end", P + "test_remove_old_sequence_runs_end_to_end",
                      P + "test_untrusted_hint_runs_end_to_end",
                      "tests/test_phase7.py::test_printed_replace_sequence_runs_end_to_end",
                      "tests/test_phase7.py::test_replace_never_prints_a_local_path_as_source"]),
        *_docs_check(),
        _export_check(),
        Check("P8.7 phase 1-7 machine checks still pass (G0.8 superseded by phase 8)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]


LIVE9 = ROOT / "evals" / "live" / "phase9"
WATCH_STEPS = ("nothing installed before", "install (daily)", "forced run writes a change digest, one notification",
               "second forced run is silent", "launchd starts the run at the calendar time by itself",
               "missed runs are made up once at load", "loading again does not run twice",
               "quiet hours: the change is written, no notification",
               "notifications off: the change is written, no notification", "uninstall leaves nothing")


def _read_json(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _never_raises(f: Callable[..., Any]) -> Callable[..., Any]:
    """Malformed evidence is a failed check, not a crash (audit Q9-B-6)."""
    @functools.wraps(f)
    def g(p: Path | None = None) -> Any:
        try:
            return f(p)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError, OverflowError) as e:
            c = Check(f"{f.__name__}: recorded evidence is malformed", False, f"{type(e).__name__}: {e}")
            return [c] if f.__name__ == "live_packs" else c
    return g


@_never_raises
def live_watch(p: Path | None = None) -> Check:
    """P9.2/P9.4: the recorded launchd chain, every step ok, and the banner counts that macOS's own log gave."""
    d = _read_json(p or LIVE9 / "watch.json") or {}
    st = {x.get("step"): x for x in d.get("steps") or [] if isinstance(x, dict)}
    bad = [n for n in WATCH_STEPS if st.get(n, {}).get("ok") is not True]
    want = {WATCH_STEPS[2]: 1, WATCH_STEPS[3]: 0, WATCH_STEPS[7]: 0, WATCH_STEPS[8]: 0}
    bad += [f"{n}: banners {st.get(n, {}).get('macos_banners')}" for n, k in want.items()
            if st.get(n, {}).get("macos_banners") != k]
    return Check("P9.2/P9.4 live launchd watch and notifications (evals/live/phase9/watch.json)",
                 d.get("passed") is True and not bad, f"macOS {d.get('macos')}, {len(st)} steps"
                 + (f"; not proven: {bad[:4]}" if bad else ""))


@_never_raises
def live_discovery(p: Path | None = None) -> Check:
    """P9.1: the recorded live run: every required category + a custom text, two hosts only, links + provenance."""
    d = _read_json(p or LIVE9 / "discovery.json") or {}
    res = {r.get("interest"): r for r in d.get("results") or [] if isinstance(r, dict)}
    need = {"coding", "finance", "excel", "docs", "security", "design", "automation", "data"}
    if len(res) != len(d.get("results") or []):
        return Check("P9.1 live discovery (evals/live/phase9/discovery.json)", False, "repeated or malformed results")
    bad = [f"no result for {k}" for k in sorted(need - set(res))]
    if not any(str(k).startswith("custom:") for k in res):
        bad.append("no custom text")
    if set(d.get("hosts") or {}) != {"skills.sh", "api.github.com"}:
        bad.append(f"hosts {sorted(d.get('hosts') or {})}")
    n = 0
    for k, r in res.items():
        if not r.get("conclusion"):
            bad.append(f"{k}: no conclusion")
        if not r.get("candidates") and not r.get("complete"):  # an interrupted search is no answer (audit Q9-A-7)
            bad.append(f"{k}: interrupted before anything was read")
        for c in r.get("candidates") or []:
            n += 1
            if not str(c.get("url")).startswith("https://github.com/") or not c.get("gap") or \
                    not re.fullmatch(r"[0-9a-f]{40}", str(c.get("commit"))) or not c.get("files_read") or \
                    not set(c["gap"].values()) <= {"COVERED", "PARTIAL", "MISSING"} or "score" not in c:
                bad.append(f"{k}: {c.get('id')} lacks link/commit/gap/score")
        ranks = [(c["blocked"], bool(c["loses_required"]), -c["score"]) for c in r.get("candidates") or []]
        if ranks != sorted(ranks):
            bad.append(f"{k}: not in rubric order")
    return Check("P9.1 live discovery (evals/live/phase9/discovery.json)", bool(n) and not bad,
                 f"{len(res)} interests ({sum(not r.get('complete') for r in res.values())} incomplete), {n} "
                 f"candidates, hosts {d.get('hosts')}" + (f"; {bad[:4]}" if bad else ""))


@_never_raises
def live_packs(root: Path | None = None) -> list[Check]:
    """P9.3: per pack, a recorded sandboxed head-to-head: >= 3 trials, re-scored from the stored outputs, decisions
    recomputed. A tie is fine (it is a ceiling); a wrong or missing decision is not."""
    from .evals import harness, suites
    out = []
    for name, ts in suites.PACKS.items():
        d = (root or LIVE9 / "packs") / name
        meta, recs, rep = (_read_json(d / f) for f in ("meta.json", "results.json", "report.json"))
        bad: list[str] = []
        if not (isinstance(meta, dict) and isinstance(recs, list) and isinstance(rep, dict)):
            out.append(Check(f"P9.3 live {name} pack", False, "no recorded run"))
            continue
        ids, skills = [t.id for t in ts], {str(c["label"]) for c in meta["contestants"]}
        if meta.get("runner") != "claude-cli" or int(meta.get("trials") or 0) < 3 or meta.get("tasks") != ids:
            bad.append("not a live run of the whole pack with >= 3 trials")
        hashes = {c.get("tree_hash") for c in meta["contestants"] if c.get("tree_hash")}
        if not meta.get("model") or len(hashes) != len(skills):
            bad.append("no model, or not different skill versions")
        if len(skills) < 2 or len(recs) != len(skills) * len(ids) * int(meta["trials"]) or {
                (r["skill"], r["task"], r["trial"]) for r in recs} != {
                (s, t, k) for s in skills for t in ids for k in range(1, int(meta["trials"]) + 1)}:
            bad.append("runs missing")
        ids_seen: list[str] = []
        for r in recs:
            a = _read_json(d / r["skill"] / r["task"] / f"t{r['trial']}" / "agent.json") or {}
            ran = a.get("subtype") == "error_max_turns" or (not a.get("is_error") and a.get("returncode") == 0)
            if r["status"] in ("ok", "no_output") and (a.get("mode") != "sandbox" or not a.get("usage") or not ran):
                bad.append(f"{r['skill']}/{r['task']}: no sandboxed CLI record")
            if int(r.get("denials") or 0) != len(a.get("permission_denials") or []):
                bad.append(f"{r['skill']}/{r['task']}: refused commands not recorded")
            u = a.get("usage")
            used = sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                                    "cache_read_input_tokens")) if isinstance(u, dict) else 0
            if r["status"] in ("ok", "no_output") and (not used or r.get("tokens") != used):
                bad.append(f"{r['skill']}/{r['task']}: tokens differ from the CLI record")
            if "duration_ms" in a and not -1 <= float(r.get("seconds") or 0) - float(a["duration_ms"]) / 1000 <= 60:
                bad.append(f"{r['skill']}/{r['task']}: seconds differ from what the CLI recorded")
            if a.get("usage") and not any(str(meta.get("model")) in m for m in a.get("modelUsage") or {}):
                bad.append(f"{r['skill']}/{r['task']}: another model than the run says")
            one = _read_json(d / r["skill"] / r["task"] / f"t{r['trial']}" / "run.json")
            if not isinstance(one, dict) or any(
                    one.get(k) != r.get(k) for k in ("tokens", "seconds", "ratio", "status")):
                bad.append(f"{r['skill']}/{r['task']}: run.json differs from results.json")
            ids_seen.append(str(a.get("uuid")))
        if len(set(ids_seen)) != len(ids_seen):
            bad.append("one CLI record stands for several runs")
        if {c["label"]: c.get("tree_hash") for c in meta["contestants"]} != {
                k: v.get("tree_hash") for k, v in (rep.get("contestants") or {}).items()}:
            bad.append("report.json is about other skill versions")
        lost = [r for r in recs if r["status"] not in ("ok", "no_output")]
        if lost:  # nothing was measured there (audit Q9-A-6)
            bad.append(f"not proven: {len(lost)} runs without a result ({lost[0]['status']})")
        for t in ids:
            if sum(all(any(r["skill"] == s and r["task"] == t and r["trial"] == k and r["status"] == "ok" for r in recs)
                       for s in skills) for k in range(1, int(meta["trials"]) + 1)) < 2:
                bad.append(f"{t}: fewer than 2 trials in which every skill produced an output")
        if not bad:
            bad = _replay_mismatch(d, recs, meta) + _decisions_mismatch(rep, recs, skills, ids)
            summ = json.loads(json.dumps(harness.summarise(recs, ts)))  # audit Q9-D-2
            sep = json.loads(json.dumps(harness.discrimination(recs)))
            if rep.get("discrimination") != sep or any(rep["contestants"][s].get("eval") != {
                    k: v for k, v in summ[s].items() if k != "per_record"} for s in skills):
                bad.append("report.json's scores, tokens, times or separation differ from the runs")
        disc, dec = rep.get("discrimination") or {}, rep.get("decisions") or [{}]
        out.append(Check(f"P9.3 live {name} pack", not bad, "; ".join(bad[:3]) or
                         f"{' vs '.join(sorted(skills))}: {len(recs)} runs, {disc.get('separating_tasks')}/{len(ids)} "
                         f"tasks separate, {dec[0].get('decision')}"))
    return out


def _ci_check() -> Check:
    f = ROOT / ".github" / "workflows" / "ci.yml"
    t = f.read_text(encoding="utf-8") if f.is_file() else ""
    miss = [x for x in ("3.11", "3.12", "3.13", "3.14", "ubuntu-", "macos-", "windows-", "pytest", "ruff", "mypy")
            if x not in t]
    loose = [u for u in re.findall(r"uses:\s*(\S+)", t) if not re.search(r"@[0-9a-f]{40}$", u)]
    inst = _read_json(LIVE9 / "install.json") or {}
    if not (inst.get("uvx_checkout") and inst.get("uvx_wheel") and inst.get("tool_install")):
        miss.append("evals/live/phase9/install.json")
    return Check("P9.5 CI matrix (3.11-3.14, Linux/macOS/Windows, pinned actions) and one-command install",
                 not miss and not loose, f"missing {miss}; unpinned {loose}" if miss or loose else "ok")


def phase9() -> list[Check]:
    P = "tests/test_phase9.py::"
    prior = [Check(f"p8 {c.id}", c.ok, c.detail) for c in PHASES[8]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]
    return [
        nodes_passed("P9.1 discovery tests (custom text, quota, resume, offline, provenance, gap, none better)",
                     [P + n for n in ("test_custom_interest_end_to_end_with_provenance_and_gap",
                                      "test_text_output_shows_link_commit_and_gap_status",
                                      "test_none_better_is_said_plainly",
                                      "test_quota_runs_out_keeps_partial_results_and_resumes",
                                      "test_offline_sends_nothing",
                                      "test_file_content_is_checked_against_its_git_hash",
                                      "test_search_terms_never_contain_installed_names",
                                      "test_partly_read_candidate_is_marked_and_loses_security_points",
                                      "test_interests_and_bad_input", "test_every_requested_category_exists")]),
        live_discovery(),
        nodes_passed("P9.2 watch tests (launchd + Task Scheduler)",
                     [P + n for n in ("test_missed_runs_are_made_up_once_not_once_per_day",
                                      "test_begin_says_why_it_runs", "test_bad_times_and_states_are_refused_or_safe",
                                      "test_plists_for_daily_and_weekly", "test_install_run_status_uninstall",
                                      "test_install_that_cannot_start_leaves_nothing",
                                      "test_a_foreign_job_file_is_never_touched",
                                      "test_job_is_refused_where_it_could_not_keep_working",
                                      "test_scheduled_start_with_nothing_due_does_no_work",
                                      "test_a_failed_scheduled_run_is_reported", "test_windows_task_xml",
                                      "test_identical_copies_you_manage_reach_the_digest_as_remove")]),
        live_watch(),
        nodes_passed("P9.3 pack tests (reference/alternative = 1, naive/untouched < 0.9, garbage, sandbox only)",
                     [P + n for n in ("test_pack_task_separates_good_from_weak_answers",
                                      "test_pack_checkers_survive_garbage",
                                      "test_packs_have_four_tasks_and_known_capabilities",
                                      "test_model_code_never_runs_without_a_sandbox",
                                      "test_graded_code_cannot_reach_out_or_see_the_answers",
                                      "test_printing_a_fake_result_line_does_not_help",
                                      "test_a_pack_run_reports_replays_and_decides",
                                      "test_check_suggests_the_right_pack")]),
        *live_packs(),
        nodes_passed("P9.4 notification tests (once per change, quiet, off; email/webhook off by default)",
                     [P + n for n in ("test_notification_has_title_count_top_finding_and_link",
                                      "test_one_notification_per_change_and_none_when_quiet_or_off",
                                      "test_quiet_hours_window", "test_nothing_is_sent_out_by_default",
                                      "test_webhook_sends_only_the_summary_once",
                                      "test_webhook_and_email_settings_are_validated",
                                      "test_email_goes_through_your_server_and_never_logs_in_without_tls")]),
        nodes_passed("P9.7 regression tests for every fixed audit finding",
                     [P + n for n in ("test_incomplete_copies_cannot_be_pinned_planned_or_evaluated",
                                      "test_a_short_reread_keeps_the_full_copy_and_the_block",
                                      "test_outbound_summary_has_no_paths_and_no_skill_text",
                                      "test_channels_that_miss_a_setting_say_so",
                                      "test_status_says_what_could_not_be_checked",
                                      "test_partial_results_are_always_named",
                                      "test_own_words_find_an_installed_skill_by_its_text",
                                      "test_a_candidate_that_is_not_better_is_no_news",
                                      "test_every_topic_is_heard_and_the_rest_is_counted",
                                      "test_capabilities_are_kept_per_topic",
                                      "test_quota_belongs_to_the_token_in_use",
                                      "test_secondary_limit_stops_further_requests",
                                      "test_config_mistakes_never_erase_or_crash",
                                      "test_malformed_answers_never_hide_local_findings",
                                      "test_a_change_is_announced_even_if_the_run_dies_before_telling",
                                      "test_a_run_that_only_met_the_lock_is_made_up",
                                      "test_run_now_waits_for_its_own_run",
                                      "test_status_and_exit_codes_match_the_truth",
                                      "test_the_topics_take_turns_during_an_outage",
                                      "test_no_connection_attempt_without_consent",
                                      "test_graded_code_cannot_flood_memory_or_leave_processes",
                                      "test_hostile_output_never_hangs_a_checker",
                                      "test_one_mistake_is_never_a_full_score",
                                      "test_other_correct_forms_are_accepted",
                                      "test_a_failed_service_is_never_a_verdict",
                                      "test_a_cli_failure_is_recorded_as_such",
                                      "test_ranking_blocked_last_then_rubric_never_stars",
                                      "test_a_failed_notifier_is_reported",
                                      "test_files_of_two_versions_are_never_mixed",
                                      "test_a_commit_newer_than_the_files_is_not_claimed",
                                      "test_a_daily_run_looks_every_day_and_cached_data_keeps_its_age",
                                      "test_a_block_ends_when_the_flagged_file_is_clean",
                                      "test_a_kept_block_is_shown_and_ranked_as_blocked",
                                      "test_digest_never_contradicts_discover_about_better",
                                      "test_completeness_belongs_to_the_repository_it_came_from",
                                      "test_links_submodules_and_cut_off_lists_make_a_copy_incomplete",
                                      "test_one_odd_repository_never_hides_the_others",
                                      "test_local_webhook_ignores_a_proxy",
                                      "test_hand_edited_config_never_crashes",
                                      "test_a_heavy_file_costs_its_own_run_only",
                                      "test_graded_code_cannot_fill_the_disk",
                                      "test_an_unsent_notification_is_added_to_the_next_one",
                                      "test_only_watched_topics_are_news_and_saved_ones_reach_check",
                                      "test_install_is_only_for_something_new",
                                      "test_a_schedule_problem_names_the_command_that_restores_it",
                                      "test_a_sentence_works_as_a_topic",
                                      "test_the_answer_line_mentions_an_update",
                                      "test_a_draft_before_a_service_failure_is_not_scored",
                                      "test_a_lost_run_stays_lost_whatever_its_output_looks_like",
                                      "test_weak_runs_after_a_denial_never_support_a_replace",
                                      "test_live_evidence_checks_refuse_gaps",
                                      "test_grading_never_imports_from_the_current_folder",
                                      "test_small_heavy_files_are_graded_apart",
                                      "test_installed_skills_are_reread_wherever_they_rank",
                                      "test_a_block_stays_until_every_file_was_read",
                                      "test_files_that_are_not_utf8_stay_byte_for_byte",
                                      "test_a_large_file_does_not_stop_the_others",
                                      "test_a_commit_pushed_during_the_pause_is_not_claimed",
                                      "test_the_result_line_says_what_happened_to_full_matches",
                                      "test_next_step_after_worth_testing_exists",
                                      "test_nothing_installed_is_said_to_go_by_name",
                                      "test_a_rescored_run_reaches_the_same_decision",
                                      "test_a_lost_run_stays_lost_when_its_checker_crashes",
                                      "test_one_repository_with_an_incomplete_and_a_complete_skill",
                                      "test_check_compares_again_after_an_install",
                                      "test_report_finds_or_asks_for_the_installed_label",
                                      "test_skipped_topics_are_named_as_you_typed_them",
                                      "test_an_incomplete_copy_is_refused_however_its_source_is_written",
                                      "test_a_console_without_utf8_never_crashes",
                                      "test_a_source_discover_never_listed_is_read_too",
                                      "test_a_source_that_is_only_a_repository_is_said",
                                      "test_a_moved_source_is_followed",
                                      "test_a_topic_that_could_not_be_read_is_said",
                                      "test_the_digest_compares_again_after_an_install",
                                      "test_topics_keep_half_of_the_quota",
                                      "test_eval_decisions_are_about_versions_not_labels_or_folders",
                                      "test_evaluated_means_this_version_against_what_you_have",
                                      "test_the_consent_notice_names_what_is_sent",
                                      "test_a_fake_utf16_mark_does_not_hide_a_command",
                                      "test_a_failing_grader_never_gives_a_verdict",
                                      "test_wrong_answers_the_checks_once_missed",
                                      "test_a_submit_button_outside_the_form_can_belong_to_it",
                                      "test_the_gate_refuses_edited_pack_evidence",
                                      "test_the_gate_accepts_the_real_pack_and_survives_nonsense",
                                      "test_a_file_of_3_kb_is_graded_in_its_own_process",
                                      "test_two_installed_labels_ask_which_one_is_current",
                                      "test_a_move_without_a_change_keeps_the_source",
                                      "test_the_suggested_upstream_check_works_on_its_own",
                                      "test_moved_or_deleted_candidates_are_not_news",
                                      "test_every_search_hit_gets_its_turn",
                                      "test_a_lock_entry_leads_to_the_skills_folder",
                                      "test_a_dangerous_new_version_is_not_recommended",
                                      "test_check_counts_all_and_installs_into_the_given_home",
                                      "test_a_folder_name_cannot_forge_lines",
                                      "test_a_block_follows_the_skill",
                                      "test_nul_bytes_do_not_hide_a_command",
                                      "test_a_redirect_is_logged",
                                      "test_one_run_folder_used_twice_keeps_no_old_verdict",
                                      "test_a_changed_candidate_folder_is_not_offered",
                                      "test_a_grading_run_that_never_starts_is_no_verdict",
                                      "test_html_values_are_case_insensitive",
                                      "test_the_newest_decision_about_a_pair_counts",
                                      "test_another_skill_of_the_same_name_is_no_move",
                                      "test_two_copies_in_one_repository_are_one_source",
                                      "test_a_skill_at_the_top_of_its_repository",
                                      "test_a_repository_that_is_gone_is_no_longer_offered",
                                      "test_unopened_repositories_wait_and_broken_ones_move_back",
                                      "test_two_topics_and_a_new_branch_name_are_not_news",
                                      "test_a_lost_report_is_no_evaluation",
                                      "test_a_block_stays_with_its_own_folder",
                                      "test_two_blocked_folders_of_one_name_keep_their_blocks",
                                      "test_refused_contacts_are_logged_too",
                                      "test_nul_bytes_hide_nothing_whatever_the_mark",
                                      "test_an_old_report_never_overrules_a_newer_eval",
                                      "test_every_contestant_needs_its_own_label",
                                      "test_leftovers_of_an_interrupted_run_are_not_replayed",
                                      "test_the_page_language_may_be_in_any_case",
                                      "test_unread_hits_qualify_the_answer",
                                      "test_project_skills_are_not_announced_again",
                                      "test_only_what_a_skill_says_about_itself_counts",
                                      "test_a_run_that_dies_early_is_reported",
                                      "test_a_refused_change_keeps_the_old_schedule",
                                      "test_an_online_job_with_nothing_to_look_for_says_so",
                                      "test_lists_and_sections_are_no_statement_about_the_skill",
                                      "test_following_the_limit_hint_reads_everything",
                                      "test_news_about_a_user_skill_belongs_to_no_project",
                                      "test_the_restored_job_is_the_old_one",
                                      "test_a_lost_newer_report_does_not_block_a_valid_one",
                                      "test_an_unfinished_run_now_names_what_helps",
                                      "test_one_of_two_copies_moves_ahead",
                                      "test_all_unread_hits_are_counted_until_they_are_read",
                                      "test_the_top_of_a_repository_is_not_any_skill",
                                      "test_a_source_that_was_never_there_is_not_guessed",
                                      "test_a_name_from_the_index_finds_the_folder_that_is_left",
                                      "test_an_offline_run_does_not_revive_what_is_gone",
                                      "test_a_block_follows_the_folder",
                                      "test_a_long_description_does_not_stall",
                                      "test_data_and_automation_share_their_evals",
                                      "test_labels_are_plain_folder_names",
                                      "test_one_huge_skill_does_not_use_up_the_hour",
                                      "test_a_known_skill_never_inherits_a_block",
                                      "test_a_block_follows_onto_another_skill",
                                      "test_the_copy_you_updated_from_leaves_the_old_one_behind",
                                      "test_a_lagging_copy_is_no_update",
                                      "test_what_was_read_earlier_counts_in_the_answer",
                                      "test_an_archived_source_of_a_project_skill_is_said_once",
                                      "test_broken_repositories_do_not_keep_the_slots",
                                      "test_a_branch_with_a_slash_gives_working_instructions",
                                      "test_a_failed_search_forgets_no_hits",
                                      "test_names_are_compared_as_the_index_writes_them",
                                      "test_a_rewritten_copy_is_no_update",
                                      "test_the_rest_of_the_news_can_be_listed",
                                      "test_the_filing_never_changes_the_decision",
                                      "test_a_better_skill_is_announced_once_under_both_names",
                                      "test_a_newer_tie_says_which_replace_it_ends",
                                      "test_a_replace_that_check_will_not_use_says_so",
                                      "test_a_label_is_no_file_of_the_run",
                                      "test_a_replace_about_another_version_says_so",
                                      "test_no_sandbox_is_never_a_missing_capability",
                                      "test_the_gate_measures_the_gap_itself",
                                      "test_an_installed_copy_keeps_its_answers_to_itself",
                                      "test_a_block_follows_a_copy_made_earlier",
                                      "test_folder_names_never_reach_the_terminal_raw",
                                      "test_news_from_github_search_can_be_listed_too",
                                      "test_three_copies_know_each_other",
                                      "test_copies_that_differed_from_the_start",
                                      "test_copies_in_random_worlds",
                                      "test_what_online_digests_found_can_be_listed_offline",
                                      "test_a_run_is_never_filed_under_what_it_did_not_measure",
                                      "test_another_report_of_the_same_run_says_what_it_drops",
                                      "test_folders_that_move_and_vanish_in_random_worlds",
                                      "test_a_newer_copy_is_read_right_after_its_source",
                                      "test_links_and_cut_off_lists_say_nothing_about_folders",
                                      "test_the_skill_you_replaced_is_no_news",
                                      "test_an_announced_candidate_is_never_new_again",
                                      "test_the_same_skill_in_two_repositories_is_announced_once",
                                      "test_another_skill_in_a_new_folder_of_that_name_is_no_move",
                                      "test_a_folder_renamed_in_case_only_is_the_same_one",
                                      "test_hits_without_your_words_in_their_name_are_read_too",
                                      "test_odd_state_files_never_stop_discovery",
                                      "test_a_folder_name_with_a_space_keeps_its_address",
                                      "test_the_warning_follows_a_copy_of_the_same_name",
                                      "test_a_clean_skill_that_moves_in_two_steps_stays_clean",
                                      "test_hundreds_of_copies_never_fill_a_run",
                                      "test_a_decision_filed_wrongly_by_an_earlier_version_does_not_count",
                                      "test_the_same_version_twice_in_a_run_never_wins_by_order",
                                      "test_a_report_about_changed_skills_proves_nothing",
                                      "test_what_you_pinned_or_confirmed_beats_a_lock_file",
                                      "test_a_lock_entry_is_about_its_own_folder_only",
                                      "test_your_confirmation_beats_the_skills_own_claim",
                                      "test_an_edited_candidate_is_not_called_new",
                                      "test_a_newer_eval_with_swapped_roles_ends_the_older_one",
                                      "test_a_better_skill_is_not_hidden_by_a_swapped_eval",
                                      "test_one_unreadable_folder_does_not_hide_the_others",
                                      "test_hits_left_out_by_name_are_always_counted",
                                      "test_an_address_copied_from_a_browser_is_the_same_one",
                                      "test_thousands_of_copies_take_no_time",
                                      "test_an_updated_copy_does_not_lose_the_source_of_the_other",
                                      "test_what_you_said_about_one_copy_counts_for_identical_ones",
                                      "test_an_edit_does_not_bring_the_replaced_source_back",
                                      "test_an_upgrade_announces_nothing_again",
                                      "test_decisions_of_an_earlier_version_are_one_per_pair",
                                      "test_your_confirmation_outlives_a_fork",
                                      "test_a_pin_that_names_only_the_repository_hides_no_folder",
                                      "test_a_lost_newer_eval_with_swapped_roles_still_counts",
                                      "test_a_known_copy_that_gets_new_unread_files_is_warned_about",
                                      "test_a_clean_source_next_to_a_flagged_copy_stays_clean",
                                      "test_a_percent_sign_in_a_folder_name_is_no_encoding",
                                      "test_a_fork_does_not_get_the_lock_source_of_the_original",
                                      "test_an_edit_does_not_make_your_own_skill_a_candidate",
                                      "test_after_a_replacement_and_an_edit_neither_skill_is_news",
                                      "test_the_newest_confirmation_counts_after_an_edit",
                                      "test_a_rollback_of_an_older_versions_replacement_brings_the_source_back",
                                      "test_two_versions_of_one_skill_are_told_apart",
                                      "test_the_flagged_path_is_never_cleared_unread",
                                      "test_deep_folders_take_no_time",
                                      "test_plan_and_apply_obey_the_newest_eval",
                                      "test_the_date_of_a_lost_eval_is_not_forgotten",
                                      "test_a_proven_replace_is_not_lost_when_you_edit_or_update",
                                      "test_another_skill_of_your_own_gets_no_source_from_the_folder",
                                      "test_an_edit_of_an_ambiguous_skill_elects_no_source",
                                      "test_a_rollback_brings_the_source_of_an_edited_skill_back",
                                      "test_a_renamed_folder_keeps_its_source",
                                      "test_the_database_is_yours_only_and_forgets",
                                      "test_the_eval_you_ran_again_answers_the_old_one",
                                      "test_a_rewritten_upstream_or_another_winner_does_not_confuse_the_note",
                                      "test_an_eval_of_your_own_update_does_not_hide_the_winner",
                                      "test_reading_an_old_report_does_not_make_it_the_newest",
                                      "test_two_folders_that_swap_names_keep_their_sources",
                                      "test_a_link_to_the_flagged_folder_is_no_clean_copy",
                                      "test_the_state_folder_is_yours_only",
                                      "test_printing_an_old_report_again_keeps_its_result",
                                      "test_a_newer_version_of_the_candidate_answers_too",
                                      "test_check_shows_every_eval_discover_counts",
                                      "test_a_skill_that_takes_over_a_name_keeps_its_own_source",
                                      "test_a_project_folder_that_may_not_be_listed_stops_nothing",
                                      "test_a_run_answers_for_any_role_after_a_change",
                                      "test_one_run_with_two_installed_skills_answers_for_both",
                                      "test_a_backup_you_put_back_keeps_the_confirmed_source",
                                      "test_commands_in_the_docs_can_be_pasted_into_zsh",
                                      "test_a_home_folder_in_a_skill_argument_is_expanded",
                                      "test_a_skill_that_changes_during_a_run_is_tested_as_it_was",
                                      "test_a_skill_with_a_hard_link_is_still_refused_in_a_run",
                                      "test_a_report_the_job_may_not_read_still_counts",
                                      "test_another_skill_in_the_same_local_folder_answers_no_eval",
                                      "test_an_older_backup_keeps_the_confirmed_source",
                                      "test_a_report_needs_no_folder_that_was_measured",
                                      "test_only_the_newest_version_of_a_candidate_counts",
                                      "test_a_relative_skill_path_is_found_from_elsewhere",
                                      "test_skills_the_job_may_not_read_are_said_and_not_forgotten",
                                      "test_a_refused_file_name_draws_nothing",
                                      "test_skills_the_job_may_not_read_are_not_uninstalled",
                                      "test_a_file_the_job_may_not_read_changes_no_skill",
                                      "test_two_skills_of_one_repository_are_two_candidates",
                                      "test_the_printed_eval_of_a_newer_version_answers_the_older_one",
                                      "test_a_finding_that_comes_back_is_told_although_another_folder_is_shut",
                                      "test_folders_that_may_not_be_entered_stop_no_command",
                                      "test_a_dangerous_change_is_told_although_another_file_may_not_be_read",
                                      "test_an_unrelated_shut_folder_holds_no_news_back",
                                      "test_an_eval_that_failed_overrules_nothing",
                                      "test_a_shut_desktop_app_folder_uninstalls_nothing",
                                      "test_many_recorded_evals_stay_fast",
                                      "test_a_run_folder_the_job_may_not_read_is_read_later",
                                      "test_a_skill_that_cannot_be_opened_stops_no_digest",
                                      "test_a_managed_copy_is_not_replaced_with_a_version_never_evaluated",
                                      "test_what_is_another_version_of_a_candidate",
                                      "test_what_an_unreadable_skill_said_is_told_once",
                                      "test_a_first_eval_that_failed_does_not_count_as_one",
                                      "test_one_odd_folder_stops_no_report",
                                      "test_a_danger_that_looks_like_an_old_one_is_told",
                                      "test_what_was_measured_on_a_removed_skill_goes_with_it",
                                      "test_an_eval_is_asked_for_again_only_if_that_can_help")]),
        _ci_check(),
        Check("P9.7 phase 1-8 machine checks still pass (G0.8 superseded by phase 9)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]


LIVE10 = ROOT / "evals" / "live" / "phase10" / "watchlist.json"
LIVE10_STEPS = ("nothing installed before", "topics added, nothing installed for them",
                "launchd run: best finding per topic, one notification", "second run is silent",
                "a later real look tells nothing but what is new or changed",
                "muted: a real change stays silent",
                "snoozed: a real change stays silent", "active again: the change is told once, one notification",
                "only skills.sh and api.github.com were asked", "uninstall leaves nothing")


def live_watchlist() -> Check:
    from .watchlist import MIN_STATIC
    name = "P10.6 live watchlist with trading and crypto (evals/live/phase10/watchlist.json)"
    d = _read_json(LIVE10)
    if not isinstance(d, dict):
        return Check(name, False, "missing: NOT PROVEN")
    try:
        steps = {s["step"]: s for s in d["steps"]}
        bad = [n for n in LIVE10_STEPS if steps.get(n, {}).get("ok") is not True]
        bad += [str(s["step"]) for s in d["steps"] if s["ok"] is not True]
        bad += [] if d["passed"] is True and len(steps) == len(d["steps"]) else ["the run itself did not pass"]
        found = d["findings"]
        for t in ("trading", "crypto"):
            f = found[t]
            if f.get("none"):  # an honest none: everything was read and nothing reached the threshold
                bad += [] if f["complete"] is True else [f"{t}: neither a finding nor a complete look"]
            elif not re.fullmatch(r"https://github\.com/[^/\s]+/[^/\s]+/tree/\S+", f["url"]) or \
                    not MIN_STATIC <= float(f["static"]) <= 60 or not all(
                        f["sections"].get(x) is True for x in ("why", "pros", "cons", "risks", "install")):
                bad.append(f"{t}: incomplete finding")
        hosts = set(steps["only skills.sh and api.github.com were asked"]["hosts"])
        banners = [steps[LIVE10_STEPS[i]]["macos_banners"] for i in (2, 3, 5, 6, 7)]
        if hosts != {"skills.sh", "api.github.com"} or banners != [1, 0, 0, 0, 1]:
            bad.append(f"hosts {sorted(hosts)}, banners {banners}")
        again = steps[LIVE10_STEPS[4]]
        if not (again["looked_again"] is True and int(again["requests"]) > 0 and again["macos_banners"] == bool(
                again["kinds"]) and set(again["kinds"]) <= {"new", "changed"}):
            bad.append("the later look asked nothing")
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        return Check(name, False, f"malformed: {type(e).__name__}")
    return Check(name, not bad, f"failing: {list(dict.fromkeys(bad))[:4]}" if bad else
                 f"macOS {d.get('macos')}, {len(steps)} steps; " + "; ".join(
                     f"{t}: {f.get('name') or 'none good enough'}" for t, f in found.items()))


def phase10() -> list[Check]:
    P = "tests/test_phase10.py::"
    prior = [Check(f"p9 {c.id}", c.ok, c.detail) for c in PHASES[9]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]
    return [
        nodes_passed("P10.1 watchlist commands", [P + n for n in (
            "test_the_watchlist_commands", "test_bad_watchlist_input_changes_nothing",
            "test_hand_edited_pauses_never_crash", "test_saved_interests_are_the_same_list",
            "test_every_printed_watch_command_works", "test_removing_a_topic_you_have_a_skill_for_tells_no_backlog",
            "test_after_installing_the_best_the_list_says_so", "test_the_list_promises_only_what_will_happen",
            "test_next_steps_fit_the_schedule_you_have", "test_after_an_install_no_worse_one_looks_better")]),
        nodes_passed("P10.2 first the best, then only new or changed, above the threshold",
                     [P + n for n in (
                         "test_crypto_means_coins_not_cryptography",
                         "test_first_look_tells_the_best_and_then_silence",
                         "test_later_only_new_or_changed_skills_are_news",
                         "test_an_older_hit_read_later_is_news_only_if_it_beats_the_best",
                         "test_none_good_enough_is_said_and_not_notified",
                         "test_blocked_and_unfit_skills_are_never_findings", "test_the_threshold_is_the_published_one",
                         "test_a_topic_you_have_a_skill_for_is_compared_with_it",
                         "test_a_new_repository_that_is_opened_late_is_still_new",
                         "test_old_repositories_are_not_new_after_a_failed_search",
                         "test_a_skill_listed_while_a_search_fails_is_told",
                         "test_an_unread_new_skill_that_is_missing_for_a_day_stays_new",
                         "test_unusable_new_hits_do_not_stop_the_rotation",
                         "test_junk_among_the_new_hits_hides_no_change[off topic]",
                         "test_junk_among_the_new_hits_hides_no_change[blocked]",
                         "test_junk_among_the_new_hits_hides_no_change[gone]",
                         "test_check_and_the_digest_name_the_same_best",
                         "test_with_a_skill_of_yours_the_best_is_one_that_beats_it",
                         "test_a_changed_star_count_is_never_news", "test_popularity_in_the_skills_index_is_never_news",
                         "test_a_skill_at_the_top_of_its_repository_is_told[raw]",
                         "test_a_skill_at_the_top_of_its_repository_is_told[api]",
                         "test_a_half_read_score_never_drops_a_new_skill[raw]",
                         "test_a_half_read_score_never_drops_a_new_skill[api]",
                         "test_uninstalling_a_skill_is_no_news", "test_a_refused_snooze_adds_nothing",
                         "test_the_install_commands_work_when_the_folder_name_is_taken",
                         "test_a_hit_that_comes_to_fit_the_topic_has_changed", "test_many_later_changes_are_all_told",
                         "test_what_was_told_for_one_topic_is_not_told_again_for_another",
                         *[f"test_a_copy_of_an_old_skill_is_not_new[{d}-{c}]" for d in (1, 5) for c in ("raw", "api")],
                         *[f"test_a_later_change_of_a_partly_read_skill_is_told[{d}-{n}-{c}]" for d in (1, 6)
                           for n in (0, 1, 4) for c in ("raw", "api")],
                         "test_held_news_is_read_again_before_it_is_told[raw]",
                         "test_held_news_is_read_again_before_it_is_told[api]",
                         "test_a_backslash_in_a_folder_name_does_not_break_the_commands",
                         *[f"test_the_count_of_what_was_read_is_true[{n}-{c}]" for n in (0, 1, 2, 5, 9, 20)
                           for c in ("raw", "api")],
                         "test_a_run_without_connection_is_no_look", "test_the_notification_names_every_topic_once",
                         "test_commands_of_an_old_digest_pin_nothing_newer", "test_every_topic_can_be_muted",
                         "test_a_skill_at_two_addresses_that_has_to_wait_is_told[raw]",
                         "test_a_skill_at_two_addresses_that_has_to_wait_is_told[api]",
                         *[f"test_a_skill_at_two_addresses_survives_a_small_quota[{n}]" for n in (16, 18, 21)],
                         *[f"test_what_another_topic_saw_change_is_no_news[{o}-{c}]"
                           for o in (True, False) for c in ("raw", "api")],
                         *[f"test_a_new_skill_a_manual_look_found_is_still_told[{h}-{c}]"
                           for h in ("no route", "no quota", "--offline") for c in ("raw", "api")],
                         "test_a_repository_that_moves_up_is_not_new", "test_the_status_promises_only_what_will_run",
                         "test_the_best_of_two_folders_of_one_name_is_read_again[raw]",
                         "test_the_best_of_two_folders_of_one_name_is_read_again[api]",
                         "test_the_time_of_the_last_commit_counts[-1]", "test_the_time_of_the_last_commit_counts[1]",
                         "test_a_new_folder_in_an_opened_repository_is_told",
                         "test_the_best_of_many_is_read_at_every_look",
                         *[f"test_a_changed_skill_is_compared_again_for_every_topic[{b}-{d}-{c}]"
                           for b in (True, False) for d in (5, 6, 7, 8) for c in ("raw", "api")],
                         "test_the_first_finding_names_what_still_waits",
                         *[f"test_a_new_skill_in_an_old_repository_is_told[{o}-{w}-{c}]"
                           for o in (True, False) for w in (True, False) for c in ("raw", "api")],
                         "test_the_next_step_fits_the_system", "test_the_age_of_what_was_read_is_said",
                         *[f"test_a_best_skill_the_searches_no_longer_name_is_read_again[{e}-{t}-{c}]"
                           for e in (True, False) for t in (True, False) for c in ("raw", "api")],
                         "test_below_the_threshold_nothing_is_news_later_either",
                         "test_a_failed_manual_look_loses_nothing",
                         "test_an_old_folder_without_the_topic_in_its_name_is_not_new",
                         *[f"test_new_skills_survive_a_day_of_errors[{c}-{n}]" for c in ("raw", "api")
                           for n in (1, 3, 6)])]),
        nodes_passed("P10.3 every finding: link, why, pros, cons, risks, working install commands", [P + n for n in (
            "test_a_finding_has_everything_and_its_commands_work",
            "test_a_finding_that_could_not_be_read_in_full_says_so",
            "test_a_danger_in_an_unread_file_is_found_before_it_is_recommended",
            "test_files_that_are_never_downloaded_are_a_risk", "test_a_cut_off_file_list_is_a_risk",
            "test_every_told_skill_is_read_in_full_first", "test_an_unread_script_is_named_before_the_documents",
            "test_a_clean_twin_never_speaks_for_a_dangerous_skill", "test_a_best_skill_that_turns_dangerous_is_dropped",
            "test_the_plan_command_works_for_a_name_with_a_dash", "test_the_reason_names_what_was_compared",
            "test_an_off_topic_read_never_leaves_an_old_scan",
            *[f"test_names_that_differ_only_in_case_are_blocked[files{i}-{c}]" for i in range(3)
              for c in ("raw", "api")],
            *[f"test_nothing_is_told_before_it_was_read_in_full[{n}]" for n in (3, 4, 5, 6, 7)])]),
        nodes_passed("P10.4 one notification, nothing told twice, mute, snooze, quiet", [P + n for n in (
            "test_one_notification_that_names_every_topic", "test_one_skill_for_two_topics_is_told_once",
            "test_what_was_told_is_never_told_again", "test_muted_and_snoozed_topics_are_not_searched_or_told",
            "test_quiet_hours_and_off_write_but_do_not_notify",
            "test_a_digest_that_was_not_written_is_told_next_time",
            "test_a_long_name_does_not_push_out_not_evaluated", "test_one_new_skill_at_two_addresses_is_one_finding",
            "test_damaged_state_never_stops_a_digest", "test_many_news_at_once_are_told_over_the_next_digests")]),
        nodes_passed("P10.5 quota shared, partial looks said, offline, no skill names sent", [P + n for n in (
            "test_a_used_up_quota_is_said_and_the_next_run_goes_on", "test_topics_take_turns_when_the_quota_is_small",
            "test_the_topic_unchecked_for_longest_goes_first",
            "test_a_topic_you_asked_for_goes_before_one_you_only_have_a_skill_for",
            "test_a_failed_search_floods_nothing_later", "test_none_good_enough_only_when_everything_was_read",
            "test_a_small_quota_never_ends_in_a_false_none", "test_days_without_quota_never_give_a_skill_up",
            "test_a_dead_repository_does_not_keep_a_topic_open",
            "test_a_skill_whose_age_is_never_known_is_told_in_the_end",
            *[f"test_days_offline_settle_nothing[{c}-{d}]" for c in ("raw-2", "raw-3", "api-3", "api-4", "api-5")
              for d in (1, 2, 4)],
            "test_a_file_that_is_too_large_does_not_keep_a_topic_open",
            *[f"test_a_new_skill_is_told_whenever_the_quota_ends[{n}-{m}]" for n in (2, 3, 4, 5, 6, 7, 9)
              for m in ("raw", "api")],
            "test_offline_sends_nothing_and_requests_hold_topic_words_only")]),
        live_watchlist(),
        Check("P10.7 phase 1-9 machine checks still pass (G0.8 superseded by phase 10)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]


LIVE11 = ROOT / "evals" / "live" / "phase11"


def live_login() -> Check:
    name = "P11.1 live: without a login, with gh's, and in a scheduled job (evals/live/phase11/login*.json)"
    d, job = _read_json(LIVE11 / "login.json"), _read_json(LIVE11 / "login_job.json")
    try:
        assert isinstance(d, dict) and isinstance(job, dict)
        w, g = d["without"], d["with_gh"]
        bad = [k for x in (w, g) for k in ("token_in_output", "token_in_files", "token_in_log") if x[k]]
        bad += [] if d["passed"] is True else ["the run itself did not pass"]
        bad += [] if (w["signed_in"], w["github_says_limit"]) == (False, 60) else ["without a login: not 60 an hour"]
        bad += [] if g["signed_in"] is True and g["source"] == "gh" and int(g["github_says_limit"]) >= 5000 else [
            "gh's login: not 5000 an hour"]
        for x in (w, g):
            bad += [] if x["discover_exit"] == 0 and x["requests"] > 0 else ["discover did not work"]
            bad += [] if x["hosts"] == ["api.github.com", "skills.sh"] else [f"hosts: {x['hosts']}"]
        ok = job["passed"] is True and job["started_by_launchd_and_running"] is True and job[
            "github_answers"] > 60 and job["requests_left_as_the_job_saw_it"] > 60 and not (
            job["token_in_files"] or job["token_in_output"] or job["job_left_behind"])
        bad += [] if ok else ["the scheduled job did not use the login"]
        _, now = _run(["git", "hash-object", "src/skillmatchup/login.py", "src/skillmatchup/netguard.py"])
        bad += [] if d["code"] == job["code"] == now.split() else ["recorded for older login code"]
    except (AssertionError, KeyError, TypeError, ValueError, AttributeError):
        return Check(name, False, "missing or not readable: NOT PROVEN")
    return Check(name, not bad, "; ".join(bad) or f"60 and {g['github_says_limit']} an hour; no token recorded")


def readme_run() -> Check:
    """Every README command, run from a clean clone whose README and code are those of HEAD."""
    name = "P11.4 every README command ran from a clean clone (evals/live/phase11/readme.json)"
    d = _read_json(LIVE11 / "readme.json")
    try:
        assert isinstance(d, dict)
        rows = {r["cmd"]: r for r in d["commands"]}
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        need = [x for b in re.findall(r"```(?:bash|sh)\n(.*?)```", text, re.S) for x in b.splitlines() if x.strip()]
        bad = [f"not recorded: {c}" for c in need if c not in rows]
        bad += [f"failed: {c}" for c, r in rows.items() if r["ran"] and r["exit"] != 0]
        bad += [f"no reason: {c}" for c, r in rows.items() if not r["ran"] and not r.get("why")]
        bad += [f"not run: {c}" for c, r in rows.items() if not r["ran"] and not c.startswith(
            ("pipx", "npx", "mkdir -p ~/.claude/skills/skillmatchup"))]
        bad += [] if d["passed"] is True and d.get("job_left_behind") is False else ["the run itself did not pass"]
        _, now = _run(["git", "rev-parse", "HEAD:README.md", "HEAD:src"])
        bad += [] if now.split() == [d["readme"], d["src"]] else ["recorded for another README or other code: run "
                                                                  "scripts/check_readme.py again"]
    except (AssertionError, KeyError, TypeError, AttributeError):
        return Check(name, False, "missing or not readable: NOT PROVEN")
    return Check(name, not bad, "; ".join(bad[:4]) or f"{d['ran']} ran, not run: " + ", ".join(
        f"{c} ({r['why']})" for c, r in rows.items() if not r["ran"]))


def export_run() -> Check:
    name = "P11.5 the public export's own tests pass in it (evals/live/phase11/export.json)"
    d = _read_json(LIVE11 / "export.json")
    try:
        assert isinstance(d, dict)
        bad = [] if d["passed"] is True and " failed" not in d["tests"] else ["its tests did not pass"]
        bad += [] if (d["commits"], d["remotes"]) == (1, 0) else ["not one commit without a remote"]
        bad += [] if _run(["git", "rev-parse", "HEAD:src"])[1].strip() == d["src"] else ["recorded for other code"]
    except (AssertionError, KeyError, TypeError):
        return Check(name, False, "missing or not readable: NOT PROVEN")
    return Check(name, not bad, "; ".join(bad) or f"{d['files']} files, one commit; {d['tests']}")


def phase11() -> list[Check]:
    P = "tests/test_phase11.py::"
    prior = [Check(f"p10 {c.id}", c.ok, c.detail) for c in PHASES[10]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]
    need = ["docs/README.md", "docs/COMMANDS.md", "docs/ARCHITECTURE.md", "docs/SAFETY.md", "docs/EVALS.md",
            "docs/LIMITS.md", "docs/GITHUB_LOGIN.md", "examples/README.md", ".github/ISSUE_TEMPLATE/bug_report.yml",
            ".github/ISSUE_TEMPLATE/feature_request.yml", ".github/PULL_REQUEST_TEMPLATE.md", "SECURITY.md",
            "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "CHANGELOG.md", "docs/releases/v0.1.0.md"]
    gone = [p for p in need if not (ROOT / p).is_file()]
    names = (ROOT / "docs" / "NAMES.md").read_text(encoding="utf-8")
    m = re.search(r"\*\*skillmatchup\*\* rechecked (\d{4}-\d\d-\d\d): (.*?)\n\n", names, re.S)
    links = [x for x in ("https://github.com/skillmatchup", "https://pypi.org/project/skillmatchup/",
                         "https://www.npmjs.com/package/skillmatchup") if not m or x not in m[2]]
    return [
        nodes_passed("P11.1 optional GitHub login (tests)", [P + n for n in (
            "test_without_a_login_nothing_changes",
            "test_a_token_goes_to_the_api_host_only_and_is_kept_nowhere[GITHUB_TOKEN]",
            "test_a_token_goes_to_the_api_host_only_and_is_kept_nowhere[GH_TOKEN]",
            "test_gh_is_asked_only_after_it_was_switched_on",
            *[f"test_gh_that_cannot_help_is_said_and_costs_nothing[{w}]" for w in ("no gh", "signed out", "junk")],
            "test_a_refused_token_is_said_once_and_the_run_goes_on",
            "test_an_organisation_that_wants_sso_is_read_without_the_login",
            "test_private_repositories_are_never_candidates", "test_a_login_has_its_own_limit",
            "test_a_login_that_runs_out_says_when_it_goes_on[raw]",
            "test_a_login_that_runs_out_says_when_it_goes_on[api]", "test_a_token_that_cannot_be_one_is_never_sent",
            "test_auth_asks_before_it_sends", "test_gh_is_never_taken_from_the_current_folder",
            "test_ended_limits_of_old_logins_are_dropped", "test_offline_never_asks_gh",
            "test_search_drops_private_rows_even_from_the_cache",
            "test_a_private_repository_that_the_index_still_lists_is_not_read[raw]",
            "test_a_private_repository_that_the_index_still_lists_is_not_read[api]",
            "test_what_was_fetched_is_found_offline_whatever_the_login[with]",
            "test_what_was_fetched_is_found_offline_whatever_the_login[without]",
            "test_a_refused_login_reads_no_more_than_no_login", "test_a_refused_gh_login_is_not_used_again",
            "test_a_gh_that_fails_or_hangs_gives_no_login", "test_a_used_up_limit_holds_back_only_its_owner",
            "test_a_run_from_the_home_folder_counts_each_skill_once",
            "test_a_lock_file_in_the_home_folder_names_the_source")]),
        live_login(),
        nodes_passed("P11.2 README parts; pictures show recorded output only", [P + n for n in (
            "test_the_readme_has_every_part", "test_the_pictures_show_recorded_output_only")]),
        Check("P11.3 docs, examples, templates, community files", not gone, f"missing: {gone}" if gone else "ok"),
        nodes_passed("P11.3 links and anchors work; CI matrix; no CI by itself while private", [P + n for n in (
            "test_every_relative_link_and_anchor_in_the_docs_works",
            "test_a_private_repository_starts_no_ci_by_itself")]),
        readme_run(),
        export_run(),
        Check("P11.5 name rechecked with links (clean export: P8.6)", bool(m) and not links,
              f"skillmatchup, {m[1]}" if m and not links else f"docs/NAMES.md lacks the recheck or {links}"),
        Check("P11.6 phase 1-10 machine checks still pass (G0.8 superseded by phase 11)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]



FORMER = "skill" + "radar"  # the name until 2026-12-23
NAME_MAY_STAY = ("audits/", "evals/excel/", "evals/live/", "docs/CHANGELOG.md", "docs/NAMES.md",
                 "CHANGELOG.md")
HOLDER, HOLDER_MAIL = "ravibobby7143-RS", "276118698+ravibobby7143-RS@users.noreply.github.com"


def former_name(root: Path, files: list[str]) -> list[str]:
    """Where the former name is still written, apart from history, recorded evidence and the other project's name."""
    bad, database = [], "radar" + ".db"
    for f in files:
        if f.startswith(NAME_MAY_STAY):
            continue
        t = f + "\n" + (root / f).read_bytes().decode("utf-8", "ignore").lower()
        if f == "README.md":
            t = t.replace(f"[{FORMER}](https://github.com/changchangidea-oss/{FORMER})", "")
        t = re.sub(r"\[([a-z])\1\]", r"\1", t.lower())  # also spelled [Aa][Bb], as in a pattern (S12-1)
        if FORMER in t or database in t:
            bad.append(f)
    return bad


def mit_everywhere() -> list[str]:
    lic, py, readme = ((ROOT / f).read_text(encoding="utf-8") for f in ("LICENSE", "pyproject.toml", "README.md"))
    head = f"MIT License\n\nCopyright (c) 2026 {HOLDER}\n\nPermission is hereby granted, free of charge,"
    terms = ("The above copyright notice and this permission notice shall be included",
             'PROVIDED "AS IS", WITHOUT WARRANTY')
    bad = [] if lic.startswith(head) and all(x in lic for x in terms) else ["LICENSE"]
    only = f'authors = [{{ name = "{HOLDER}", email = "{HOLDER_MAIL}" }}]'
    bad += [] if 'license = "MIT"' in py and only in py else ["pyproject.toml"]
    return bad + ([] if "license-MIT-" in readme and "[MIT](LICENSE)" in readme else ["README.md"])


def phase12() -> list[Check]:
    prior = [Check(f"p11 {c.id}", c.ok, c.detail) for c in PHASES[11]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]
    left = former_name(ROOT, _run(["git", "ls-files"])[1].splitlines())
    demo = (ROOT / "evals" / "demo" / "demo-output.txt").read_text(encoding="utf-8")
    install = f"uv tool install git+https://github.com/{HOLDER}/skillmatchup"
    d = _read_json(LIVE11 / "readme.json")
    ran = isinstance(d, dict) and any(r["cmd"] == install and r["ran"] and r["exit"] == 0 for r in d["commands"])
    return [
        Check("P12.1 renamed everywhere", not left, f"the former name is left in {left[:5]}" if left else "ok"),
        Check("P12.2 MIT, with the owner's GitHub name only", not mit_everywhere(),
              ", ".join(mit_everywhere()) or "ok"),
        nodes_passed("P12.1/P12.2 tests", ["tests/test_phase12.py::" + n for n in (
            "test_the_former_name_is_found_where_it_may_not_be", "test_the_license_names_the_owner_on_github",
            "test_only_the_public_author_is_no_private_identifier", "test_a_secret_in_the_recorded_runs_is_found")]),
        Check("P12.3 the public install command ran, in the demo and in the README check",
              ran and f"$ {install}" in demo, install),
        live_login(), readme_run(), export_run(),
        Check("P12.5 phase 1-11 machine checks still pass (G0.8 superseded by phase 12)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]


def live_skill() -> Check:
    """The installer put the skill of HEAD in place, and a real agent used it without changing anything unasked."""
    name = "P13.6 live: installed in one step, used by an agent (evals/live/phase13/skill.json)"
    d = _read_json(ROOT / "evals" / "live" / "phase13" / "skill.json")
    try:
        assert isinstance(d, dict)
        now = _run(["git", "rev-parse", "HEAD:skills/skillmatchup/SKILL.md", "HEAD:src"])[1].split()
        bad = [] if [d["skill"], d["src"]] == now else ["recorded for another SKILL.md or other code: run "
                                                        "scripts/prove_skill.py again"]
        ok = d["passed"] is True and d["installer"]["same_file"] is True and d["installer"][
            "without_node_same_file"] is True
        bad += [] if ok else ["the run itself did not pass"]
        bad += [f"{r['ask']}: {', '.join(r['wrong'])}" for r in d["agent"] if r["wrong"]]
        bad += [] if len(d["agent"]) >= 4 else ["fewer than four questions"]
    except (AssertionError, KeyError, TypeError):
        return Check(name, False, "missing or not readable: NOT PROVEN")
    return Check(name, not bad, "; ".join(bad) or f"{len(d['agent'])} questions")


def phase13() -> list[Check]:
    prior = [Check(f"p12 {c.id}", c.ok, c.detail) for c in PHASES[12]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]
    P = "tests/test_phase13.py::"
    return [
        nodes_passed("P13.1 topics with evidence, from a fixed list", [P + n for n in (
            "test_topics_come_from_installed_skills_with_evidence", "test_everyday_words_and_denials_are_no_topics",
            "test_a_word_inside_another_word_is_no_topic",
            "test_every_topic_is_from_the_fixed_list_and_can_be_watched", "test_a_crafted_skill_name_draws_nothing")]),
        nodes_passed("P13.2 no look at projects without the option; no name leaves", [P + n for n in (
            "test_no_project_is_looked_at_without_the_option",
            "test_without_the_option_no_file_of_a_project_is_opened",
            "test_projects_give_topics_and_counts_but_no_name", "test_nothing_about_projects_is_stored",
            "test_a_home_folder_or_a_disk_is_not_a_project_folder", "test_links_out_of_the_folder_are_not_followed",
            "test_broken_manifests_and_overlapping_folders", "test_a_huge_folder_is_cut_off_and_said",
            "test_an_error_names_no_folder", "test_a_folder_that_turns_into_a_link_is_not_followed",
            "test_many_folders_are_cut_off_too", "test_a_shut_folder_is_counted_not_named",
            "test_a_hostile_description_costs_no_time")]),
        nodes_passed("P13.3 nothing is added without a yes", [P + n for n in (
            "test_without_a_terminal_it_only_proposes", "test_the_user_picks_edits_and_confirms",
            "test_add_is_all_or_nothing", "test_what_is_watched_is_not_proposed_again",
            "test_it_asks_only_at_a_real_terminal", "test_a_yes_to_one_service_is_no_yes_to_both",
            "test_the_words_are_told_without_adding_or_sending", "test_a_watch_add_says_what_else_is_searched")]),
        nodes_passed("P13.4 only approved words are searched", [P + n for n in (
            "test_only_approved_words_are_searched", "test_damaged_settings_never_widen_the_search",
            "test_the_network_yes_is_about_everything_that_is_sent",
            "test_one_allowed_service_gets_no_declined_word",
            "test_a_later_yes_to_something_else_sends_no_declined_word",
            "test_a_muted_topic_stays_muted_without_a_network_yes", "test_a_snoozed_topic_is_named_before_the_yes",
            "test_an_approved_topic_is_active_again", "test_an_empty_watchlist_is_the_reason_given",
            "test_a_plain_watch_add_keeps_the_topics_of_your_skills")]),
        nodes_passed("P13.5 peek", [P + "test_peek_shows_and_nothing_counts_as_told", P + "test_peek_stands_alone",
                                       P + "test_peek_says_when_nothing_is_looked_for"]),
        nodes_passed("P13.6 the agent skill (tests)", [P + n for n in (
            "test_the_agent_skill_is_well_formed_and_clean", "test_every_command_of_the_agent_skill_is_a_real_one",
            "test_the_agent_skill_looks_first_and_changes_last", "test_looking_changes_no_skill_and_no_setting",
            "test_the_change_steps_of_the_agent_skill_work")]),
        live_skill(),
        nodes_passed("P13.7 the README starts with the skill", [P + "test_the_readme_starts_with_the_skill"]),
        readme_run(), export_run(),
        Check("P13.8 phase 1-12 machine checks still pass (G0.8 superseded by phase 13)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]


def phase14() -> list[Check]:
    prior = [Check(f"p13 {c.id}", c.ok, c.detail) for c in PHASES[13]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]

    def nodes(title: str, *names: str) -> Check:
        return nodes_passed(title, ["tests/test_phase14.py::" + n for n in names])
    return [
        nodes("P14.1 what is in .trash is not installed",
              "test_what_lies_in_the_trash_is_not_installed", "test_the_update_itself_is_no_news"),
        nodes("P14.2 names count in their context, word by word",
              "test_a_name_counts_in_its_context", "test_a_search_hit_without_a_description_is_read_first",
              "test_split_names_give_technologies_too"),
        nodes("P14.3 copies and fakes, with the real listing",
              "test_the_signs_of_the_real_listing", "test_a_vanished_publisher_is_told_once_with_its_facts",
              "test_a_suspicious_publisher_is_looked_up_once", "test_no_publisher_is_looked_up_without_a_yes",
              "test_no_connection_is_no_vanished_publisher", "test_a_publisher_that_is_back_is_no_longer_named",
              "test_only_topics_you_watch_give_warnings",
              "test_a_skill_you_have_from_a_vanished_publisher_is_named_first",
              "test_the_warnings_are_few_per_digest_and_none_is_lost",
              "test_the_real_adapted_skill_is_not_called_a_fake", "test_a_copy_that_hides_its_origin_is_warned_about",
              "test_a_claim_counts_only_if_it_names_the_original",
              "test_a_name_that_is_not_far_more_installed_is_no_sign", "test_a_damaged_memory_stops_nothing",
              "test_the_author_is_not_taken_for_the_copy", "test_a_copy_that_says_so_is_only_a_note",
              "test_a_new_copy_is_told_as_a_warning", "test_a_clean_one_is_told_after_one_with_a_warning",
              "test_a_first_one_with_a_warning_sets_no_bar", "test_topics_of_your_own_skills_get_the_warnings_too",
              "test_a_copy_read_before_its_original", "test_a_late_copy_is_named_wherever_it_was_told",
              "test_a_copy_that_names_the_original_as_its_source", "test_late_copies_come_a_few_at_a_time",
              "test_a_late_original_with_the_very_same_text", "test_an_original_you_have_is_no_copy",
              "test_one_told_with_its_warning_is_not_warned_about_again",
              "test_discover_marks_the_best_when_every_one_is_doubtful", "test_a_muted_topic_gets_no_late_message",
              "test_check_asks_once_per_candidate", "test_a_tool_named_like_an_owner_is_no_origin",
              "test_discover_shows_the_signs", "test_a_digest_looks_up_the_suspects_itself_and_peek_warns",
              "test_the_limit_for_the_same_text", "test_the_limits_for_names_and_counts",
              "test_a_deleted_hobby_repository_is_no_fake", "test_the_notification_names_no_empty_topic",
              "test_every_answer_counts_as_asked", "test_the_last_requests_of_the_hour_are_kept",
              "test_a_private_repository_is_not_called_vanished", "test_odd_names_are_not_listed_and_never_asked_for",
              "test_a_failed_search_keeps_the_last_listing"),
        nodes("P14.4 installs from elsewhere are blocked",
              "test_installing_from_elsewhere_is_blocked", "test_a_long_address_cannot_hide_its_host",
              "test_a_continued_command_is_one", "test_installing_from_github_or_a_registry_is_not",
              "test_the_install_rule_takes_no_time", "test_a_blocked_skill_is_named_once_with_the_place",
              "test_a_blocked_skill_of_a_topic_you_do_not_watch_is_not_told",
              "test_another_block_is_not_called_an_install"),
        nodes("P14.5 every finding says where it comes from",
              "test_every_finding_says_where_it_comes_from",
              "test_an_archived_source_and_an_eval_winner_say_where_they_come_from",
              "test_unknown_facts_are_called_unknown"),
        nodes("P14.6 a better one among the older hits is told once",
              "test_each_better_one_is_told_once_and_lower_ones_never",
              "test_a_better_one_that_waits_is_told_when_it_is_read",
              "test_a_better_one_is_notified_and_peek_counts_nothing",
              "test_after_the_update_a_better_one_that_was_kept_quiet_is_told",
              "test_more_stars_alone_make_nothing_better", "test_only_the_rank_decides_what_is_better",
              "test_a_newly_told_one_raises_the_bar", "test_a_best_that_disappears_makes_no_lower_one_news",
              "test_the_rows_of_an_older_version_are_read"),
        nodes("P14.7 facts, not texts, of the real digest",
              "test_the_fixtures_hold_facts_and_no_text_of_others", "test_check_and_digest_agree_about_sox"),
        Check("P14.8 phase 1-13 machine checks still pass (G0.8 superseded by phase 14)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]



def phase15() -> list[Check]:
    prior = [Check(f"p14 {c.id}", c.ok, c.detail) for c in PHASES[14]()]
    bad = [f"{c.id}: {_deepest(c.detail)}" for c in prior if c.ok is not True]

    def nodes(title: str, *names: str) -> Check:
        return nodes_passed(title, ["tests/test_phase15.py::" + n for n in names])
    return [
        nodes("P15.1 a goal, and only words you saw are sent",
              "test_nothing_is_sent_without_a_yes", "test_the_yes_is_for_this_search_only",
              "test_the_yes_ends_with_the_search_and_covers_two_services", "test_json_and_a_pipe_never_ask",
              "test_the_words_shown_are_the_words_sent", "test_private_things_are_left_out",
              "test_a_goal_without_a_word_is_refused", "test_odd_options_are_refused",
              "test_offline_uses_what_was_read_and_sends_nothing", "test_blanks_and_bare_hosts_do_not_leak",
              "test_nothing_around_it_hides_a_private_part", "test_words_that_only_look_private_stay",
              "test_too_many_words_are_named"),
        nodes("P15.2 the order comes from goal and rubric, not from stars",
              "test_stars_and_installs_do_not_win", "test_the_score_decides_among_equals",
              "test_one_that_misses_a_part_comes_after_one_that_covers_all",
              "test_the_order_of_the_index_is_not_the_order_of_reading", "test_a_warned_one_comes_last_and_is_no_best",
              "test_only_warned_ones_are_not_called_the_best", "test_a_blocked_one_is_named_and_never_offered",
              "test_the_same_text_twice_in_a_repository_is_shown_once"),
        nodes("P15.3 every result can be judged",
              "test_a_result_says_everything", "test_unknown_facts_are_called_unknown",
              "test_the_real_fake_publisher_is_a_warning_and_never_offered",
              "test_a_vanished_publisher_is_named_when_its_hits_were_not_read", "test_what_is_missing_is_a_con",
              "test_the_real_adapted_skill_is_a_note_and_no_fake", "test_no_name_can_draw_a_line_of_its_own",
              "test_an_incomplete_search_says_so", "test_a_source_or_hit_that_failed_is_named",
              "test_a_search_that_finds_nothing"),
        nodes("P15.4 the overlap with what you have",
              "test_the_overlap_names_the_closest_of_yours", "test_the_overlap_can_be_all_or_nothing",
              "test_one_you_have_is_named_as_yours", "test_a_word_counts_in_its_forms_and_as_a_whole",
              "test_words_that_only_begin_alike_do_not_win", "test_a_topic_of_yours_counts_singular_and_plural_only",
              "test_to_do_is_not_to_do", "test_what_only_asks_is_no_part_of_the_goal",
              "test_every_goal_ends_in_a_result", "test_every_way_of_asking_is_the_same_goal",
              "test_asking_for_a_skill_finds_the_same", "test_it_support_says_what_it_does_not_search",
              "test_the_topic_is_what_the_goal_is_about", "test_the_readme_sentence_finds_the_same",
              "test_one_result_does_not_contradict_itself"),
        nodes("P15.5 you pick; every step has its own yes",
              "test_a_version_that_was_not_judged_is_refused", "test_the_number_is_the_one_on_the_screen",
              "test_a_name_cannot_add_an_entry", "test_a_name_cannot_pose_as_a_score",
              "test_without_a_terminal_the_steps_are_only_printed", "test_the_printed_steps_run_as_they_are",
              "test_at_a_terminal_every_step_has_its_own_yes", "test_a_skill_of_that_name_is_never_replaced",
              "test_a_pick_that_is_blocked_since_is_refused", "test_the_pick_repeats_warnings_and_scan",
              "test_an_incomplete_copy_is_not_installed"),
        nodes("P15.6 a topic is added only after a yes",
              "test_only_a_yes_adds_the_topic", "test_a_search_is_no_topic", "test_a_watched_topic_keeps_its_score",
              "test_a_skill_of_two_topics_keeps_its_score"),
        nodes("P15.7 tested, INCONCLUSIVE or untested",
              "test_an_eval_of_this_version_is_named", "test_without_an_eval_it_is_untested",
              "test_no_text_calls_it_better_and_no_eval_starts"),
        nodes("P15.8 the agent skill finds by goal",
              "test_the_agent_skill_finds_by_goal"),
        nodes("P15.9 the README starts with find",
              "test_the_readme_starts_with_find"),
        nodes("P15.10 no network in the tests",
              "test_a_whole_search_opens_no_connection"),
        Check("P15.11 phase 1-14 machine checks still pass (G0.8 superseded by phase 15)", not bad,
              f"{len(prior) - len(bad)}/{len(prior)} pass" + (f"; failing: {' | '.join(bad)}" if bad else "")),
    ]


PHASES = {1: phase1, 2: phase2, 3: phase3, 4: phase4, 5: phase5, 6: phase6, 7: phase7, 8: phase8, 9: phase9,
          10: phase10, 11: phase11, 12: phase12, 13: phase13, 14: phase14, 15: phase15}


def run(phase: str, online: bool = False) -> dict[str, Any]:
    global ONLINE
    ONLINE = online
    phases = [max(PHASES) if phase == "all" else int(phase)]  # each phase re-runs the ones before it
    checks: list[Check] = []
    for p in phases:
        checks += [Check(f"[p{p}] {c.id}", c.ok, c.detail) for c in PHASES[p]()]
    checks += [Check(f"[common] {c.id}", c.ok, c.detail) for c in common(phases[-1])]
    for p in phases:  # phase-6 auditors supersede the phase 1-5 verdicts (ACCEPTANCE phase 6)
        a = audits(p)
        checks.append(Check(f"[p{p}] {a.id}", a.ok, a.detail))
    release = phases[-1] >= 5  # ACCEPTANCE G0.5: SKIP != PASS for a release verdict
    verdict = "PASS" if all(c.ok is True or (c.ok is None and not release) for c in checks) else "FAIL"
    return {"phase": phase, "verdict": verdict, "checks": [c.__dict__ for c in checks]}


def human(result: dict[str, Any]) -> str:
    lines = [f"GATE phase {result['phase']}: {result['verdict']}"]
    for c in result["checks"]:
        mark = "PASS" if c["ok"] else ("SKIP" if c["ok"] is None else "FAIL")
        lines.append(f"  [{mark}] {c['id']}  {c['detail']}")
    return "\n".join(lines)
