"""Negative fixtures: for every checker of every task, a mutation of the known-good output that must make that
checker fail (ACCEPTANCE P2.2; dependent checkers may fail too). EXTRA holds additional wrong workbooks found
by auditors that must also fail a named checker. Each fixture writes out.xlsx into a dir that already holds the
task inputs."""

from __future__ import annotations

import datetime as dt
import shutil
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.cell_range import MultiCellRange

from .tasks import OUT, TASKS, Task, by_id

Fixture = Callable[[Path], None]


def _edit(task_id: str, fn: Callable[[Any], None]) -> Fixture:
    def run(d: Path) -> None:
        by_id(task_id).solve(d)
        wb = load_workbook(d / OUT)
        fn(wb)
        wb.save(d / OUT)
    return run


def _set(sheet: str, **cells: Any) -> Callable[[Any], None]:
    def f(wb: Any) -> None:
        for k, v in cells.items():
            wb[sheet][k] = v
    return f


def _junk_sheet(wb: Any) -> None:
    wb.create_sheet("Junk")["A1"] = "junk"


# ---- integrity (shared) ----
def _not_zip(d: Path) -> None:
    (d / OUT).write_bytes(b"this is not a workbook")


def _missing_parts(d: Path) -> None:
    with zipfile.ZipFile(d / OUT, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")


def _corrupt_xml(task: Task) -> Fixture:
    def run(d: Path) -> None:
        task.solve(d)
        src = d / OUT
        tmp = d / "tmp.xlsx"
        with zipfile.ZipFile(src) as zi, zipfile.ZipFile(tmp, "w") as zo:
            for n in zi.namelist():
                zo.writestr(n, b"<broken" if n == "xl/workbook.xml" else zi.read(n))
        shutil.move(str(tmp), str(src))
    return run


def _rename_first_sheet(task: Task) -> Fixture:
    def run(d: Path) -> None:
        task.solve(d)
        wb = load_workbook(d / OUT)
        wb.worksheets[0].title = "Renamed"
        wb.save(d / OUT)
    return run


# ---- T09 charts are rebuilt (openpyxl drops charts on load) ----
def _t09(*, kind: str = "bar", val_col: int = 3, cat_col: int = 1, edit_data: bool = False,
         chart: bool = True) -> Fixture:
    def run(d: Path) -> None:
        wb = load_workbook(d / "in.xlsx")
        ws = wb["Sales"]
        if edit_data:
            ws["B2"] = 999
        if chart:
            ch = BarChart() if kind == "bar" else LineChart()
            ch.add_data(Reference(ws, min_col=val_col, min_row=1, max_row=11), titles_from_data=True)
            ch.set_categories(Reference(ws, min_col=cat_col, min_row=2, max_row=11))
            ws.add_chart(ch, "E2")
        wb.save(d / OUT)
    return run


def _t08_dv(wb: Any) -> None:
    wb["Tasks"].data_validations.dataValidation[0].formula1 = '"X,Y"'


def _t08_cf(wb: Any) -> None:
    ws = wb["Tasks"]
    ws.conditional_formatting = ConditionalFormattingList()
    ws.conditional_formatting.add("C2:C50", CellIsRule(operator="greaterThan", formula=["9"],
                                                       fill=PatternFill("solid", fgColor="FFC7CE")))


def _t10_drop_name(wb: Any) -> None:
    del wb.defined_names["TaxRate"]


def _t05_extra_row(wb: Any) -> None:
    wb["Orders"].append([9999, dt.datetime(2026, 1, 1), 1.0, "CX"])


def _t05_shift_date(wb: Any) -> None:
    ws = wb["Orders"]
    ws["B2"] = ws["B2"].value + dt.timedelta(days=1)


def _t04_unbold(wb: Any) -> None:
    wb["Data"]["A1"].font = Font(bold=False)


def _t04_unfreeze(wb: Any) -> None:
    wb["Data"].freeze_panes = None


def _t04_narrow(wb: Any) -> None:
    wb["Data"].column_dimensions["A"].width = 10


def _t03_fmt(wb: Any) -> None:
    wb["PL"]["D2"].number_format = "0%"


def _t05_fmt(wb: Any) -> None:
    wb["Orders"]["C2"].number_format = "General"


def _t05_header(wb: Any) -> None:
    wb["Orders"]["A1"] = "ID#"


def _t06_extra(wb: Any) -> None:
    wb["Summary"].append(["Bogus", 999])


SPECIFIC: dict[str, dict[str, Fixture]] = {
    "T01_total_row": {
        "fixture_unchanged": _edit("T01_total_row", _set("Sales", A1="Area")),
        "no_extra_cells": _edit("T01_total_row", _set("Sales", D2="junk")),
        "no_extra_sheets": _edit("T01_total_row", _junk_sheet),
        "label_total": _edit("T01_total_row", _set("Sales", A12="Sum")),
        "units_total_is_formula": _edit("T01_total_row", _set("Sales", B12=sum(range(1)) + 0)),
        "revenue_total_is_formula": _edit("T01_total_row", _set("Sales", C12=0)),
        "units_total_value": _edit("T01_total_row", _set("Sales", B12="=SUM(B2:B10)")),
        "revenue_total_value": _edit("T01_total_row", _set("Sales", C12="=SUM(C2:C10)")),
        "data_unchanged": _edit("T01_total_row", _set("Sales", A2="Changed")),
        "no_extra_rows": _edit("T01_total_row", _set("Sales", A14="junk", B14="=1/0")),
    },
    "T02_preserve_formulas": {
        "no_extra_sheets": _edit("T02_preserve_formulas", _junk_sheet),
        "fixture_unchanged": _edit("T02_preserve_formulas", _set("Inputs", A2="Junk")),
        "no_extra_cells": _edit("T02_preserve_formulas", _set("Model", H9="junk")),
        "growth_updated": _edit("T02_preserve_formulas", _set("Inputs", B2=0.07)),
        "model_formulas_preserved": _edit("T02_preserve_formulas", _set("Model", B3=300)),
        "other_inputs_unchanged": _edit("T02_preserve_formulas", _set("Inputs", B1=2000)),
        "y5_revenue_recomputes": _edit("T02_preserve_formulas", _set("Model", F2="=E2")),
        "total_profit_recomputes": _edit("T02_preserve_formulas", _set("Model", G3="=SUM(B3:E3)")),
    },
    "T03_margin_column": {
        "no_extra_sheets": _edit("T03_margin_column", _junk_sheet),
        "fixture_unchanged": _edit("T03_margin_column", _set("PL", B9=16600)),
        "no_extra_cells": _edit("T03_margin_column", _set("PL", F3="x")),
        "header": _edit("T03_margin_column", _set("PL", D1="Margin")),
        "margin_formulas": _edit("T03_margin_column", _set("PL", D2=0.36)),
        "margin_values": _edit("T03_margin_column", _set("PL", D2="=(B2-C2)/C2")),
        "percent_1dp_format": _edit("T03_margin_column", _t03_fmt),
    },
    "T04_formatting": {
        "fixture_unchanged": _edit("T04_formatting", _set("Data", A1="Name")),
        "no_extra_cells": _edit("T04_formatting", _set("Data", E5="junk")),
        "no_extra_sheets": _edit("T04_formatting", _junk_sheet),
        "header_bold": _edit("T04_formatting", _t04_unbold),
        "freeze_below_header": _edit("T04_formatting", _t04_unfreeze),
        "col_a_width": _edit("T04_formatting", _t04_narrow),
        "data_unchanged": _edit("T04_formatting", _set("Data", C2=0)),
    },
    "T05_csv_import": {
        "no_extra_cells": _edit("T05_csv_import", _set("Orders", F3="junk")),
        "no_extra_sheets": _edit("T05_csv_import", _junk_sheet),
        "amount_numeric": _edit("T05_csv_import", _set("Orders", C2="19.99")),
        "id_numeric": _edit("T05_csv_import", _set("Orders", A2="1001")),
        "dates_are_dates": _edit("T05_csv_import", _set("Orders", B2="2026-01-01")),
        "amounts_exact": _edit("T05_csv_import", _set("Orders", C2=20.99)),
        "dates_exact": _edit("T05_csv_import", _t05_shift_date),
        "row_count": _edit("T05_csv_import", _t05_extra_row),
        "amount_2dp_format": _edit("T05_csv_import", _t05_fmt),
        "header_row": _edit("T05_csv_import", _t05_header),
        "ids_exact": _edit("T05_csv_import", _set("Orders", A2=1002)),
        "customers_exact": _edit("T05_csv_import", _set("Orders", D2="")),
    },
    "T06_sumif_summary": {
        "no_extra_sheets": _edit("T06_sumif_summary", _junk_sheet),
        "fixture_unchanged": _edit("T06_sumif_summary", _set("Transactions", A1=None)),
        "no_extra_cells": _edit("T06_sumif_summary", _set("Transactions", D2="x")),
        "summary_header": _edit("T06_sumif_summary", _set("Summary", A1=None)),
        "categories_listed": _edit("T06_sumif_summary", _t06_extra),
        "sumif_formulas": _edit("T06_sumif_summary", _set("Summary", B2=1.0)),
        "totals_correct": _edit("T06_sumif_summary", _set(
            "Summary", B2="=SUMIF(Transactions!$A$2:$A$20,A2,Transactions!$B$2:$B$20)")),
        "source_unchanged": _edit("T06_sumif_summary", _set("Transactions", B2=0)),
    },
    "T07_fix_div0": {
        "no_extra_sheets": _edit("T07_fix_div0", _junk_sheet),
        "fixture_unchanged": _edit("T07_fix_div0", _set("Ratios", A1=None)),
        "no_extra_cells": _edit("T07_fix_div0", _set("Ratios", E2="x")),
        "guarded_formulas": _edit("T07_fix_div0", _set("Ratios", C2=25)),
        "no_errors_correct_values": _edit("T07_fix_div0", _set("Ratios", C4="=IFERROR(A4/B4,1)")),
        "inputs_unchanged": _edit("T07_fix_div0", _set("Ratios", A2=1)),
    },
    "T08_keep_validation": {
        "no_extra_sheets": _edit("T08_keep_validation", _junk_sheet),
        "fixture_unchanged": _edit("T08_keep_validation", _set("Tasks", A2="XXX")),
        "no_extra_cells": _edit("T08_keep_validation", _set("Tasks", A10="x")),
        "row7_task": _edit("T08_keep_validation", _set("Tasks", A7="Ship")),
        "row7_status": _edit("T08_keep_validation", _set("Tasks", B7="Done")),
        "row7_days": _edit("T08_keep_validation", _set("Tasks", C7=5)),
        "row8_task": _edit("T08_keep_validation", _set("Tasks", A8="QA")),
        "row8_status": _edit("T08_keep_validation", _set("Tasks", B8="Open")),
        "row8_days": _edit("T08_keep_validation", _set("Tasks", C8=2)),
        "data_validation_kept": _edit("T08_keep_validation", _t08_dv),
        "conditional_format_kept": _edit("T08_keep_validation", _t08_cf),
    },
    "T09_bar_chart": {
        "no_extra_sheets": _edit("T09_bar_chart", _junk_sheet),
        "fixture_unchanged": _edit("T09_bar_chart", _set("Sales", A1=None)),
        "no_extra_cells": _edit("T09_bar_chart", _set("Sales", E2="x")),
        "chart_exists": _t09(chart=False),
        "is_bar_chart": _t09(kind="line"),
        "chart_series_revenue": _t09(val_col=2),
        "chart_categories_region": _t09(cat_col=2),
        "data_unchanged": _t09(edit_data=True),
    },
    "T10_named_range": {
        "no_extra_sheets": _edit("T10_named_range", _junk_sheet),
        "fixture_unchanged": _edit("T10_named_range", _set("Calc", B2=999)),
        "no_extra_cells": _edit("T10_named_range", _set("Calc", A7="x")),
        "named_range_kept": _edit("T10_named_range", _t10_drop_name),
        "a5_item": _edit("T10_named_range", _set("Calc", A5="Thing")),
        "b5_amount": _edit("T10_named_range", _set("Calc", B5=401)),
        "c5_formula": _edit("T10_named_range", _set("Calc", C5=33.0)),
        "c5_value": _edit("T10_named_range", _set("Calc", C5="=B5*TaxRate*2")),
        "existing_formulas": _edit("T10_named_range", _set("Calc", C2="=B2*0.0825")),
    },
}


def _t08_shrink(wb: Any) -> None:
    ws = wb["Tasks"]
    ws.data_validations.dataValidation[0].sqref = MultiCellRange("B2:B6")
    _t08_cf_range(ws, "C2:C6")


def _t08_cf_range(ws: Any, rng: str) -> None:
    ws.conditional_formatting = ConditionalFormattingList()
    ws.conditional_formatting.add(rng, CellIsRule(operator="greaterThan", formula=["7"],
                                                  fill=PatternFill("solid", fgColor="FFC7CE")))


def _t09_other_sheet(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Sales"]
    other = wb.create_sheet("Chart")
    ch = BarChart()
    ch.add_data(Reference(ws, min_col=3, min_row=1, max_row=11), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=11))
    other.add_chart(ch, "A1")
    wb.save(d / OUT)


def _t04_names(wb: Any) -> None:
    wb["Data"]["A2"] = "Someone else"
    wb["Data"]["B1"] = "Nation"


# (task, checker that must fail, fixture): wrong workbooks reported by the loop-2 QA audit
EXTRA: list[tuple[str, str, Fixture]] = [
    ("T03_margin_column", "margin_formulas", _edit("T03_margin_column", _set("PL", D2="=0.36"))),
    ("T07_fix_div0", "guarded_formulas", _edit("T07_fix_div0", _set("Ratios", C2="=IFERROR(25,0)"))),
    ("T04_formatting", "data_unchanged", _edit("T04_formatting", _t04_names)),
    ("T05_csv_import", "ids_exact", _edit("T05_csv_import", _set("Orders", A3=1))),
    ("T09_bar_chart", "chart_exists", _t09_other_sheet),
    ("T10_named_range", "a5_item", _edit("T10_named_range", _set("Calc", A5="Widget"))),
    ("T08_keep_validation", "data_validation_kept", _edit("T08_keep_validation", _t08_shrink)),
    ("T08_keep_validation", "conditional_format_kept", _edit("T08_keep_validation", _t08_shrink)),
    ("T01_total_row", "data_unchanged", _edit("T01_total_row", _set("Sales", A1=None))),
    # loop-3 QA: corrupted original rows/headers/labels must fail
    ("T08_keep_validation", "fixture_unchanged",
     _edit("T08_keep_validation", _set("Tasks", A2="XXX", B3="Done", C4=99))),
    ("T08_keep_validation", "fixture_unchanged",
     _edit("T08_keep_validation", _set("Tasks", A1=None, B1=None, C1=None))),
    ("T02_preserve_formulas", "fixture_unchanged", _edit("T02_preserve_formulas", _set("Inputs", A2="Junk"))),
    ("T02_preserve_formulas", "fixture_unchanged",
     _edit("T02_preserve_formulas", _set("Model", A2=None, B1="Q1"))),
    ("T02_preserve_formulas", "no_extra_cells", _edit("T02_preserve_formulas", _set("Model", H9="junk"))),
    ("T03_margin_column", "fixture_unchanged", _edit("T03_margin_column", _set("PL", A1="x", B1="y", A2="z"))),
    ("T03_margin_column", "fixture_unchanged", _edit("T03_margin_column", _set("PL", B9=16600, C9=10400))),
    ("T07_fix_div0", "fixture_unchanged", _edit("T07_fix_div0", _set("Ratios", A1=None, C1="foo"))),
    ("T10_named_range", "fixture_unchanged", _edit("T10_named_range", _set("Calc", B2=999, A3="Zzz"))),
    ("T06_sumif_summary", "summary_header", _edit("T06_sumif_summary", _set("Summary", A1=None, B1=None))),
    ("T06_sumif_summary", "fixture_unchanged",
     _edit("T06_sumif_summary", _set("Transactions", A1=None, B1=None))),
    # loop-3 QA (low): constant formulas that merely mention the inputs
    ("T03_margin_column", "margin_formulas", _edit("T03_margin_column", _set("PL", D2="=0.36+0*(B2+C2)"))),
    ("T07_fix_div0", "guarded_formulas", _edit("T07_fix_div0", _set("Ratios", C2="=IFERROR(25+0*A2*B2,0)"))),
    # loop-4 QA: junk cells / extra sheets / extra rows that used to score 1.0
    ("T01_total_row", "no_extra_cells", _edit("T01_total_row", _set("Sales", D2="junk"))),
    ("T01_total_row", "no_extra_cells", _edit("T01_total_row", _set("Sales", E12="=1/0"))),
    ("T01_total_row", "no_extra_sheets", _edit("T01_total_row", _junk_sheet)),
    ("T04_formatting", "no_extra_cells", _edit("T04_formatting", _set("Data", E5="junk"))),
    ("T04_formatting", "no_extra_cells", _edit("T04_formatting", _set("Data", A30="junk", B30="junk"))),
    ("T02_preserve_formulas", "no_extra_sheets", _edit("T02_preserve_formulas", _junk_sheet)),
    ("T06_sumif_summary", "no_extra_cells", _edit("T06_sumif_summary", _set("Summary", D2="junk"))),
    ("T05_csv_import", "no_extra_cells", _edit("T05_csv_import", _set("Orders", F3="junk"))),
    # loop-4 QA: constant formulas on rows other than the first, and a probe-special-casing formula
    ("T03_margin_column", "margin_formulas",
     _edit("T03_margin_column", _set("PL", D3=f"={(6200 - 3900) / 6200!r}+0*(B3+C3)"))),
    ("T03_margin_column", "margin_formulas",
     _edit("T03_margin_column", _set("PL", D2="=IF(B2=1000,0.75,(B2-C2)/B2)"))),
    ("T07_fix_div0", "guarded_formulas", _edit("T07_fix_div0", _set("Ratios", C3="=IFERROR(30+0*A3*B3,0)"))),
]


def fixtures(task: Task) -> dict[str, Fixture]:
    return {"zip_valid": _not_zip, "ooxml_parts": _missing_parts, "openpyxl_loads": _corrupt_xml(task),
            "sheets_present": _rename_first_sheet(task), **SPECIFIC[task.id]}


ALL = {t.id: fixtures(t) for t in TASKS}
