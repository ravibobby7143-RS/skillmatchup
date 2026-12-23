"""Head-to-head report: rubric totals with evidence, variance, gap check, decision."""

from __future__ import annotations

import datetime as dt
import json
import os
import statistics
from pathlib import Path
from typing import Any

from . import db, frontmatter, gap, rubric, security
from .evals import harness

STATIC = "static.json"  # in the run folder: what is measured on the files of each evaluated skill


def _measure(skill_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    doc = frontmatter.parse(text)
    scripts = [p for p in skill_dir.rglob("*") if p.suffix in (".py", ".js", ".ts", ".sh", ".ps1")]
    findings = security.scan_dir(skill_dir)
    return {"name": doc.name, "description": doc.description, "body": doc.body, "tokens": doc.tokens_est,
            "has_scripts": bool(scripts), "scripts_tested": any("test" in p.name.lower() for p in scripts),
            "findings_summary": security.summary(findings), "text": text}, [f.as_dict() for f in findings]


def _facts(skill_dir: Path, meta: dict[str, Any], scan_out: Path | None = None,
           measured: tuple[dict[str, Any], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    facts, findings = measured or _measure(skill_dir)
    if not meta.get("urls", {}).get("raw"):  # static parts are measured on the local file: link it
        meta = {**meta, "urls": {**meta.get("urls", {}), "raw": (skill_dir / "SKILL.md").as_posix()}}
    if scan_out is not None:  # committed with the run, so the security claim links to a repo file
        scan_out.parent.mkdir(parents=True, exist_ok=True)
        db.write_atomic(scan_out, json.dumps(findings, indent=1))
        meta = {**meta, "urls": {**meta.get("urls", {}), "scan": scan_out.as_posix()}}
    return {**facts, **meta}


def static(run_dir: Path) -> dict[str, Any]:
    """What was measured on the versions that ran, by label; {} for a run of an earlier version."""
    try:
        d = json.loads((run_dir / STATIC).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def keep_static(run_dir: Path, dirs: dict[str, Path], hashes: dict[str, str]) -> dict[str, Any]:
    """Measure the evaluated versions while they are there: a report made later, after a skill was edited, updated or
    replaced, is still about them (audits Q9-T-1, Q9-U-1). Returns what is known."""
    have = static(run_dir)
    new = dict(have)
    for lbl, d in dirs.items():
        if hashes.get(lbl) and (have.get(lbl) or {}).get("tree_hash") != hashes[lbl] and (
                os.path.isfile(d / "SKILL.md") and frontmatter.tree_hash(d) == hashes[lbl]):
            facts, findings = _measure(d)
            raw = (d / "SKILL.md").read_bytes()
            new[lbl] = {"tree_hash": hashes[lbl], "facts": facts, "findings": findings,
                        "content": frontmatter.sha256_bytes(raw),
                        "content_lf": frontmatter.sha256_bytes(raw.replace(b"\r\n", b"\n"))}
    if new != have:
        db.write_atomic(run_dir / STATIC, json.dumps(new, indent=1))  # 0600: it holds the text (audit S9-V-2)
    return {lbl: x for lbl, x in new.items() if x.get("tree_hash") == hashes.get(lbl)}


def build(run_dir: Path, category: str, facts_meta: dict[str, dict[str, Any]], current_label: str,
          today: dt.date) -> dict[str, Any]:
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    recs = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    summ = harness.summarise(recs)
    # recorded paths may be redacted to `~` / `%USERPROFILE%` (ACCEPTANCE P7.7)
    dirs = {c["label"]: Path(os.path.expandvars(c["skill_dir"])).expanduser() for c in meta["contestants"]}
    hfile = run_dir / "skill_hashes.json"
    hashes = json.loads(hfile.read_text(encoding="utf-8")) if hfile.exists() else {}
    hashes.update({c["label"]: c["tree_hash"] for c in meta["contestants"] if c.get("tree_hash")})
    kept = keep_static(run_dir, dirs, hashes)
    facts = {lbl: _facts(d, facts_meta.get(lbl, {}), run_dir / "scans" / f"{lbl}.json" if (
                lbl in kept or not hashes.get(lbl)) else None,  # never the scan of another version
                         (kept[lbl]["facts"], kept[lbl]["findings"]) if lbl in kept else None)
             for lbl, d in dirs.items()}
    # without those (a run of an earlier version) the skills on disk must still be the versions that were evaluated
    moved = {lbl for lbl, d in dirs.items() if hashes.get(lbl) and frontmatter.tree_hash(d) != hashes[lbl]}
    changed = moved - set(kept)
    med = int(statistics.median(f["tokens"] for f in facts.values()))
    base = summ[current_label]
    out: dict[str, Any] = {"run_id": run_dir.name, "model": meta.get("model"), "trials": meta["trials"],
                           "tasks": meta["tasks"], "category": category, "contestants": {},
                           "changed_after_eval": sorted(moved - changed)}
    unknown: dict[str, list[str]] = {}
    for lbl, f in facts.items():
        s = rubric.static_score(f, today, med)
        unknown[lbl] = s.unknown(f)
        for k in unknown[lbl]:
            s.components[k].note = "n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded"
        sm = summ[lbl]
        rubric.add_eval(s, sm["correctness_mean"], sm["reliability"], sm["tokens_mean"], base["tokens_mean"],
                        sm["seconds_mean"], base["seconds_mean"], str(run_dir / "results.json"))
        rows = harness.gap_from_eval(category, f["text"], sm)
        out["contestants"][lbl] = {
            "source_url": next(c["source_url"] for c in meta["contestants"] if c["label"] == lbl),
            "score": s.as_dict(), "eval": {k: v for k, v in sm.items() if k != "per_record"},
            "tree_hash": hashes.get(lbl), "changed_since_eval": lbl in changed,
            "gap": [r.__dict__ for r in rows], "gap_missing_required": gap.loses(rows),
        }
    # like-for-like: a component unknown for ANY contestant is excluded from every contestant's comparable total
    excl = sorted({k for v in unknown.values() for k in v})
    for c in out["contestants"].values():
        comps = c["score"]["components"]
        c["score"]["comparable_total"] = round(c["score"]["total"] - sum(comps[k]["points"] for k in excl), 2)
        c["score"]["comparable_max"] = 100 - sum(int(comps[k]["max"]) for k in excl)
        c["score"]["comparable_static"] = round(c["score"]["static_total"] - sum(comps[k]["points"] for k in excl), 2)
        c["score"]["excluded_unknown"] = excl
    cur = out["contestants"][current_label]
    decisions = []
    for lbl, c in out["contestants"].items():
        if lbl == current_label:
            continue
        d, why = harness.decide(summ[current_label], summ[lbl], c["score"]["comparable_total"],
                                cur["score"]["comparable_total"],
                                c["score"]["blocked"], c["gap_missing_required"])
        if changed & {lbl, current_label}:
            d, why = "INCONCLUSIVE", (f"skill files changed since the eval ({', '.join(sorted(changed))}); "
                                      "the recorded results no longer describe them - re-run the eval")
        decisions.append({"category": category, "current": current_label, "candidate": lbl, "decision": d,
                          "reason": why, "url": c["source_url"]})
    out["discrimination"] = harness.discrimination(recs)
    note = run_dir / "RECORDING_NOTE.md"
    out["recording_note"] = note.read_text(encoding="utf-8") if note.exists() else ""
    out["decisions"] = decisions
    order = {"REPLACE": 0, "INCONCLUSIVE": 1, "KEEP": 2}
    best = sorted(decisions, key=lambda x: (order[x["decision"]],
                                            -out["contestants"][x["candidate"]]["score"]["comparable_total"]))
    out["recommendation"] = best[0] if best else None
    return out


def markdown(r: dict[str, Any], prog: str = "skillmatchup") -> str:
    """`prog`: the invocation used in the Next line (REPORT.md stays invocation-neutral; stdout uses prog())."""
    first: dict[str, Any] = next(iter(r["contestants"].values()), {"score": {}})["score"]
    cmax = first.get("comparable_max", 100)
    smax = 60 - (100 - cmax)
    L = [f"# {r['category'].capitalize()} head-to-head — run `{r['run_id']}`", "",
         f"Model `{r['model']}`, {r['trials']} trials × {len(r['tasks'])} tasks per skill. "
         "Deterministic checks only (no LLM grading). Recommendation is **dry-run**.", "",
         f"| Skill | Comparable total /{cmax} | Static (comparable) /{smax} | Correctness (mean ± sd) | "
         "Full-pass | Reliability | Env-blocked | Refused | "
         "Unsupported checks | Tokens incl. cache reads (mean ± sd) | Seconds (mean ± sd) | Blocked | "
         "Missing required |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for lbl, c in r["contestants"].items():
        e, s = c["eval"], c["score"]
        link = f"[{lbl}]({c['source_url']})" if c["source_url"].startswith("http") else f"{lbl} ({c['source_url']})"
        L.append(f"| {link} | {s.get('comparable_total', s['total'])} | "
                 f"{s.get('comparable_static', s['static_total'])} | "
                 f"{e['correctness_mean']:.3f} ± {e['correctness_sd_across_runs']:.3f} | "
                 f"{e['full_pass_rate']:.0%} | {e['reliability']:.0%} | {e.get('env_blocked', 0)} | "
                 f"{e.get('refused', 0)} | "
                 f"{e.get('unsupported_checks', 0)} | {e['tokens_mean']} ± {e.get('tokens_sd')} | "
                 f"{e['seconds_mean']} ± {e.get('seconds_sd')} | {s['blocked']} | "
                 f"{', '.join(c['gap_missing_required']) or '-'} |")
    L += ["", "## Per-task correctness (mean ± sd, full-pass rate)", "",
          "| Task | " + " | ".join(r["contestants"]) + " |", "|---|" + "---|" * len(r["contestants"])]
    for t in r["tasks"]:
        L.append(f"| {t} | " + " | ".join(
            f"{c['eval']['per_task'].get(t, {}).get('mean', 0):.2f} ± "
            f"{c['eval']['per_task'].get(t, {}).get('sd', 0):.2f} "
            f"({c['eval']['per_task'].get(t, {}).get('full_pass_rate', 0):.0%})"
            for c in r["contestants"].values()) + " |")
    L += ["", "## Rubric components (points / max, evidence)", ""]
    for lbl, c in r["contestants"].items():
        L.append(f"**{lbl}**")
        for k, comp in c["score"]["components"].items():
            pts = "n/a" if (comp["note"] or "").startswith("n/a") else comp["points"]
            L.append(f"- {k}: {pts}/{comp['max']} — {comp['note'] or ''} [{comp['evidence'] or 'n/a'}]")
        L.append("")
    L += ["## Gap check (eval evidence dominates text claims)", ""]
    for lbl, c in r["contestants"].items():
        L.append(f"- **{lbl}**: " + ", ".join(f"{g['capability']}={g['status']}{'*' if g['required'] else ''}"
                                             for g in c["gap"]) + "  (* = required)")
    L += ["", "## Decisions", ""]
    for d in r["decisions"]:
        L.append(f"- {d['candidate']} vs {d['current']}: **{d['decision']}** — {d['reason']}")
    means = [c["eval"]["correctness_mean"] for c in r["contestants"].values()]
    if means and min(means) == max(means):
        L += ["", f"> **Ceiling effect:** every skill scored {means[0]:.2f} on every task, so these tasks do not "
                  "discriminate on correctness for this model. Differences above are efficiency (tokens/time) and "
                  "static rubric only — not evidence that one skill produces better "
                  + ("spreadsheets." if r["category"] == "excel" else "results.")]
    disc = r.get("discrimination")
    if disc:
        L += ["", "## Can these tasks separate the skills?", "",
              f"Discriminating tasks: **{disc['discriminating_tasks']} / {disc['tasks']}** — {disc['verdict']}.", ""]
        if "separating_tasks" in disc:
            L += [f"Tasks that separate skills beyond trial noise: **{disc['separating_tasks']} / {disc['tasks']}** "
                  f"({disc['separation_rule']}).", "",
                  "| Task | Any difference in some trial? | Separates beyond noise? |", "|---|---|---|"]
            L += [f"| {t} | {'yes' if v else 'no'} | {'; '.join(disc['separating'].get(t) or []) or 'no'} |"
                  for t, v in disc["per_task"].items()]
        else:
            L += ["| Task | Any difference between contestants? |", "|---|---|"]
            L += [f"| {t} | {'yes' if v else 'no'} |" for t, v in disc["per_task"].items()]
    if r["contestants"] and next(iter(r["contestants"].values()))["score"].get("excluded_unknown"):
        L += ["", "Unknown facts (" + ", ".join(next(iter(r["contestants"].values()))["score"]["excluded_unknown"])
              + f") are shown as n/a and excluded from EVERY contestant's totals above (out of {cmax}, not 100), "
              "from the decisions and from the ranking - an unknown fact is never scored as 0."]
    if r.get("recording_note"):
        L += ["", "## Recording provenance", "", r["recording_note"].strip()]
    rec = r.get("recommendation")
    if rec:
        cur = rec["current"]
        if rec["decision"] == "REPLACE":
            L += ["", f"**Recommendation:** REPLACE {cur} with {rec['candidate']} — {rec['reason']}. Next: "
                      f"run `{prog} check` - it prints the exact commands: `{prog} trust add` (after you "
                      f"reviewed every file of {rec['candidate']}), `{prog} plan --report <this run>/report.json "
                      f"--candidate-label {rec['candidate']} ...` (dry-run), then `apply`; `rollback` undoes it."]
        else:
            L += ["", f"**Recommendation:** no change — keep {cur}; no candidate showed better correctness "
                      "with evidence "
                      f"(best case: {rec['decision']}, {rec['reason']}). Next: add tasks that discriminate between "
                      "these skills, or re-run with a weaker model; efficiency/static differences alone never "
                      "trigger a replace."]
    return "\n".join(L) + "\n"
