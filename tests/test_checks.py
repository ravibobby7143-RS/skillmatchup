"""P2.1/P2.2: every task's checks pass on a known-good and fail on a known-bad workbook."""

from pathlib import Path

import pytest
from openpyxl import load_workbook

from skillmatchup.evals import negatives
from skillmatchup.evals.checks import FAMILIES, Ctx, integrity, score
from skillmatchup.evals.tasks import TASKS, bad_solution, by_id


def test_ten_tasks_all_families() -> None:
    assert len(TASKS) == 10
    assert {f for t in TASKS for f in t.families} == set(FAMILIES)
    for t in TASKS:
        assert len(set(t.families)) >= 3, t.id


@pytest.mark.parametrize("task", TASKS, ids=[t.id for t in TASKS])
def test_known_good_passes(task, tmp_path: Path) -> None:
    task.build(tmp_path)
    task.solve(tmp_path)
    res = task.check(Ctx(tmp_path / "out.xlsx"))
    assert all(r.ok for r in res), [r for r in res if not r.ok]
    assert score(res)[2] == 1.0
    fams = {r.family for r in res}
    assert len(fams) >= 3, fams


@pytest.mark.parametrize("task", TASKS, ids=[t.id for t in TASKS])
def test_known_bad_fails(task, tmp_path: Path) -> None:
    task.build(tmp_path)
    bad_solution(task, tmp_path)
    res = task.check(Ctx(tmp_path / "out.xlsx"))
    assert score(res)[2] < 1.0


def test_missing_output_scores_zero(tmp_path: Path) -> None:
    res = integrity(Ctx(tmp_path / "out.xlsx"), ["Sales"])
    assert score(res)[2] == 0.0


def test_corrupt_zip(tmp_path: Path) -> None:
    p = tmp_path / "out.xlsx"
    p.write_bytes(b"PK\x03\x04 not really a zip")
    res = integrity(Ctx(p), ["Sales"])
    assert not all(r.ok for r in res)
    assert score(res)[2] == 0.0


