"""Duplicates, unused (> 90 days) and token-budget report. Lean always."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from .inventory import Installed
from .provenance import shingles

DUP_THRESHOLD = 0.85


@dataclass
class DupGroup:
    kind: str  # exact | fuzzy | same-name
    members: list[str]
    similarity: float


def duplicates(items: list[Installed]) -> list[DupGroup]:
    groups: list[DupGroup] = []
    by_hash: dict[str, list[Installed]] = {}
    for s in items:
        by_hash.setdefault(s.norm_hash, []).append(s)
    exact_pairs: set[frozenset[str]] = set()
    for g in by_hash.values():
        if len(g) > 1:
            groups.append(DupGroup("exact", [str(x.path) for x in g], 1.0))
            exact_pairs |= {frozenset((str(a.path), str(b.path))) for a in g for b in g if a is not b}
    by_name: dict[str, list[Installed]] = {}
    for s in items:
        by_name.setdefault(s.name.lower(), []).append(s)
    for g in by_name.values():
        paths = {str(x.path) for x in g}
        if len(g) > 1 and len({x.norm_hash for x in g}) > 1:
            groups.append(DupGroup("same-name", sorted(paths), 0.0))
    sh = {id(x): shingles(x.doc.raw) for x in items}
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            pair = frozenset((str(a.path), str(b.path)))
            if pair in exact_pairs or a.norm_hash == b.norm_hash:
                continue
            if abs(len(a.doc.raw) - len(b.doc.raw)) > 0.5 * max(len(a.doc.raw), len(b.doc.raw)):
                continue  # cheap prefilter
            sa, sb = sh[id(a)], sh[id(b)]
            sim = len(sa & sb) / len(sa | sb) if sa and sb else 0.0
            if sim >= DUP_THRESHOLD:
                groups.append(DupGroup("fuzzy", [str(a.path), str(b.path)], round(sim, 3)))
    return groups


MIN_CALLS_FOR_HIGH = 20


def window_covered(usage: dict[str, dict[str, Any]], today: dt.datetime, days: int = 90) -> bool:
    """True only if local transcripts reach back at least `days`; otherwise 'unused > N days' is undeterminable."""
    earliest = (usage.get("__coverage__") or {}).get("earliest")
    if not earliest:
        return False
    return dt.datetime.fromisoformat(str(earliest).replace("Z", "+00:00")) <= today - dt.timedelta(days=days)


def unused(items: list[Installed], usage: dict[str, dict[str, Any]], today: dt.datetime,
           days: int = 90) -> list[dict[str, Any]]:
    """Unused = no Skill invocation in local transcripts within `days`. Confidence is LOW when the
    transcripts don't span the window or contain no skill invocations at all (absence of evidence)."""
    out = []
    cutoff = today - dt.timedelta(days=days)
    cov = usage.get("__coverage__") or {}
    spans = window_covered(usage, today, days)
    # HIGH only when transcripts span the window AND enough invocations were observed to show that skill use is
    # actually being logged; otherwise "not seen" is absence of evidence (LOW).
    confidence = "high" if spans and cov.get("skill_calls", 0) >= MIN_CALLS_FOR_HIGH else "low"
    for s in items:
        u = usage.get(s.name) or usage.get(s.path.name)
        last = u.get("last_used") if u else None
        when = dt.datetime.fromisoformat(last.replace("Z", "+00:00")) if last else None
        if when is None or when < cutoff:
            out.append({"name": s.name, "path": str(s.path), "last_used": last, "confidence": confidence,
                        "evidence": "no Skill invocation in local Claude Code transcripts" if not last
                        else f"last Skill invocation {last}"})
    return out


def token_budget(items: list[Installed]) -> dict[str, Any]:
    """Descriptions are always in context; bodies load when the skill is used. Estimates (chars/4)."""
    rows: list[dict[str, Any]] = sorted(
        ({"name": s.name, "root": s.root, "desc_tokens_est": s.doc.desc_tokens_est,
          "body_tokens_est": s.doc.tokens_est} for s in items), key=lambda r: -int(r["desc_tokens_est"]))
    per_root: dict[str, int] = {}
    seen: dict[str, set[str]] = {}
    for s in items:  # an app loads each distinct description once: identical copies within a root count once
        if s.norm_hash not in seen.setdefault(s.root, set()):
            seen[s.root].add(s.norm_hash)
            per_root[s.root] = per_root.get(s.root, 0) + s.doc.desc_tokens_est
    uniq: dict[str, int] = {s.norm_hash: s.doc.desc_tokens_est for s in items}
    return {
        "skills": len(items),
        "unique_skills": len(uniq),
        "always_loaded_desc_tokens_by_root": per_root,
        "always_loaded_desc_tokens_unique_est": sum(uniq.values()),
        "always_loaded_desc_tokens_est": sum(r["desc_tokens_est"] for r in rows),
        "total_body_tokens_est": sum({s.norm_hash: s.doc.tokens_est for s in items}.values()),  # unique skills
        "top_description_cost": rows[:10],
        "note": "estimates: chars/4; descriptions are loaded every session, bodies on use",
    }
