"""P6.7: the hard suite separates - every task's reference scores 1.0, its naive solution < 1.0, and the checker
is deterministic (same output => same per-check results)."""

from __future__ import annotations

from pathlib import Path

import pytest

from skillmatchup.evals.checks import Ctx, score
from skillmatchup.evals.hard_tasks import HARD_TASKS, NAIVE
from skillmatchup.evals.tasks import OUT, by_id


def _run(task_id: str, d: Path, naive: bool) -> tuple[float, list]:  # type: ignore[type-arg]
    t = by_id(task_id)
    d.mkdir(parents=True, exist_ok=True)
    t.build(d)
    (NAIVE[task_id] if naive else t.solve)(d)
    res = t.check(Ctx(d / OUT))
    return score(res)[2], res


def test_suite_shape() -> None:
    assert len(HARD_TASKS) >= 6
    assert set(NAIVE) == {t.id for t in HARD_TASKS}
    assert len({t.id for t in HARD_TASKS}) == len(HARD_TASKS)


@pytest.mark.parametrize("task_id", [t.id for t in HARD_TASKS])
def test_reference_scores_full(task_id: str, tmp_path: Path) -> None:
    ratio, res = _run(task_id, tmp_path, naive=False)
    assert ratio == 1.0, [(r.name, r.detail) for r in res if not r.ok]
    assert not any(r.unsupported for r in res), [r.name for r in res if r.unsupported]


@pytest.mark.parametrize("task_id", [t.id for t in HARD_TASKS])
def test_naive_solution_is_separated(task_id: str, tmp_path: Path) -> None:
    ratio, res = _run(task_id, tmp_path, naive=True)
    assert ratio < 1.0, task_id
    assert not any(r.unsupported for r in res if not r.ok), "a naive failure must be a definite failure"


@pytest.mark.parametrize("task_id", [t.id for t in HARD_TASKS])
def test_checker_is_deterministic(task_id: str, tmp_path: Path) -> None:
    a = _run(task_id, tmp_path / "a", naive=True)[1]
    b = _run(task_id, tmp_path / "b", naive=True)[1]
    assert [(r.name, r.ok) for r in a] == [(r.name, r.ok) for r in b]


@pytest.mark.parametrize("task_id", [t.id for t in HARD_TASKS])
def test_untouched_input_fails(task_id: str, tmp_path: Path) -> None:
    """Doing nothing (copying the input, or no output) never passes."""
    import shutil
    t = by_id(task_id)
    tmp_path.mkdir(exist_ok=True)
    t.build(tmp_path)
    if t.inputs[0].endswith(".xlsx"):
        shutil.copy(tmp_path / t.inputs[0], tmp_path / OUT)
    assert score(t.check(Ctx(tmp_path / OUT)))[2] < 1.0


def test_hard_tie_and_unsupported_are_inconclusive() -> None:
    from skillmatchup.evals import harness
    same = {"per_record": {"H01#1": 0.5, "H02#1": 1.0}, "correctness_mean": 0.75, "correctness_sd_across_runs": 0.3}
    assert harness.decide(same, dict(same), 10, 5, False, [])[0] == "INCONCLUSIVE"
    uns = {**same, "unsupported_checks": 1}
    assert harness.decide(same, {**uns, "per_record": {"H01#1": 1.0, "H02#1": 1.0}}, 10, 5, False, [])[0] == \
        "INCONCLUSIVE"


# ---- loop-6 QA/Product: alternative CORRECT outputs score 1.0 (nothing unsupported); WRONG ones score < 1.0
def _variant(task_id: str, d: Path, edit) -> tuple[float, list]:  # type: ignore[no-untyped-def,type-arg]
    from openpyxl import load_workbook
    t = by_id(task_id)
    d.mkdir(parents=True, exist_ok=True)
    t.build(d)
    t.solve(d)
    wb = load_workbook(d / OUT)
    edit(wb)
    wb.save(d / OUT)
    res = t.check(Ctx(d / OUT))
    return score(res)[2], res


def _set(sheet: str, **cells: object):  # type: ignore[no-untyped-def]
    def f(wb) -> None:  # type: ignore[no-untyped-def]
        for k, v in cells.items():
            wb[sheet][k] = v
    return f