def test_hardcoded_total_fails_formula_check(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    t = TASKS[0]
    t.build(tmp_path)
    wb = load_workbook(tmp_path / "in.xlsx")
    ws = wb["Sales"]
    ws["A12"] = "Total"
    ws["B12"] = sum(ws.cell(r, 2).value for r in range(2, 12))
    ws["C12"] = "=SUM(C2:C11)"
    wb.save(tmp_path / "out.xlsx")
    res = {r.name: r for r in t.check(Ctx(tmp_path / "out.xlsx"))}
    assert not res["units_total_is_formula"].ok
    assert res["units_total_value"].ok  # value right, but hardcoded: formula family catches it


def test_overwritten_model_formula_detected(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    t = TASKS[1]
    t.build(tmp_path)
    wb = load_workbook(tmp_path / "in.xlsx")
    wb["Inputs"]["B2"] = 0.08
    wb["Model"]["F2"] = 1360.49  # value pasted over a formula
    wb.save(tmp_path / "out.xlsx")
    res = {r.name: r for r in t.check(Ctx(tmp_path / "out.xlsx"))}
    assert not res["model_formulas_preserved"].ok


NEG = [(t, name) for t in TASKS for name in negatives.fixtures(t)]


@pytest.mark.parametrize(("task", "checker"), NEG, ids=[f"{t.id}-{n}" for t, n in NEG])
def test_every_checker_has_failing_negative(task, checker, tmp_path: Path) -> None:
    """P2.2: a mutation of the known-good output that makes this checker fail."""
    task.build(tmp_path)
    negatives.fixtures(task)[checker](tmp_path)
    res = {r.name: r for r in task.check(Ctx(tmp_path / "out.xlsx"))}
    assert checker in res and not res[checker].ok, {k: v.ok for k, v in res.items()}


@pytest.mark.parametrize(("task_id", "checker", "fx"), negatives.EXTRA,
                         ids=[f"{t}-{c}-{i}" for i, (t, c, _) in enumerate(negatives.EXTRA)])
def test_auditor_wrong_workbooks_fail(task_id, checker, fx, tmp_path: Path) -> None:
    task = by_id(task_id)
    task.build(tmp_path)
    fx(tmp_path)
    res = {r.name: r for r in task.check(Ctx(tmp_path / "out.xlsx"))}
    assert checker in res and not res[checker].ok, {k: v.ok for k, v in res.items()}


def test_every_checker_is_covered_by_a_negative(tmp_path: Path) -> None:
    for t in TASKS:
        d = tmp_path / t.id
        d.mkdir()
        t.build(d)
        t.solve(d)
        names = {r.name for r in t.check(Ctx(d / "out.xlsx"))}
        assert names == set(negatives.fixtures(t)), t.id


def _alt(task_id: str, tmp_path: Path, sheet: str, **cells: object) -> dict[str, object]:
    t = by_id(task_id)
    tmp_path.mkdir(parents=True)
    t.build(tmp_path)
    t.solve(tmp_path)
    wb = load_workbook(tmp_path / "out.xlsx")
    for k, v in cells.items():
        wb[sheet][k] = v
    wb.save(tmp_path / "out.xlsx")
    res = t.check(Ctx(tmp_path / "out.xlsx"))
    return {"ratio": score(res)[2], "unsupported": [r.name for r in res if r.unsupported]}


def test_equivalent_correct_formulas_are_accepted(tmp_path: Path) -> None:
    assert _alt("T10_named_range", tmp_path / "a", "Calc", C5="=TaxRate*B5")["ratio"] == 1.0
    assert _alt("T01_total_row", tmp_path / "b", "Sales", B12="=SUBTOTAL(9,B2:B11)")["ratio"] == 1.0
    assert _alt("T01_total_row", tmp_path / "b2", "Sales",
                B12="=" + "+".join(f"B{i}" for i in range(2, 12)))["ratio"] == 1.0
    assert _alt("T03_margin_column", tmp_path / "d", "PL", D2="=1-C2/B2")["ratio"] == 1.0
    assert _alt("T06_sumif_summary", tmp_path / "e", "Summary", A6="Total", B6="=SUM(B2:B5)")["ratio"] == 1.0
    r = _alt("T06_sumif_summary", tmp_path / "c", "Summary",
             B2="=SUMIFS(Transactions!B:B,Transactions!A:A,A2)")
    assert r["ratio"] == 1.0, r


def test_unsupported_checks_are_excluded_not_failed() -> None:
    from skillmatchup.evals.checks import CheckResult
    res = [CheckResult("a", "values", True), CheckResult("b", "values", False, unsupported=True)]
    assert score(res) == (1, 1, 1.0)


def _scored(task_id: str, tmp_path: Path, write) -> tuple[float, list]:  # type: ignore[no-untyped-def]
    from openpyxl import load_workbook

    from skillmatchup.evals.checks import Ctx, score
    from skillmatchup.evals.tasks import by_id
    t = by_id(task_id)
    tmp_path.mkdir(parents=True, exist_ok=True)
    t.build(tmp_path)
    t.solve(tmp_path)
    wb = load_workbook(tmp_path / "out.xlsx")
    write(wb)
    wb.save(tmp_path / "out.xlsx")
    res = t.check(Ctx(tmp_path / "out.xlsx"))
    return score(res)[2], res


def test_isblank_iserror_correct_formulas_score_full(tmp_path: Path) -> None:
    """loop-5 QA medium: correct guarded formulas were scored ~0.9 (wrong) instead of 1.0."""
    def t03(wb):  # type: ignore[no-untyped-def]
        for i in range(2, 10):
            wb["PL"][f"D{i}"] = f'=IF(ISBLANK(B{i}),"",(B{i}-C{i})/B{i})'
    r, res = _scored("T03_margin_column", tmp_path / "a", t03)
    assert r == 1.0, [x for x in res if not x.ok]

    def t07(wb):  # type: ignore[no-untyped-def]
        for i in range(2, 7):
            wb["Ratios"][f"C{i}"] = f"=IF(ISERROR(A{i}/B{i}),0,A{i}/B{i})"
    r, res = _scored("T07_fix_div0", tmp_path / "b", t07)
    assert r == 1.0, [x for x in res if not x.ok]


def test_unevaluable_correct_formula_is_unsupported_not_wrong(tmp_path: Path) -> None:
    def t07(wb):  # type: ignore[no-untyped-def]
        for i in range(2, 7):  # ISODD is outside the evaluator's subset
            wb["Ratios"][f"C{i}"] = f"=IF(ISODD(1),IFERROR(A{i}/B{i},0),0)"
    _, res = _scored("T07_fix_div0", tmp_path, t07)
    agg = {x.name: x for x in res}
    assert agg["no_errors_correct_values"].unsupported and agg["guarded_formulas"].unsupported


def test_unsupported_probe_never_passes(tmp_path: Path) -> None:
    """loop-5 QA low: IF(B2=5000,0.36,FOO(C2)) scored 1.0; a probe that cannot be evaluated is not a pass."""
    def t03(wb):  # type: ignore[no-untyped-def]
        for i in range(2, 10):
            wb["PL"][f"D{i}"] = f"=IF(B{i}>0,(B{i}-C{i})/B{i},FOO(C{i}))+0*FOO(B{i})"
    r, res = _scored("T03_margin_column", tmp_path, t03)
    assert {x.name: x for x in res}["margin_formulas"].ok is False


def test_definite_failure_beats_unsupported_in_aggregate() -> None:
    from skillmatchup.evals.checks import CheckResult, aggregate
    a = aggregate("x", "values", [CheckResult("c1", "values", False, "unsup", unsupported=True),
                                  CheckResult("c2", "values", False, "wrong")])
    assert not a.ok and not a.unsupported
    b = aggregate("x", "values", [CheckResult("c1", "values", False, "unsup", unsupported=True),
                                  CheckResult("c2", "values", True)])
    assert b.unsupported


def test_no_inf_from_division() -> None:
    from openpyxl import Workbook

    from skillmatchup.evals.fxeval import Evaluator, ExcelError
    wb = Workbook()
    ws = wb.active
    ws["A1"], ws["A2"] = "=1E308/1E-10", "=IFERROR(1E308/1E-10,0)"
    v = Evaluator(wb).cell_value(ws.title, "A1")
    assert isinstance(v, ExcelError) and v.code == "#NUM!"
    assert Evaluator(wb).cell_value(ws.title, "A2") == 0
