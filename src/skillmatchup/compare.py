"""How stored candidates compare with the skills you have: one static, like-for-like rule shared by `discover`, `check`
and the digest. A higher static score is never called better: only an eval can show that."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from typing import Any

from . import db, digest, discovery, frontmatter, gap, inventory, provenance, report, rubric, security
from .invoke import prog as _P

UPSTREAM_COMPONENTS = ("maintenance", "popularity", "license")


def _upstream_facts(conn: Any, s: inventory.Installed, d: dict[str, Any]) -> None:
    """The installed copy has no repo facts of its own. Take them from its confirmed upstream when that upstream
    was scored as a candidate; otherwise mark them n/a (unknown is NOT scored as 0) and total only known parts."""
    up_url = digest.installed_source(conn, s)  # the one source rule (audit A8-C-4)
    row = None
    for rj, url, nh in conn.execute("SELECT rubric_json, source_url, norm_hash FROM candidates "
                                    "ORDER BY source_url").fetchall():
        if (up_url and provenance.canonical(url) == provenance.canonical(up_url)) or nh == s.norm_hash:
            row = (rj, url)
            break
    comps = d["components"]
    if row:
        up = json.loads(row[0])["components"]
        for k in UPSTREAM_COMPONENTS:
            comps[k] = {**up[k], "note": f"from upstream {row[1]}: {up[k].get('note') or ''}"}
    else:
        for k in UPSTREAM_COMPONENTS:
            comps[k] = {"points": "n/a", "max": comps[k]["max"], "evidence": "",
                        "note": f"unknown (no confirmed upstream; run `{_P()} provenance`) - excluded"}
    known = [c for c in comps.values() if c["points"] != "n/a"]
    d["static_total"] = round(sum(float(c["points"]) for c in known), 2)
    if len(known) < len(comps):
        d["static_note"] = f"of {sum(int(c['max']) for c in known)} known points"


def same_job(cid: str, cat: gap.Category, s: inventory.Installed) -> bool:
    """Is this installed skill about the topic? By name; for your own words also when its text covers all of them."""
    return discovery.relevant(cat, s.name, about=s.doc.description or "") or (
        cid.startswith(gap.CUSTOM) and not gap.loses(gap.check(cid, f"{s.doc.description}\n{s.doc.body}")))


def unmatched(cid: str) -> str:
    """What "nothing installed for this topic" really means (audit P9-C-3): built-in topics are matched by name."""
    return ("no skill of yours names it or covers its words" if cid.startswith(gap.CUSTOM) else
            "no skill of yours has it in its name (one that does this job under another name is not detected: "
            "make sure you do not have one already)")


def against(cid: str, items: list[inventory.Installed]) -> str:
    """Which installed versions a comparison for this topic is about."""
    cat = gap.category(cid)
    return ",".join(sorted({s.tree_hash[:16] for s in items if same_job(cid, cat, s)}))


def refresh(conn: sqlite3.Connection, cid: str, items: list[inventory.Installed], force: bool = False) -> None:
    """Compare the stored candidates again when what you have for the topic changed since (after an install or a
    replacement; audit P9-C-4). Uses stored scores only, never the network."""
    now, pool = against(cid, items), discovery.usable(conn, cid)
    if not force and all(c.against == now for c in pool):
        return
    rows = []
    for c in pool:
        r = conn.execute("SELECT rubric_json FROM candidates WHERE source_url=?", (c.url,)).fetchone()
        d = json.loads(r[0] or "{}")
        if d.get("components"):
            rows.append({"url": c.url, "score": d})
    if rows:
        base = baseline(conn, cid, items, bool(rows))
        like_for_like(base, rows)
        discovery.set_higher(conn, cid, {str(r["url"]): bool(r["higher_than_installed"]) if base else None
                                         for r in rows}, now)


def _measured(s: inventory.Installed) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Facts and findings of an installed skill; as last measured if its files may not be read now (audit Q9-Y-1)."""
    f = db.home() / "baseline" / f"{s.tree_hash[:16]}.facts.json"
    try:
        if frontmatter.tree_hash(s.path) == s.tree_hash:
            facts, found = report._measure(s.path)
            db.write_atomic(f, json.dumps([facts, found]))
            return facts, found
    except OSError:
        pass
    try:
        facts, found = json.loads(f.read_text(encoding="utf-8"))
        return dict(facts), list(found)
    except (OSError, ValueError, TypeError):
        text = f"---\nname: {s.doc.name}\ndescription: {s.doc.description}\n---\n{s.doc.body}"
        return {"name": s.doc.name, "description": s.doc.description, "body": s.doc.body, "tokens": s.doc.tokens_est,
                "has_scripts": False, "scripts_tested": False, "findings_summary": security.summary([]),
                "text": text}, []


def baseline(conn: sqlite3.Connection, cid: str, items: list[inventory.Installed],
             cands: list[discovery.Candidate] | bool) -> list[dict[str, Any]]:
    """The installed skills for this topic, scored with the same rubric."""
    cat = gap.category(cid)
    base: dict[str, inventory.Installed] = {}
    for s in items:  # identical copies (same tree hash) are one baseline row
        if same_job(cid, cat, s):
            base.setdefault(s.tree_hash, s)
    out: list[dict[str, Any]] = []
    med = int(discovery.topics().get(cid, {}).get("median") or 0) if cands else 0  # as the candidates were scored
    for s in base.values():
        scan_file = db.home() / "baseline" / f"{s.tree_hash[:16]}.scan.json"  # evidence for the security score
        f = report._facts(s.path, {"urls": {"raw": str(s.path / "SKILL.md")}}, scan_file, _measured(s))
        d = rubric.static_score(f, dt.date.today(), med or int(f["tokens"])).as_dict()
        if not med:  # no candidates to compare against: token efficiency has no reference
            d["components"]["token_efficiency"] = {"points": "n/a", "max": 10, "evidence": "",
                                                   "note": "unknown (no candidates to compare with) - excluded"}
        _upstream_facts(conn, s, d)
        gr = gap.check(cid, f["text"])
        out.append({"id": f"INSTALLED {s.name}", "url": str(s.path), "score": d, "loses_required": gap.loses(gr),
                    "gap": {r.capability: r.status for r in gr}, "required": [r.capability for r in gr if r.required]})
    return out


def like_for_like(baseline: list[dict[str, Any]], rows: list[dict[str, Any]]) -> None:
    """Compare on the components known for EVERY row (an unknown fact is excluded for all, never scored as 0)."""
    na = {k for b in baseline for k, c in b["score"]["components"].items() if c["points"] == "n/a"}
    for r in [*baseline, *rows]:
        r["score"]["like_for_like"] = round(sum(float(c["points"]) for k, c in r["score"]["components"].items()
                                                if k not in na and c["points"] != "n/a"), 2)
    best = max(baseline, key=lambda b: float(b["score"]["like_for_like"]), default=None)
    for r in rows:
        r["higher_than_installed"] = bool(best) and best is not None and \
            float(r["score"]["like_for_like"]) > float(best["score"]["like_for_like"])


def record(conn: sqlite3.Connection, cid: str, items: list[inventory.Installed],
           cands: list[discovery.Candidate]) -> None:
    """Store, for every candidate of this topic, whether it scores higher than what you have (used by the digest)."""
    base = baseline(conn, cid, items, cands)
    rows = [{"url": c.url, "score": c.score.as_dict()} for c in cands if c.score is not None]
    like_for_like(base, rows)
    discovery.set_higher(conn, cid, {str(r["url"]): bool(r["higher_than_installed"]) if base else None for r in rows},
                         against(cid, items))