def _h04_split(wb) -> None:  # type: ignore[no-untyped-def]
    from openpyxl.formatting.formatting import ConditionalFormattingList
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import PatternFill
    from openpyxl.worksheet.cell_range import MultiCellRange
    from openpyxl.worksheet.datavalidation import DataValidation
    ws = wb["Staff"]
    ws.data_validations.dataValidation[0].sqref = MultiCellRange("B2:B11")
    dv = DataValidation(type="list", formula1='"Ops,Sales,Finance"')
    dv.add("B12:B14")
    ws.add_data_validation(dv)
    ws.conditional_formatting = ConditionalFormattingList()
    red = PatternFill("solid", start_color="FFC7CE")
    ws.conditional_formatting.add("C2:C11", FormulaRule(formula=["C2>100000"], fill=red))
    ws.conditional_formatting.add("C12:C14", FormulaRule(formula=["$C12>100000"], fill=red))


def _date_fmt(fmt: str):  # type: ignore[no-untyped-def]
    def f(wb) -> None:  # type: ignore[no-untyped-def]
        for r in range(2, 7):
            for k in (2, 3):
                wb["Shipments"].cell(r, k).number_format = fmt
    return f


def _h03(formula: str):  # type: ignore[no-untyped-def]
    def f(wb) -> None:  # type: ignore[no-untyped-def]
        for i in range(2, 7):
            wb["H1 Summary"][f"B{i}"] = formula.format(i=i)
    return f


CORRECT = {
    "h05_iso_builtin": ("H05_text_dates_us", _date_fmt("yyyy-mm-dd;@")),
    "h05_upper": ("H05_text_dates_us", _date_fmt("YYYY-MM-DD")),
    "h05_locale": ("H05_text_dates_us", _date_fmt("[$-409]yyyy-mm-dd;@")),
    "h05_days": ("H05_text_dates_us", lambda wb: [wb["Shipments"].__setitem__(f"D{r}", f"=DAYS(C{r},B{r})")
                                                 for r in range(2, 7)]),
    "h04_split_and_expression": ("H04_extend_name_validation_cf", _h04_split),
    "h03_lowercase_sheet": ("H03_cross_sheet_unordered",
                            _h03("=SUMIF('q1 sales'!$A$2:$A$6,A{i},'q1 sales'!$B$2:$B$6)"
                                 "+SUMIF('Q2 SALES'!$A$2:$A$6,A{i},'Q2 SALES'!$B$2:$B$6)")),
    "h03_vlookup": ("H03_cross_sheet_unordered",
                    _h03("=VLOOKUP(A{i},'Q1 Sales'!$A$2:$B$6,2,FALSE)+VLOOKUP(A{i},'Q2 Sales'!$A$2:$B$6,2,FALSE)")),
    "h03_index_match": ("H03_cross_sheet_unordered",
                        _h03("=INDEX('Q1 Sales'!$B$2:$B$6,MATCH(A{i},'Q1 Sales'!$A$2:$A$6,0))"
                             "+INDEX('Q2 Sales'!$B$2:$B$6,MATCH(A{i},'Q2 Sales'!$A$2:$A$6,0))")),
    "h03_xlookup": ("H03_cross_sheet_unordered",
                    _h03("=_xlfn.XLOOKUP(A{i},'Q1 Sales'!$A$2:$A$6,'Q1 Sales'!$B$2:$B$6)"
                         "+_xlfn.XLOOKUP(A{i},'Q2 Sales'!$A$2:$A$6,'Q2 Sales'!$B$2:$B$6)")),
    "h01_lowercase": ("H01_insert_rows_refs", _set("Ledger", B14="=sum(b2:b13)")),
    "h01_vlookup": ("H01_insert_rows_refs", _set("Report", B2="=VLOOKUP(\"Utilities\",Ledger!A2:B13,2,FALSE)")),
    "h02_pad_fmt": ("H02_csv_ids_as_text", lambda wb: [setattr(wb["Parts"].cell(r, 5), "number_format",
                                                               "0.00_);(0.00)") for r in range(2, 8)]),
    "h06_product": ("H06_edit_styled_sheet", _set("Prices", D9="=PRODUCT(B9,C9)")),
}
def _col(sheet: str, col: str, rows: range, f):  # type: ignore[no-untyped-def]
    def e(wb) -> None:  # type: ignore[no-untyped-def]
        for i in rows:
            wb[sheet][f"{col}{i}"] = f(i)
    return e


