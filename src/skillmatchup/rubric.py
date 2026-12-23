"""The published 100-point rubric (docs/RUBRIC.md). Deterministic; every component has evidence."""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from typing import Any

STATIC_WEIGHTS = {"security": 15, "maintenance": 12, "token_efficiency": 10, "spec_quality": 10,
                  "popularity": 8, "license": 5}
EVAL_WEIGHTS = {"correctness": 25, "reliability": 5, "token_cost": 5, "time": 5}
assert sum(STATIC_WEIGHTS.values()) + sum(EVAL_WEIGHTS.values()) == 100

PERMISSIVE = {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "0bsd", "unlicense", "mpl-2.0"}
OSI_OTHER = {"gpl-2.0", "gpl-3.0", "lgpl-2.1", "lgpl-3.0", "agpl-3.0", "epl-2.0"}


@dataclass
class Component:
    points: float
    max: int
    evidence: str
    note: str = ""


@dataclass
class Score:
    components: dict[str, Component] = field(default_factory=dict)
    blocked: bool = False
    block_reasons: list[str] = field(default_factory=list)

    def unknown(self, f: dict[str, Any]) -> list[str]:
        """Components whose facts were never obtained (unknown is not the same as bad)."""
        out = []
        if not f.get("last_commit"):
            out.append("maintenance")
        if f.get("stars") is None and f.get("installs") is None:
            out.append("popularity")
        if "license" not in f:
            out.append("license")
        return [k for k in out if k in self.components]

    @property
    def static_total(self) -> float:
        return round(sum(c.points for k, c in self.components.items() if k in STATIC_WEIGHTS), 2)

    @property
    def total(self) -> float:
        return round(sum(c.points for c in self.components.values()), 2)

    def as_dict(self) -> dict[str, Any]:
        return {
            "total": self.total, "static_total": self.static_total, "blocked": self.blocked,
            "block_reasons": self.block_reasons,
            "components": {k: c.__dict__ for k, c in self.components.items()},
        }


def maintenance_points(last_commit: str | None, today: dt.date) -> float:
    if not last_commit:
        return 0.0
    d = dt.date.fromisoformat(last_commit[:10])
    age = (today - d).days
    for limit, pts in ((30, 12), (90, 9), (180, 6), (365, 3)):
        if age <= limit:
            return float(pts)
    return 0.0


def popularity_points(stars: int | None, installs: int | None) -> float:
    p = 2 * math.log10(1 + max(0, stars or 0)) + math.log10(1 + max(0, installs or 0))
    return round(min(8.0, p), 2)


def license_points(spdx: str | None) -> float:
    if not spdx:
        return 0.0
    s = spdx.lower()
    return 5.0 if s in PERMISSIVE else 3.0 if s in OSI_OTHER else 0.0


def spec_points(name: str, description: str, body: str, has_scripts: bool, scripts_tested: bool) -> float:
    pts = 2.0 if name and name.replace("-", "").isalnum() and name == name.lower() else 0.0
    if description:
        pts += 3.0 if 40 <= len(description) <= 1024 else 1.5
    if body.count("\n#") >= 2 or "example" in body.lower():
        pts += 2.0
    pts += 3.0 if (not has_scripts or scripts_tested) else 1.0
    return pts


def static_score(f: dict[str, Any], today: dt.date, category_median_tokens: int) -> Score:
    """f: facts dict with keys name, description, body, tokens, stars, installs, last_commit, license,
    has_scripts, scripts_tested, findings_summary, urls{repo, raw, license, commits, scan}."""
    urls: dict[str, str] = f.get("urls", {})
    s = Score()
    fs: dict[str, int] = f.get("findings_summary", {})
    if fs.get("critical", 0) or fs.get("high", 0):
        s.blocked = True
        s.block_reasons.append(f"security: {fs.get('critical', 0)} critical, {fs.get('high', 0)} high")
    sec = max(0.0, 15 - 5 * fs.get("medium", 0) - 1 * fs.get("low", 0)) if not s.blocked else 0.0
    read, total = int(f.get("files_read") or 0), int(f.get("files_total") or 0)
    part = ""
    if total > read:  # files that were not read cannot earn hygiene points
        sec = round(sec * read / total, 2)
        part = f"PARTIAL: only {read} of {total} files read; "
    s.components["security"] = Component(sec, 15, urls.get("scan", ""),
                                         f"{part}ADVISORY heuristic scan {fs} - 0 findings does NOT mean safe; "
                                         "untrusted code is denied/sandboxed regardless")
    s.components["maintenance"] = Component(maintenance_points(f.get("last_commit"), today), 12,
                                            urls.get("commits", ""), f"last commit {f.get('last_commit')}")
    toks = max(1, int(f.get("tokens") or 1))
    te = 10 * min(1.0, category_median_tokens / toks)
    if len(f.get("description", "")) > 1024:
        te -= 3
    s.components["token_efficiency"] = Component(round(max(0.0, te), 2), 10, urls.get("raw", ""),
                                                 f"~{toks} tokens vs median {category_median_tokens}")
    s.components["spec_quality"] = Component(
        spec_points(f.get("name", ""), f.get("description", ""), f.get("body", ""),
                    bool(f.get("has_scripts")), bool(f.get("scripts_tested"))), 10, urls.get("raw", ""))
    s.components["popularity"] = Component(popularity_points(f.get("stars"), f.get("installs")), 8,
                                           urls.get("repo", ""), f"stars={f.get('stars')} installs={f.get('installs')}")
    s.components["license"] = Component(license_points(f.get("license")), 5, urls.get("license", ""),
                                        str(f.get("license")))
    return s


def add_eval(s: Score, correctness: float, reliability: float, tokens: float | None, base_tokens: float | None,
             seconds: float | None, base_seconds: float | None, evidence: str) -> Score:
    def ratio(base: float | None, mine: float | None) -> float:
        if not base or not mine:
            return 0.0
        return min(1.0, base / mine)

    s.components["correctness"] = Component(round(25 * correctness, 2), 25, evidence)
    s.components["reliability"] = Component(round(5 * reliability, 2), 5, evidence)
    s.components["token_cost"] = Component(round(5 * ratio(base_tokens, tokens), 2), 5, evidence)
    s.components["time"] = Component(round(5 * ratio(base_seconds, seconds), 2), 5, evidence)
    return s


def rank(scores: list[tuple[str, Score]]) -> list[tuple[str, Score]]:
    """Blocked candidates always rank below unblocked ones, whatever their points (stars never win)."""
    return sorted(scores, key=lambda x: (x[1].blocked, -x[1].total))
