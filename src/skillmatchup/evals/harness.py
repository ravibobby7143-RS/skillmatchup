"""Head-to-head eval harness: same tasks, every skill, N trials, deterministic checks, variance."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import statistics
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import frontmatter, gap
from . import check_file
from .checks import GraderError, score
from .runners import ClaudeCliRunner, ReplayRunner, Runner, UnsafeSkill, check_skill_tree
from .tasks import OUT, TASKS, Task


@dataclass
class Contestant:
    label: str
    skill_dir: Path | None
    source_url: str


def _sha(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


MAX_OUT = 20_000_000
# statuses that are not a quality verdict: excluded from scores, and any of them forces INCONCLUSIVE
NO_ANSWER = ("service_error", "timeout", "grader_error")  # claude, the clock or the grader, not the skill (Q9-A-5)
NOT_SCORED = ("env_blocked", "unsafe_skill", "untrusted", *NO_ANSWER)
# every recorded output inflates to under 25 KB; the unsandboxed checkers use ~95 MB of memory per inflated MB, so
# 5 MB keeps a hostile workbook under ~0.5 GB (battery B3-5; was 200 MB = ~19 GB)
MAX_INFLATED = 5_000_000


def safe_output(out: Path, into: Path) -> tuple[Path | None, str]:
    """Snapshot the agent's output file (out.xlsx, out.py, ...) into `into` (a dir the agent never had access to)
    WITHOUT following links.

    The agent's work dir is attacker-controlled: a symlink (or hard link) named out.xlsx would make this
    unsandboxed harness read, hash and copy ANY file the user can read into the run dir (security loop-6 S2).
    Only a regular, single-link, size-bounded file is accepted; it is read once through an O_NOFOLLOW fd."""
    import os
    import stat
    try:
        if out.is_symlink():  # Windows has no O_NOFOLLOW
            return None, "unsafe_output:link"
        fd = os.open(out, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                     | getattr(os, "O_BINARY", 0))  # Windows: without it a workbook is cut at the first 0x1a
    except FileNotFoundError:
        return None, "missing"
    except OSError as e:  # ELOOP: out.xlsx is a symlink
        return None, f"unsafe_output:{type(e).__name__}"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > MAX_OUT:
            return None, "unsafe_output:not a regular single-link file within size limit"
        data = b""
        while len(data) <= MAX_OUT:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > MAX_OUT:
        return None, "unsafe_output:too large"
    snap = into / out.name
    snap.write_bytes(data)
    import zipfile
    try:  # decompression bomb: the checker (unsandboxed) would inflate it in memory (security loop-6 S2-4)
        with zipfile.ZipFile(snap) as z:
            sizes = [i.file_size for i in z.infolist()]
        if sum(sizes) > MAX_INFLATED or len(sizes) > 10_000:
            return None, "unsafe_output:decompressed size over limit"
    except Exception:  # noqa: BLE001,S110 - not a usable zip (bad CRC, "zip file version 16.2" NotImplementedError...):
        pass  # integrity() fails it as a normal (scored) failure; never aborts the whole matrix (battery B3-4)
    return snap, "ok"


def run_one(runner: Runner, c: Contestant, task: Task, trial: int, run_dir: Path) -> dict[str, Any]:
    dest = run_dir / c.label / task.id / f"t{trial}"
    dest.mkdir(parents=True, exist_ok=True)
    if not isinstance(runner, ReplayRunner):  # leftovers of an interrupted run (audit Q9-F-3)
        for name in (task.out, "agent.json", "run.json"):
            (dest / name).unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="skillmatchup-") as td, \
            tempfile.TemporaryDirectory(prefix="skillmatchup-snap-") as sd:
        work = Path(td)
        task.build(work)
        if isinstance(runner, ReplayRunner):
            outcome = runner.replay(runner.root / c.label / task.id / f"t{trial}", work, task.out)
        elif task.out == OUT:
            outcome = runner.run(task.prompt, c.skill_dir, work)
        else:
            outcome = runner.run(task.prompt, c.skill_dir, work, out=task.out)
        try:
            out, why = safe_output(work / task.out, Path(sd))
        except Exception as e:  # noqa: BLE001 - one bad output is one run's status, never a lost matrix (B3-4)
            out, why = None, f"unsafe_output:{type(e).__name__}"
        lost = outcome.status in NOT_SCORED  # nothing the output looks like can turn this run into a verdict (Q9-B-1)
        if why.startswith("unsafe_output") and not lost:
            outcome.status = why
        try:
            results = check_file.check(task, out) if out is not None else []
        except (OSError, GraderError):  # the grader could not do its work: not a verdict (audit Q9-D-1)
            results = []
            outcome.status = outcome.status if lost else "grader_error"
        except Exception as e:  # a checker crash on a malformed file is a failed run
            results = []
            outcome.status = outcome.status if lost else f"check_error:{type(e).__name__}"
        out_sha = _sha(out) if out is not None else None  # hash of the scored snapshot itself
        if out is not None and not isinstance(runner, ReplayRunner):
            shutil.copyfile(out, dest / task.out, follow_symlinks=False)
    passed, total, ratio = score(results) if results else (0, 1, 0.0)
    rec = {
        "skill": c.label, "task": task.id, "trial": trial, "status": outcome.status,
        "seconds": round(outcome.seconds, 2), "tokens": outcome.tokens, "cost_usd": outcome.cost_usd,
        "passed": passed, "total": total, "ratio": round(ratio, 4),
        "checks": [r.as_dict() for r in results], "output_sha256": out_sha,
    }
    denied = outcome.raw.get("permission_denials")
    if isinstance(denied, list) and denied:
        rec["denials"] = len(denied)
    if not isinstance(runner, ReplayRunner):
        (dest / "run.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
        (dest / "agent.json").write_text(json.dumps(outcome.raw, indent=1, default=str), encoding="utf-8")
    return rec


def _freeze(c: Contestant, into: Path) -> Contestant:
    """Every trial, the hash and the measured facts are about one copy: the folder may change while the run goes on,
    also by our own digest, which refreshes downloaded candidates (audits S9-V-1, P9-V-1)."""
    if c.skill_dir is None:
        return c
    try:
        check_skill_tree(c.skill_dir)
    except UnsafeSkill:
        return c  # refused in every trial, and a copy would hide the hard link that is the reason
    d = into / c.skill_dir.resolve().name
    shutil.copytree(c.skill_dir, d, symlinks=True)
    return Contestant(c.label, d, c.source_url)


def run_matrix(contestants: list[Contestant], runner: Runner, run_dir: Path, trials: int = 2,
               workers: int = 4, tasks: list[Task] | None = None) -> list[dict[str, Any]]:
    if isinstance(runner, ReplayRunner):
        return _run_matrix(contestants, contestants, runner, run_dir, trials, workers, tasks or TASKS)
    with tempfile.TemporaryDirectory(prefix="skillmatchup-skills-") as td:
        frozen = [_freeze(c, Path(td) / str(n)) for n, c in enumerate(contestants)]
        return _run_matrix(contestants, frozen, runner, run_dir, trials, workers, tasks or TASKS)


def _run_matrix(contestants: list[Contestant], frozen: list[Contestant], runner: Runner, run_dir: Path, trials: int,
                workers: int, tasks: list[Task]) -> list[dict[str, Any]]:
    jobs = [(c, t, k) for k in range(1, trials + 1) for t in tasks for c in frozen]
    hashes = {c.label: frontmatter.tree_hash(c.skill_dir) for c in frozen if c.skill_dir}
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = {"started": dt.datetime.now(dt.UTC).isoformat(), "runner": runner.name, "trials": trials,
            "contestants": [{"label": c.label, "source_url": c.source_url,
                             "skill_dir": str(c.skill_dir) if c.skill_dir else None,
                             "tree_hash": hashes.get(c.label)}
                            for c in contestants],
            "tasks": [t.id for t in tasks]}
    if isinstance(runner, ClaudeCliRunner):
        meta["model"] = runner.model
    if not isinstance(runner, ReplayRunner):
        (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        from ..report import keep_static
        keep_static(run_dir, {c.label: c.skill_dir for c in frozen if c.skill_dir}, hashes)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        recs = list(ex.map(lambda j: run_one(runner, j[0], j[1], j[2], run_dir), jobs))
    if not isinstance(runner, ReplayRunner):
        (run_dir / "results.json").write_text(json.dumps(recs, indent=1), encoding="utf-8")
    return recs


def _mean(xs: list[float]) -> float:
    return statistics.fmean(xs) if xs else 0.0


def _sd(xs: list[float]) -> float:
    return statistics.stdev(xs) if len(xs) > 1 else 0.0


def summarise(recs: list[dict[str, Any]], tasks: list[Task] | None = None) -> dict[str, Any]:
    from .suites import all_tasks
    tasks = tasks or all_tasks()
    cap_of = {t.id: t.capabilities for t in tasks}
    out: dict[str, Any] = {}
    for label in sorted({r["skill"] for r in recs}):
        allrecs = [r for r in recs if r["skill"] == label]
        # env_blocked = the sandbox refused a command the skill needed: NOT a quality verdict, so those runs are
        # excluded from correctness/reliability and reported separately (decide() then returns INCONCLUSIVE)
        mine = [r for r in allrecs if r["status"] not in NOT_SCORED] or allrecs[:0]
        trials = sorted({r["trial"] for r in mine})
        per_trial = [_mean([r["ratio"] for r in mine if r["trial"] == k]) for k in trials]
        per_task = {}
        for t in sorted({r["task"] for r in mine}):
            rs = [r["ratio"] for r in mine if r["task"] == t]
            tt = [r["tokens"] for r in mine if r["task"] == t and r["tokens"]]
            ts = [r["seconds"] for r in mine if r["task"] == t and r["status"] == "ok"]
            per_task[t] = {"mean": round(_mean(rs), 4), "sd": round(_sd(rs), 4),
                           "full_pass_rate": round(sum(1 for x in rs if x == 1.0) / len(rs), 4),
                           "tokens_mean": round(_mean(tt)) if tt else None, "tokens_sd": round(_sd(tt)) if tt else None,
                           "seconds_mean": round(_mean(ts), 1) if ts else None,
                           "seconds_sd": round(_sd(ts), 1) if ts else None}
        caps: dict[str, list[float]] = {}
        for r in mine:
            for cap in cap_of.get(r["task"], ()):
                caps.setdefault(cap, []).append(r["ratio"])
        toks = [r["tokens"] for r in mine if r["tokens"]]
        secs = [r["seconds"] for r in mine if r["status"] == "ok"]
        n = max(1, len(mine))
        out[label] = {
            "runs": len(allrecs),
            "scored_runs": len(mine),
            "correctness_mean": round(_mean([r["ratio"] for r in mine]), 4),
            "correctness_sd_across_trials": round(_sd(per_trial), 4),
            "correctness_sd_across_runs": round(_sd([r["ratio"] for r in mine]), 4),
            "full_pass_rate": round(sum(1 for r in mine if r["ratio"] == 1.0) / n, 4),
            "reliability": round(sum(1 for r in mine if r["status"] == "ok") / n, 4),
            "env_blocked": sum(1 for r in allrecs if r["status"] == "env_blocked"),
            "refused": sum(1 for r in allrecs if r["status"] in ("unsafe_skill", "untrusted")),
            "weak_after_denial": sum(1 for r in mine if r.get("denials") and r["ratio"] < 1.0),
            "no_answer": sum(1 for r in allrecs if r["status"] in NO_ANSWER),
            "tokens_mean": round(_mean(toks)) if toks else None,
            "tokens_sd": round(_sd(toks)) if toks else None,
            "seconds_mean": round(_mean(secs), 1) if secs else None,
            "seconds_sd": round(_sd(secs), 1) if secs else None,
            "cost_usd_total": round(sum(r["cost_usd"] or 0 for r in mine), 4),
            "per_task": per_task,
            "capability_pass": {k: round(_mean(v), 4) for k, v in caps.items()},
            "family_fail_counts": _family_fails(mine),
            "unsupported_checks": sum(1 for r in mine for ch in r["checks"] if ch.get("unsupported")),
            "unsupported_code": sum(1 for r in mine for ch in r["checks"]
                                    if ch.get("unsupported") and "sandbox" in str(ch.get("detail"))),
            "per_record": {f"{r['task']}#{r['trial']}": r["ratio"] for r in mine},
        }
    return out


def _family_fails(recs: list[dict[str, Any]]) -> dict[str, int]:
    c: dict[str, int] = {}
    for r in recs:
        for ch in r["checks"]:
            if not ch["ok"]:
                c[ch["family"]] = c.get(ch["family"], 0) + 1
    return c


MIN_SEP = 0.05  # smallest per-task mean difference reported as separation (discrimination())
K_SE = 2.0  # REPLACE needs the mean paired difference to exceed K_SE standard errors (RUBRIC.md)


def paired(current: dict[str, Any], cand: dict[str, Any]) -> tuple[float, float, int]:
    """Mean and standard error of per-(task, trial) correctness differences cand - current."""
    a, b = current.get("per_record") or {}, cand.get("per_record") or {}
    keys = sorted(set(a) & set(b))
    if not keys:
        return cand["correctness_mean"] - current["correctness_mean"], 0.0, 0
    d = [b[k] - a[k] for k in keys]
    return _mean(d), (_sd(d) / len(d) ** 0.5 if len(d) > 1 else 0.0), len(d)


def decide(current: dict[str, Any], cand: dict[str, Any], cand_total: float, cur_total: float,
           blocked: bool, gap_missing: list[str]) -> tuple[str, str]:
    """Decision rule from RUBRIC.md (paired differences; tie => INCONCLUSIVE, never REPLACE)."""
    if current.get("refused") or cand.get("refused"):
        return "INCONCLUSIVE", (f"{current.get('refused', 0)} current / {cand.get('refused', 0)} candidate runs were "
                                "refused before running (link/special file or untrusted) - not a "
                                "quality verdict; fix and re-run")
    if current.get("env_blocked") or cand.get("env_blocked"):
        return "INCONCLUSIVE", (f"sandbox refused commands in {current.get('env_blocked', 0)} current / "
                                f"{cand.get('env_blocked', 0)} candidate runs (not a quality verdict); re-run")
    if current.get("no_answer") or cand.get("no_answer"):
        return "INCONCLUSIVE", (f"claude or the grader failed or timed out in {current.get('no_answer', 0)} current / "
                                f"{cand.get('no_answer', 0)} candidate runs (login, usage limit, too slow...) - "
                                "not a quality verdict; re-run")
    if blocked:
        return "KEEP", "candidate blocked by security gate"
    if gap_missing and not (current.get("unsupported_code") or cand.get("unsupported_code")):  # audit Q9-I-5
        return "KEEP", f"candidate MISSING required capability: {', '.join(gap_missing)}"
    if current.get("unsupported_checks") or cand.get("unsupported_checks"):
        return "INCONCLUSIVE", ("some checks could not be evaluated (unsupported formula functions)"
                                if not current.get("unsupported_code") and not cand.get("unsupported_code") else
                                "some checks could not be evaluated (no OS sandbox to run the produced code in)")
    ka, kb = set(current.get("per_record") or {}), set(cand.get("per_record") or {})
    if ka != kb:
        return "INCONCLUSIVE", f"runs are not paired ({len(ka ^ kb)} unmatched task/trial records); re-run"
    diff, se, n = paired(current, cand)
    pooled = (current["correctness_sd_across_runs"] ** 2 + cand["correctness_sd_across_runs"] ** 2) ** 0.5 / 2 ** 0.5
    thr = max(K_SE * se, pooled)  # never looser than the original pooled-sd rule
    basis = f"threshold {thr:.3f} = max({K_SE:g}·SE, pooled sd), n={n}"
    a, b = current.get("per_record") or {}, cand.get("per_record") or {}
    identical = bool(n) and all(a[k] == b[k] for k in set(a) & set(b))
    if identical or (n == 0 and diff == 0):
        return "INCONCLUSIVE", (f"tie: identical correctness on all {n} paired runs - these tasks do not separate "
                                "the two skills, so there is no evidence either way; keep the installed skill and "
                                "add discriminating tasks before any replace (a tie never becomes REPLACE)")
    if ka and n < 3:  # too few paired runs for a variance estimate: never a REPLACE (QA loop-6 QA2-11/QA3-4)
        return "INCONCLUSIVE", f"only {n} paired run(s) (< 3): no usable variance estimate; run more trials"
    if diff > thr and cand_total > cur_total and current.get("weak_after_denial"):
        return "INCONCLUSIVE", (f"the sandbox refused commands in {current['weak_after_denial']} of the current "
                                "skill's weaker runs, so they may not show its quality (audit Q9-B-5); re-run")
    if diff > thr and cand_total > cur_total:
        return "REPLACE", (f"paired correctness diff {diff:+.3f} > {basis}; "
                           f"total {cand_total} > {cur_total}")
    if abs(diff) <= thr:
        return "INCONCLUSIVE", f"paired correctness diff {diff:+.3f} within {basis}"
    return "KEEP", (f"current better or candidate total not higher "
                    f"(diff {diff:+.3f}, totals {cur_total} vs {cand_total})")


def discrimination(recs: list[dict[str, Any]]) -> dict[str, Any]:
    """Proof of (non-)discrimination, per (task, trial): a task discriminates if at least two contestants that
    each have a SCORED (non-env_blocked) run in the same trial got different correctness. A contestant with no
    scored run on a task is not compared ("not measurable"), never counted as different."""
    scored = [r for r in recs if r["status"] not in NOT_SCORED]
    tasks = sorted({r["task"] for r in recs})
    per: dict[str, bool] = {}
    unmeasurable: list[str] = []
    for t in tasks:
        by_trial: dict[Any, dict[str, float]] = {}
        for r in scored:
            if r["task"] == t:
                by_trial.setdefault(r["trial"], {})[r["skill"]] = r["ratio"]
        comparable = [v for v in by_trial.values() if len(v) >= 2]
        if not comparable:
            unmeasurable.append(t)
        per[t] = any(len(set(v.values())) > 1 for v in comparable)
    n = sum(per.values())
    # stricter (phase 7): a task SEPARATES two skills only if, over >= 3 paired trials, the mean difference is
    # >= MIN_SEP and exceeds K_SE standard errors of the paired differences - one noisy trial is not separation
    means: dict[str, dict[str, float]] = {}
    sep: dict[str, list[str]] = {}
    for t in tasks:
        by_skill: dict[str, dict[Any, float]] = {}
        for r in scored:
            if r["task"] == t:
                by_skill.setdefault(r["skill"], {})[r["trial"]] = r["ratio"]
        means[t] = {k: round(_mean(list(v.values())), 4) for k, v in sorted(by_skill.items())}
        pairs = []
        names = sorted(by_skill)
        for i, x in enumerate(names):
            for y in names[i + 1:]:
                ks = sorted(set(by_skill[x]) & set(by_skill[y]))
                if len(ks) < 3:
                    continue
                d = [by_skill[y][k] - by_skill[x][k] for k in ks]
                m, se = _mean(d), _sd(d) / len(d) ** 0.5
                if abs(m) >= MIN_SEP and abs(m) > K_SE * se:
                    pairs.append(f"{y if m > 0 else x} > {x if m > 0 else y} ({abs(m):.2f})")
        sep[t] = pairs
    n_sep = sum(1 for v in sep.values() if v)
    verdict = ("tasks separate the skills" if n else
               "NO task separates any pair of skills: in every (task, trial) all scored contestants got identical "
               "correctness, so this suite cannot justify a REPLACE")
    if unmeasurable:
        verdict += f"; not measurable (no comparable scored runs - env_blocked or refused): {', '.join(unmeasurable)}"
    return {"discriminating_tasks": n, "tasks": len(tasks), "per_task": per, "not_measurable": unmeasurable,
            "verdict": verdict, "separating_tasks": n_sep, "separating": sep, "per_task_means": means,
            "separation_rule": f"over >= 3 paired trials: |mean diff| >= {MIN_SEP} and > {K_SE:g} x SE"}


def gap_from_eval(category: str, text: str, summary: dict[str, Any]) -> list[gap.GapRow]:
    """Categories measured with the same tasks (data and automation) require the same: which of them a run is filed
    under never changes the decision (audit Q9-H-1)."""
    from ..check import EVAL_SUITES
    ev = summary.get("capability_pass")
    rows = gap.check(category, text, ev)
    for other in (c for c, s in EVAL_SUITES.items() if c != category and s == EVAL_SUITES.get(category)):
        for r in (r for r in gap.check(other, text, ev) if r.required):
            if mine := next((x for x in rows if x.capability == r.capability), None):
                mine.required = True
            else:
                rows.append(r)
    return rows