def _h10_table(ref: str):  # type: ignore[no-untyped-def]
    def e(wb) -> None:  # type: ignore[no-untyped-def]
        t = wb["Orders"].tables["OrdersTbl"]
        t.ref = ref
        if t.autoFilter is not None:
            t.autoFilter.ref = ref
    return e


CORRECT.update({
    "h07_index_match": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: (
        f"=B{i}*INDEX(Rates!$B$2:$B$5,MATCH(B{i},Rates!$A$2:$A$5,1))"))),
    "h07_xlookup_next_smaller": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: (
        f"=B{i}*_xlfn.XLOOKUP(B{i},Rates!$A$2:$A$5,Rates!$B$2:$B$5,,-1)"))),
    "h07_lookup": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: (
        f"=B{i}*LOOKUP(B{i},Rates!$A$2:$A$5,Rates!$B$2:$B$5)"))),
    "h07_nested_if_refs": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: (
        f"=IF(B{i}>=Rates!$A$5,B{i}*Rates!$B$5,IF(B{i}>=Rates!$A$4,B{i}*Rates!$B$4,IF(B{i}>=Rates!$A$3,"
        f"B{i}*Rates!$B$3,B{i}*Rates!$B$2)))"))),
    "h07_rounded_to_cents": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: (
        f"=ROUND(B{i}*VLOOKUP(B{i},Rates!$A$2:$B$5,2),2)"))),
    "h08_percent_format": ("H08_messy_number_text", lambda wb: setattr(wb["Raw"]["B6"], "number_format", "0.0%")),
    "h08_percent_optional_digits": ("H08_messy_number_text",  # loop 2 Q7-L2-2
                                    lambda wb: setattr(wb["Raw"]["B6"], "number_format", "0.0#%")),
    "h08_percent_three_decimals": ("H08_messy_number_text",  # audit Q7-3: any percent format is allowed
                                   lambda wb: setattr(wb["Raw"]["B6"], "number_format", "#,##0.000%")),
    "h09_whole_column_sum": ("H09_unmerge_fill_down", _set("Flat", F1="=SUM(C:C)")),
    "h10_whole_column_sum": ("H10_grow_excel_table", _set("Summary", B1="=SUM(Orders!D:D)")),
    "h11_iferror_margin": ("H11_error_free_formulas", _col("Sales", "D", range(2, 9), lambda i: (
        f"=IFERROR((B{i}-C{i})/B{i},0)"))),
    "h11_xlookup_not_found": ("H11_error_free_formulas", _col("Sales", "E", range(2, 9), lambda i: (
        f'=_xlfn.XLOOKUP(A{i},Products!$A$2:$A$6,Products!$C$2:$C$6,"Not found")'))),
    "h11_ifna_index_match": ("H11_error_free_formulas", _col("Sales", "E", range(2, 9), lambda i: (
        f'=_xlfn.IFNA(INDEX(Products!$C$2:$C$6,MATCH(A{i},Products!$A$2:$A$6,0)),"Not found")'))),
    "h11_countif_guard": ("H11_error_free_formulas", _col("Sales", "E", range(2, 9), lambda i: (
        f'=IF(COUNTIF(Products!$A$2:$A$6,A{i})=0,"Not found",VLOOKUP(A{i},Products!$A$2:$C$6,3,FALSE))'))),
    "h11_n_guard_whole_columns": ("H11_error_free_formulas", lambda wb: [
        _col("Sales", "D", range(2, 9), lambda i: f"=IF(N(B{i})=0,0,(N(B{i})-N(C{i}))/N(B{i}))")(wb),
        _col("Sales", "E", range(2, 9), lambda i: (
            f'=IFERROR(INDEX(Products!$C:$C,MATCH(A{i},Products!$A:$A,0)),"Not found")'))(wb)]),
    "h12_product": ("H12_sort_rows_with_formulas", _col("Sales", "D", range(2, 10), lambda i: f"=PRODUCT(B{i}:C{i})")),
    "h12_swapped": ("H12_sort_rows_with_formulas", _col("Sales", "D", range(2, 10), lambda i: f"=C{i}*B{i}")),
})

