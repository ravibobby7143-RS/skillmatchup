"""P1.2, P3.3, P3.4, T6: rubric math, stars never win, gap check."""

import datetime as dt

from skillmatchup import gap, rubric

TODAY = dt.date(2026, 12, 20)


def facts(**kw):
    base = {"name": "x", "description": "A specific description of an Excel skill that is long enough.",
            "body": "# A\n# B\nexample", "tokens": 1000, "stars": 10, "installs": 0,
            "last_commit": "2026-12-01", "license": "MIT", "has_scripts": False, "scripts_tested": False,
            "findings_summary": {"critical": 0, "high": 0, "medium": 0, "low": 0},
            "urls": {"repo": "https://github.com/a/b", "raw": "https://raw/x", "license": "l", "commits": "c",
                     "scan": "s"}}
    base.update(kw)
    return base


def test_weights_sum_100_popularity_capped() -> None:
    assert sum(rubric.STATIC_WEIGHTS.values()) + sum(rubric.EVAL_WEIGHTS.values()) == 100
    assert rubric.STATIC_WEIGHTS["popularity"] <= 10
    assert rubric.popularity_points(10**9, 10**9) == 8


def test_stars_never_win() -> None:
    famous = rubric.static_score(facts(stars=50_000, findings_summary={"critical": 1, "high": 0, "medium": 0,
                                                                        "low": 0}), TODAY, 1000)
    tiny = rubric.static_score(facts(stars=10), TODAY, 1000)
    ranked = rubric.rank([("famous", famous), ("tiny", tiny)])
    assert ranked[0][0] == "tiny" and famous.blocked


def test_every_component_has_evidence() -> None:
    s = rubric.static_score(facts(), TODAY, 1000)
    s = rubric.add_eval(s, 0.9, 1.0, 100, 100, 10, 10, "runs/results.json")
    assert all(c.evidence for c in s.components.values())
    assert s.total <= 100


def test_maintenance_buckets() -> None:
    assert rubric.maintenance_points("2026-12-10", TODAY) == 12
    assert rubric.maintenance_points("2025-01-01", TODAY) == 0
    assert rubric.maintenance_points(None, TODAY) == 0


def test_gap_text_only() -> None:
    rows = gap.check("excel", "Use openpyxl on the workbook. Formulas: =SUM( ... preserve existing formulas. "
                     "number_format and bold fonts.")
    st = {r.capability: r.status for r in rows}
    assert st["read_write_xlsx"] == gap.COVERED
    assert st["charts"] == gap.MISSING


def test_missing_required_loses() -> None:
    rows = gap.check("excel", "charts only")
    assert "formulas" in gap.loses(rows)


def test_eval_evidence_dominates_text() -> None:
    rows = gap.check("excel", "formulas formulas formulas", {"formulas": 0.2})
    assert {r.capability: r.status for r in rows}["formulas"] == gap.MISSING


def test_all_categories_defined() -> None:
    assert {"coding", "memory", "finance", "design", "data", "automation", "excel"} <= set(gap.CATEGORIES)
    for c in gap.CATEGORIES.values():
        assert any(cap.required for cap in c.capabilities)