WRONG = {
    "h07_exact_match_lookup": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: (
        f"=B{i}*VLOOKUP(B{i},Rates!$A$2:$B$5,2,FALSE)"))),
    "h07_hardcoded_one_tier_rate": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: (  # Q7-2
        f"=B{i}*IF(B{i}>=50000,Rates!$B$5,IF(B{i}>=25000,0.05,IF(B{i}>=10000,Rates!$B$3,Rates!$B$2)))"))),
    "h07_unanchored_rates_range": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: (  # Q7-L2-1
        f"=B{i}*VLOOKUP(B{i},Rates!A{i}:B{i + 3},2,TRUE)"))),
    "h11_approximate_lookup_on_ids": ("H11_error_free_formulas", _col("Sales", "E", range(2, 9), lambda i: (
        f'=IFERROR(VLOOKUP(A{i},Products!$A$2:$C$6,3),"Not found")'))),
    "h07_hardcoded_values": ("H07_commission_tiers", _col("Reps", "C", range(2, 10), lambda i: 100.0)),
    "h08_percent_not_divided": ("H08_messy_number_text", _set("Raw", B6=12.5)),
    "h08_na_as_zero": ("H08_messy_number_text", _set("Raw", B8=0)),
    "h09_subtotal_kept": ("H09_unmerge_fill_down", _set("Flat", A12="North", B12="Subtotal", C12=21)),
    "h10_table_not_grown": ("H10_grow_excel_table", _h10_table("A1:D8")),
    "h10_summary_stale": ("H10_grow_excel_table", _set("Summary", B1="=SUM(Orders!D2:D8)")),
    "h11_blank_instead_of_zero": ("H11_error_free_formulas", _col("Sales", "D", range(2, 9), lambda i: (
        f'=IFERROR((B{i}-C{i})/B{i},"")'))),
    "h11_hardcoded_price": ("H11_error_free_formulas", _set("Sales", E2=0.35)),
    "h12_values_not_formulas": ("H12_sort_rows_with_formulas", lambda wb: [
        wb["Sales"].__setitem__(f"D{i}", float(wb["Sales"][f"B{i}"].value) * float(wb["Sales"][f"C{i}"].value))
        for i in range(2, 10)]),
    "h12_total_moved": ("H12_sort_rows_with_formulas", _set("Sales", A10="Ana", A2="Total")),
    "h01_b3_hardcoded": ("H01_insert_rows_refs", _set("Report", B3=0.0169)),
    "h01_labels_deleted": ("H01_insert_rows_refs", _set("Report", A1=None, A2=None, A3=None)),
    "h01_header_deleted": ("H01_insert_rows_refs", _set("Ledger", A1=None, B1=None)),
    "h05_header_overwritten": ("H05_text_dates_us", _set("Shipments", B1="Ship", C1="Deliv")),
    "h06_title_size": ("H06_edit_styled_sheet", lambda wb: setattr(
        wb["Prices"]["A1"], "font", __import__("openpyxl.styles", fromlist=["Font"]).Font(bold=True, size=9))),
    "h06_header_fill": ("H06_edit_styled_sheet", lambda wb: setattr(
        wb["Prices"]["A2"], "fill", __import__("openpyxl.styles", fromlist=["PatternFill"]).PatternFill())),
    "h06_width": ("H06_edit_styled_sheet", lambda wb: setattr(wb["Prices"].column_dimensions["B"], "width", 3)),
    "h04_colour": ("H04_extend_name_validation_cf", lambda wb: [setattr(r.dxf.fill, "fgColor", "FF00FF00")
                                                               for cf in wb["Staff"].conditional_formatting
                                                               for r in cf.rules]),
}


@pytest.mark.parametrize("name", sorted(CORRECT))
def test_alternative_correct_outputs_score_full(name: str, tmp_path: Path) -> None:
    tid, edit = CORRECT[name]
    ratio, res = _variant(tid, tmp_path, edit)
    assert ratio == 1.0 and not any(r.unsupported for r in res), [(r.name, r.detail, r.unsupported)
                                                                   for r in res if not r.ok or r.unsupported]


@pytest.mark.parametrize("name", sorted(WRONG))
def test_wrong_outputs_score_below_full(name: str, tmp_path: Path) -> None:
    tid, edit = WRONG[name]
    assert _variant(tid, tmp_path, edit)[0] < 1.0


def test_loop6_2_checker_fixes(tmp_path: Path) -> None:
    """QA loop-6 QA2-5/QA2-6: H04 extra rules fail; H06 equivalent currency formats pass."""
    from openpyxl import load_workbook
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.worksheet.datavalidation import DataValidation

    from skillmatchup.evals.checks import Ctx
    h04 = next(t for t in HARD_TASKS if t.id.startswith("H04"))
    h06 = next(t for t in HARD_TASKS if t.id.startswith("H06"))
    for kind in ("dv", "cf"):
        d = tmp_path / kind
        d.mkdir()
        h04.build(d)
        h04.solve(d)
        wb = load_workbook(d / "out.xlsx")
        if kind == "dv":
            x = DataValidation(type="list", formula1='"Ops,Sales"')
            x.add("B12:B14")
            wb["Staff"].add_data_validation(x)
        else:
            wb["Staff"].conditional_formatting.add("C2:C14", CellIsRule(operator="lessThan", formula=["1"]))
        wb.save(d / "out.xlsx")
        res = h04.check(Ctx(d / "out.xlsx"))
        assert any(r.name == "no_other_rules_added" and not r.ok for r in res), kind
    h05 = next(t for t in HARD_TASKS if t.id.startswith("H05"))
    d = tmp_path / "qsep"
    d.mkdir()
    h05.build(d)
    h05.solve(d)
    wb = load_workbook(d / "out.xlsx")
    for ws in wb.worksheets:  # QA loop-6 QA4-1: quoted date separators display identically
        for row in ws.iter_rows():
            for c in row:
                if c.number_format.lower().startswith("yyyy-mm-dd"):
                    c.number_format = 'yyyy"-"mm"-"dd'
    wb.save(d / "out.xlsx")
    assert all(r.ok for r in h05.check(Ctx(d / "out.xlsx")))
    for fmt in ("$#,##0.00", "[$$-409]#,##0.00"):
        d = tmp_path / ("f" + str(len(fmt)))
        d.mkdir()
        h06.build(d)
        h06.solve(d)
        wb = load_workbook(d / "out.xlsx")
        for k in (2, 4):
            wb["Prices"].cell(9, k).number_format = fmt
        wb.save(d / "out.xlsx")
        assert all(r.ok for r in h06.check(Ctx(d / "out.xlsx"))), fmt


def test_loop6_3_checker_fixes(tmp_path: Path) -> None:
    """QA loop-6 QA3-1/2/5: absolute-row CF anchors, literal-text formats and hidden dropdowns fail."""
    from openpyxl import load_workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import PatternFill

    from skillmatchup.evals.checks import Ctx
    h04 = next(t for t in HARD_TASKS if t.id.startswith("H04"))
    h06 = next(t for t in HARD_TASKS if t.id.startswith("H06"))
    h02 = next(t for t in HARD_TASKS if t.id.startswith("H02"))

    def mk(task, name):  # type: ignore[no-untyped-def]
        d = tmp_path / name
        d.mkdir()
        task.build(d)
        task.solve(d)
        return d, load_workbook(d / "out.xlsx")

    for anchor in ("$C$2", "C$2"):
        d, wb = mk(h04, "a" + anchor.replace("$", "_"))
        from openpyxl.formatting.formatting import ConditionalFormattingList
        ws = wb["Staff"]
        ws.conditional_formatting = ConditionalFormattingList()
        ws.conditional_formatting.add("C2:C14", FormulaRule(formula=[f"{anchor}>100000"],
                                                            fill=PatternFill("solid", bgColor="FFC7CE")))
        wb.save(d / "out.xlsx")
        assert not all(r.ok for r in h04.check(Ctx(d / "out.xlsx"))), anchor
    d, wb = mk(h04, "dd")
    for dv in wb["Staff"].data_validations.dataValidation:
        dv.showDropDown = True
    wb.save(d / "out.xlsx")
    assert not all(r.ok for r in h04.check(Ctx(d / "out.xlsx")))
    d, wb = mk(h06, "lit")
    for k in (2, 4):
        wb["Prices"].cell(9, k).number_format = '"$#,##0.00"'
    wb.save(d / "out.xlsx")
    assert not all(r.ok for r in h06.check(Ctx(d / "out.xlsx")))
    d, wb = mk(h02, "lit2")
    ws = wb.worksheets[0]
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if c.number_format == "0.00":
                c.number_format = '"0.00"'
    wb.save(d / "out.xlsx")
    assert not all(r.ok for r in h02.check(Ctx(d / "out.xlsx")))
