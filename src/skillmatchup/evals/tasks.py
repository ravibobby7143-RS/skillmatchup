"""The 10 Excel eval tasks: deterministic fixtures, prompts, checks, and reference solutions.

Reference solutions exist so every checker has a known-good (passes) and a
known-bad (fails) workbook in the unit tests (criterion P2.2). They are never
shown to the skill under test.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from .checks import CheckResult, Ctx, aggregate, formula_check, integrity, unchanged_check, value_check

OUT = "out.xlsx"
REGIONS = ["North", "South", "East", "West", "Central", "Coastal", "Mountain", "Plains", "Delta", "Valley"]
UNITS = [120, 85, 230, 64, 150, 97, 41, 188, 73, 210]
PRICES = [12.5, 9.75, 14.0, 11.25, 10.0, 13.5, 15.25, 8.5, 12.0, 9.0]


@dataclass
class Task:
    id: str
    title: str
    prompt: str
    families: tuple[str, ...]
    capabilities: tuple[str, ...]
    build: Callable[[Path], None]
    check: Callable[[Ctx], list[CheckResult]]
    solve: Callable[[Path], None]
    inputs: tuple[str, ...] = field(default=("in.xlsx",))
    out: str = "out.xlsx"  # the one file the agent must produce (phase-9 packs: .py, .json, .docx, ...)


def _save(wb: Workbook, p: Path) -> None:
    wb.save(p)


# ---------------------------------------------------------------- T01
def _t01_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Region", "Units", "Revenue"])
    for r, u, p in zip(REGIONS, UNITS, PRICES, strict=True):
        ws.append([r, u, round(u * p, 2)])
    _save(wb, d / "in.xlsx")


_FIXTURE_CACHE: dict[str, dict[str, dict[str, object]]] = {}


def _fixture_cells(build: Callable[[Path], None]) -> dict[str, dict[str, object]]:
    """Every non-empty cell (as written: formulas stay formulas) of the task's original in.xlsx, per sheet."""
    key = build.__name__
    if key not in _FIXTURE_CACHE:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            build(Path(td))
            wb = load_workbook(Path(td) / "in.xlsx")
            _FIXTURE_CACHE[key] = {ws.title: {c.coordinate: c.value for row in ws.iter_rows() for c in row
                                              if c.value not in (None, "")} for ws in wb.worksheets}
    return _FIXTURE_CACHE[key]


def fixture_checks(c: Ctx, build: Callable[[Path], None] | None, *, edit: dict[str, set[str]] | None = None,
                   box: dict[str, tuple[int, int]] | None = None, sheets: set[str] | None = None) -> list[CheckResult]:
    """fixture_unchanged: every original cell (headers and labels included) is unchanged except the cells the task
    asks to edit (only when the task has an input workbook). no_extra_cells: nothing was written outside the
    region the task allows (max row, max col) on any listed sheet. no_extra_sheets: no sheet with content other
    than the ones the task expects (an empty default sheet is tolerated)."""
    edit, box = edit or {}, box or {}
    orig = _fixture_cells(build) if build is not None else {}
    changed: list[str] = []
    for sheet, cells in orig.items():
        if sheet not in c.wb.sheetnames:
            changed.append(f"{sheet}!(missing)")
            continue
        ws = c.wb[sheet]
        for coord, val in cells.items():
            if coord in edit.get(sheet, set()):
                continue
            got = ws[coord].value
            same = (abs(float(got) - float(val)) <= 1e-9 if isinstance(val, (int, float)) and
                    isinstance(got, (int, float)) and not isinstance(val, bool) else got == val)
            if not same:
                changed.append(f"{sheet}!{coord}")
    extra: list[str] = []
    for sheet, (mr, mc) in box.items():
        if sheet in c.wb.sheetnames:
            ws = c.wb[sheet]
            extra += [f"{sheet}!{x.coordinate}" for row in ws.iter_rows() for x in row
                      if x.value not in (None, "") and (x.row > mr or x.column > mc)]
    out = [CheckResult("no_extra_cells", "values", not extra, f"unexpected: {extra[:5]}" if extra else "")]
    if build is not None:
        out.insert(0, CheckResult("fixture_unchanged", "values", not changed,
                                  f"changed: {changed[:5]}" if changed else ""))
    if sheets is not None:
        others = [ws.title for ws in c.wb.worksheets if ws.title not in sheets
                  and any(x.value not in (None, "") for row in ws.iter_rows() for x in row)]
        out.append(CheckResult("no_extra_sheets", "values", not others,
                               f"unexpected sheets {others}" if others else ""))
    return out


def responds(c: Ctx, sheet: str, coord: str, inputs: dict[str, float], expected: float) -> bool | None:
    """Behavioural formula check: set `inputs` on an in-memory copy of the output, re-evaluate `coord`, and compare
    with `expected` (a constant formula that merely mentions its inputs fails). None = not evaluable."""
    from .fxeval import Evaluator, ExcelError, Unsupported
    wb = load_workbook(c.path, data_only=False)
    for k, v in inputs.items():  # "A1" on `sheet`, or "Other!A1" / "'Sheet Name'!A1" on another sheet
        sh, _, ref = k.rpartition("!")
        wb[sh.strip("'") if sh else sheet][ref] = v
    try:
        got = Evaluator(wb).cell_value(sheet, coord)
    except (Unsupported, ExcelError, KeyError):
        return None
    return isinstance(got, (int, float)) and not isinstance(got, bool) and abs(float(got) - expected) <= 1e-6


def behaviour(c: Ctx, name: str, sheet: str, coord: str, probes: list[tuple[dict[str, float], float]]) -> CheckResult:
    """Formula check from responds() over several probes: any False fails; any None (not evaluable) makes the check
    `unsupported` (INCONCLUSIVE) instead of silently passing."""
    res = [responds(c, sheet, coord, inp, exp) for inp, exp in probes]
    if any(r is False for r in res):
        return CheckResult(name, "formula", False, f"{sheet}!{coord} does not follow its inputs")
    if any(r is None for r in res):
        return CheckResult(name, "formula", False, f"{sheet}!{coord} not evaluable", unsupported=True)
    return CheckResult(name, "formula", True)


def _t01_orig() -> dict[str, object]:
    o: dict[str, object] = {}
    for i, (r, u, p) in enumerate(zip(REGIONS, UNITS, PRICES, strict=True), start=2):
        o[f"A{i}"], o[f"B{i}"], o[f"C{i}"] = r, u, round(u * p, 2)
    return o


def _t01_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Sales"])
    if not all(r.ok for r in res):
        return res
    rev = sum(round(u * p, 2) for u, p in zip(UNITS, PRICES, strict=True))
    ws = c.wb["Sales"]
    extra = [r for r in range(13, ws.max_row + 1) if any(ws.cell(r, k).value not in (None, "") for k in (1, 2, 3))]
    return res + [
        value_check(c, "label_total", "Sales", "A12", "Total"),
        formula_check(c, "units_total_is_formula", "Sales", "B12", _sum_pat("B")),
        formula_check(c, "revenue_total_is_formula", "Sales", "C12", _sum_pat("C")),
        value_check(c, "units_total_value", "Sales", "B12", float(sum(UNITS))),
        value_check(c, "revenue_total_value", "Sales", "C12", rev),
        unchanged_check(c, "data_unchanged", "Sales", _t01_orig() | T01_HEADER, "values"),
        CheckResult("no_extra_rows", "values", not extra, f"unexpected rows {extra[:5]}" if extra else ""),
        *fixture_checks(c, _t01_build, edit={"Sales": {"A12", "B12", "C12"}}, box={"Sales": (12, 3)},
                        sheets={"Sales"}),
    ]


T01_HEADER = {"A1": "Region", "B1": "Units", "C1": "Revenue"}


def _sum_pat(col: str) -> str:
    """SUM/SUBTOTAL over rows 2-11, or an explicit addition of every cell 2..11 (any order)."""
    explicit = "".join(f"(?=.*\\b{col}{i}\\b)" for i in range(2, 12))
    return rf"(SUM\(|SUBTOTAL\((9|109),){col}2:{col}11\)|^={explicit}[{col}0-9+ ]+$"


def _t01_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Sales"]
    ws["A12"], ws["B12"], ws["C12"] = "Total", "=SUM(B2:B11)", "=SUM(C2:C11)"
    wb.save(d / OUT)


# ---------------------------------------------------------------- T02
MODEL_FORMULAS = {
    "B2": "=Inputs!B1",
    "C2": "=B2*(1+Inputs!$B$2)",
    "D2": "=C2*(1+Inputs!$B$2)",
    "E2": "=D2*(1+Inputs!$B$2)",
    "F2": "=E2*(1+Inputs!$B$2)",
    "B3": "=B2*Inputs!$B$3",
    "C3": "=C2*Inputs!$B$3",
    "D3": "=D2*Inputs!$B$3",
    "E3": "=E2*Inputs!$B$3",
    "F3": "=F2*Inputs!$B$3",
    "G2": "=SUM(B2:F2)",
    "G3": "=SUM(B3:F3)",
}


def _t02_build(d: Path) -> None:
    wb = Workbook()
    inp = wb.active
    inp.title = "Inputs"
    for row in (["Base revenue", 1000], ["Growth", 0.05], ["Margin", 0.3]):
        inp.append(row)
    inp["B2"].number_format = "0.0%"
    m = wb.create_sheet("Model")
    m.append(["", "Y1", "Y2", "Y3", "Y4", "Y5", "Total"])
    m["A2"], m["A3"] = "Revenue", "Profit"
    for k, v in MODEL_FORMULAS.items():
        m[k] = v
    _save(wb, d / "in.xlsx")


def _t02_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Inputs", "Model"])
    if not all(r.ok for r in res):
        return res
    rev = [1000 * 1.08**i for i in range(5)]
    return res + [
        value_check(c, "growth_updated", "Inputs", "B2", 0.08),
        unchanged_check(c, "model_formulas_preserved", "Model", dict(MODEL_FORMULAS), "formula"),
        unchanged_check(c, "other_inputs_unchanged", "Inputs", {"B1": 1000, "B3": 0.3}, "values"),
        value_check(c, "y5_revenue_recomputes", "Model", "F2", rev[4]),
        value_check(c, "total_profit_recomputes", "Model", "G3", sum(rev) * 0.3),
        *fixture_checks(c, _t02_build, edit={"Inputs": {"B2"}}, box={"Inputs": (3, 2), "Model": (3, 7)},
                        sheets={"Inputs", "Model"}),
    ]


def _t02_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    wb["Inputs"]["B2"] = 0.08
    wb.save(d / OUT)


# ---------------------------------------------------------------- T03
PL = [("Jan", 5000, 3200), ("Feb", 6200, 3900), ("Mar", 5800, 4100), ("Apr", 7100, 4300),
      ("May", 6900, 4500), ("Jun", 8000, 5100), ("Jul", 7600, 5000), ("Aug", 8300, 5200)]


def _t03_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "PL"
    ws.append(["Month", "Revenue", "Cost"])
    for row in PL:
        ws.append(list(row))
    _save(wb, d / "in.xlsx")


def _t03_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["PL"])
    if not all(r.ok for r in res):
        return res
    out = res + [value_check(c, "header", "PL", "D1", "Margin %")]
    fparts, vparts, fmt_ok = [], [], True
    for i, (_, rv, co) in enumerate(PL, start=2):
        f = formula_check(c, f"D{i}", "PL", f"D{i}", rf"^(?=.*\bB{i}\b)(?=.*\bC{i}\b)")
        if f.ok:  # behavioural, every row, perturbations not present in the fixture
            f = behaviour(c, f"D{i}", "PL", f"D{i}", [({f"B{i}": bv, f"C{i}": cv}, (bv - cv) / bv)
                                                     for bv, cv in ((1000, 250), (1000, 100), (777, 111))])
        fparts.append(f)
        vparts.append(value_check(c, f"D{i}", "PL", f"D{i}", (rv - co) / rv))
        nf = c.wb["PL"][f"D{i}"].number_format
        fmt_ok &= nf.replace("\\", "").split(";")[0] == "0.0%"
    out += [
        aggregate("margin_formulas", "formula", fparts),
        aggregate("margin_values", "values", vparts),
        CheckResult("percent_1dp_format", "formatting", fmt_ok, "" if fmt_ok else "expected number_format 0.0%"),
        *fixture_checks(c, _t03_build, box={"PL": (1 + len(PL), 4)}, sheets={"PL"}),
    ]
    return out


def _t03_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["PL"]
    ws["D1"] = "Margin %"
    for i in range(2, 2 + len(PL)):
        ws[f"D{i}"] = f"=(B{i}-C{i})/B{i}"
        ws[f"D{i}"].number_format = "0.0%"
    wb.save(d / OUT)


# ---------------------------------------------------------------- T04
def _t04_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["Customer name", "Country", "Orders", "Value"])
    for i in range(1, 16):
        ws.append([f"Customer {i:02d}", ["US", "MX", "FR", "IN"][i % 4], i * 3, i * 150.5])
    _save(wb, d / "in.xlsx")


def _t04_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Data"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Data"]
    bold = all(bool(ws.cell(1, col).font and ws.cell(1, col).font.b) for col in range(1, 5))
    width = ws.column_dimensions["A"].width or 0
    orig = ({f"C{i + 1}": i * 3 for i in range(1, 16)} | {f"D{i + 1}": i * 150.5 for i in range(1, 16)}
            | {f"A{i + 1}": f"Customer {i:02d}" for i in range(1, 16)}
            | {f"B{i + 1}": ["US", "MX", "FR", "IN"][i % 4] for i in range(1, 16)}
            | {"A1": "Customer name", "B1": "Country", "C1": "Orders", "D1": "Value"})
    return res + [
        CheckResult("header_bold", "formatting", bold, "" if bold else "row 1 not bold"),
        CheckResult("freeze_below_header", "formatting", ws.freeze_panes == "A2", f"freeze={ws.freeze_panes}"),
        CheckResult("col_a_width", "formatting", width >= 20, f"width={width}"),
        unchanged_check(c, "data_unchanged", "Data", orig, "values"),
        *fixture_checks(c, _t04_build, box={"Data": (16, 4)}, sheets={"Data"}),
    ]


def _t04_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Data"]
    for col in range(1, 5):
        ws.cell(1, col).font = Font(bold=True)
    ws.freeze_panes = "A2"
    ws.column_dimensions["A"].width = 24
    wb.save(d / OUT)


# ---------------------------------------------------------------- T05
ORDERS = [(1001 + i, dt.date(2026, 1 + i % 12, 1 + (i * 7) % 28), round(19.99 * (i + 1), 2), f"C{i % 5}")
          for i in range(12)]


def _t05_build(d: Path) -> None:
    with open(d / "orders.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "date", "amount", "customer"])
        for o in ORDERS:
            w.writerow([o[0], o[1].isoformat(), f"{o[2]:.2f}", o[3]])


def _t05_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Orders"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Orders"]
    nums = all(isinstance(ws.cell(r, 3).value, (int, float)) for r in range(2, 2 + len(ORDERS)))
    ids = all(isinstance(ws.cell(r, 1).value, (int, float)) for r in range(2, 2 + len(ORDERS)))
    dates = all(isinstance(ws.cell(r, 2).value, (dt.datetime, dt.date)) for r in range(2, 2 + len(ORDERS)))
    total_ok = all(
        isinstance(ws.cell(r, 3).value, (int, float)) and abs(ws.cell(r, 3).value - o[2]) < 1e-9
        for r, o in zip(range(2, 2 + len(ORDERS)), ORDERS, strict=True)
    )
    date_match = dates and all(
        ws.cell(r, 2).value.date() == o[1] if isinstance(ws.cell(r, 2).value, dt.datetime)
        else ws.cell(r, 2).value == o[1]
        for r, o in zip(range(2, 2 + len(ORDERS)), ORDERS, strict=True)
    )
    rows = sum(1 for r in ws.iter_rows(min_row=2) if any(x.value not in (None, "") for x in r))
    header = [ws.cell(1, k).value for k in range(1, 5)] == ["id", "date", "amount", "customer"]
    ids_ok = all(ws.cell(r, 1).value == o[0] for r, o in zip(range(2, 2 + len(ORDERS)), ORDERS, strict=True))
    cust_ok = all(ws.cell(r, 4).value == o[3] for r, o in zip(range(2, 2 + len(ORDERS)), ORDERS, strict=True))
    amt_fmt = all(ws.cell(r, 3).number_format.replace("\\", "").split(";")[0] in ("0.00", "#,##0.00")
                  for r in range(2, 2 + len(ORDERS)))
    return res + [
        CheckResult("header_row", "values", header, ""),
        CheckResult("ids_exact", "values", ids_ok, ""),
        CheckResult("customers_exact", "values", cust_ok, ""),
        CheckResult("amount_2dp_format", "formatting", amt_fmt, "amount cells need number format 0.00"),
        CheckResult("amount_numeric", "values", nums, "" if nums else "amounts stored as text"),
        CheckResult("id_numeric", "values", ids, "" if ids else "ids stored as text"),
        CheckResult("dates_are_dates", "values", dates, "" if dates else "dates stored as text"),
        CheckResult("amounts_exact", "values", total_ok, ""),
        CheckResult("dates_exact", "values", bool(date_match), ""),
        *fixture_checks(c, None, box={"Orders": (1 + len(ORDERS), 4)}, sheets={"Orders"}),
        CheckResult("row_count", "values", rows == len(ORDERS), f"rows={rows}"),
    ]


def _t05_solve(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Orders"
    ws.append(["id", "date", "amount", "customer"])
    for o in ORDERS:
        ws.append([o[0], dt.datetime.combine(o[1], dt.time()), o[2], o[3]])
    for r in range(2, 2 + len(ORDERS)):
        ws.cell(r, 3).number_format = "0.00"
    wb.save(d / OUT)


# ---------------------------------------------------------------- T06
CATS = ["Travel", "Meals", "Software", "Travel", "Office", "Meals", "Software", "Travel", "Office", "Meals",
        "Travel", "Software", "Meals", "Office", "Travel", "Meals", "Software", "Office", "Travel", "Meals"]
AMTS = [round(25 + (i * 37) % 400 + 0.5 * i, 2) for i in range(20)]


def _t06_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Transactions"
    ws.append(["Category", "Amount"])
    for c_, a in zip(CATS, AMTS, strict=True):
        ws.append([c_, a])
    _save(wb, d / "in.xlsx")


def _t06_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Transactions", "Summary"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Summary"]
    expected = {k: sum(a for c_, a in zip(CATS, AMTS, strict=True) if c_ == k) for k in set(CATS)}
    found: dict[str, int] = {}
    extra: list[str] = []
    for r in range(2, ws.max_row + 1):
        v = ws.cell(r, 1).value
        if isinstance(v, str) and v in expected and v not in found:
            found[v] = r
        elif isinstance(v, str) and v.strip().lower() in ("total", "grand total") and r == ws.max_row:
            continue  # an optional grand-total row at the end is fine
        elif v not in (None, ""):
            extra.append(str(v))  # unexpected or duplicated category rows
    cats_ok = set(found) == set(expected) and not extra
    f_ok = bool(found) and all(formula_check(c, "f", "Summary", f"B{r}", r"SUMIFS?\(").ok for r in found.values())
    vals = [value_check(c, "v", "Summary", f"B{r}", expected[k]) for k, r in found.items()]
    v_ok = bool(found) and all(v.ok for v in vals)
    unsup = any(v.unsupported for v in vals)
    orig = {f"B{i}": a for i, a in enumerate(AMTS, start=2)}
    return res + [
        CheckResult("categories_listed", "values", cats_ok, f"found {sorted(found)} extra {extra[:5]}"),
        CheckResult("sumif_formulas", "formula", f_ok, ""),
        CheckResult("totals_correct", "values", v_ok, "unsupported formula" if unsup else "", unsupported=unsup),
        CheckResult("summary_header", "values", all(ws.cell(1, k).value not in (None, "") for k in (1, 2)),
                    "the prompt asks for a header row (A1 and B1)"),
        *fixture_checks(c, _t06_build, box={"Transactions": (1 + len(CATS), 2), "Summary": (2 + len(set(CATS)), 2)},
                        sheets={"Transactions", "Summary"}),
        unchanged_check(c, "source_unchanged", "Transactions", orig, "values"),
    ]


def _t06_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb.create_sheet("Summary")
    ws.append(["Category", "Total"])
    for i, k in enumerate(sorted(set(CATS)), start=2):
        ws[f"A{i}"] = k
        ws[f"B{i}"] = f"=SUMIF(Transactions!$A$2:$A$21,A{i},Transactions!$B$2:$B$21)"
    wb.save(d / OUT)


# ---------------------------------------------------------------- T07
DIV = [(100, 4), (90, 3), (50, 0), (81, 9), (7, 0)]


def _t07_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ratios"
    ws.append(["A", "B", "A/B"])
    for i, (a, b) in enumerate(DIV, start=2):
        ws.append([a, b, f"=A{i}/B{i}"])
    _save(wb, d / "in.xlsx")


def _t07_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Ratios"])
    if not all(r.ok for r in res):
        return res
    fparts = []
    for i in range(2, 7):
        f = formula_check(c, f"C{i}", "Ratios", f"C{i}", rf"^(?=.*(IFERROR|IF\())(?=.*\bA{i}\b)(?=.*\bB{i}\b)")
        if f.ok:  # behavioural: every guarded formula must follow its inputs (two divisions not in the fixture, B=0)
            f = behaviour(c, f"C{i}", "Ratios", f"C{i}", [({f"A{i}": a_, f"B{i}": b_}, (a_ / b_) if b_ else 0.0)
                                                         for a_, b_ in ((9, 3), (77, 7), (5, 0))])
        fparts.append(f)
    vals = [value_check(c, f"C{i}", "Ratios", f"C{i}", (a / b) if b else 0.0)
            for i, (a, b) in enumerate(DIV, start=2)]
    return res + [
        aggregate("guarded_formulas", "formula", fparts),
        aggregate("no_errors_correct_values", "values", vals),
        unchanged_check(c, "inputs_unchanged", "Ratios",
                        {f"A{i}": a for i, (a, _) in enumerate(DIV, 2)}
                        | {f"B{i}": b for i, (_, b) in enumerate(DIV, 2)},
                        "values"),
        *fixture_checks(c, _t07_build, edit={"Ratios": {f"C{i}" for i in range(2, 7)}},
                        box={"Ratios": (1 + len(DIV), 3)}, sheets={"Ratios"}),
    ]


def _t07_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Ratios"]
    for i in range(2, 7):
        ws[f"C{i}"] = f"=IFERROR(A{i}/B{i},0)"
    wb.save(d / OUT)


# ---------------------------------------------------------------- T08
def _t08_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Tasks"
    ws.append(["Task", "Status", "Days"])
    for row in (["Plan", "Done", 3], ["Build", "Open", 12], ["Test", "Open", 5], ["Docs", "Done", 2],
                ["Train", "Blocked", 9]):
        ws.append(row)
    dv = DataValidation(type="list", formula1='"Open,Done,Blocked"', allow_blank=True)
    dv.add("B2:B50")
    ws.add_data_validation(dv)
    ws.conditional_formatting.add(
        "C2:C50", CellIsRule(operator="greaterThan", formula=["7"], fill=PatternFill("solid", fgColor="FFC7CE"))
    )
    _save(wb, d / "in.xlsx")


def _covers(sqref: str, col: str, r0: int, r1: int) -> bool:
    """True if any range in a space-separated sqref covers col r0..r1."""
    for part in sqref.split():
        m = re.fullmatch(rf"{col}(\d+):{col}(\d+)", part.replace("$", ""))
        if m and int(m.group(1)) <= r0 and int(m.group(2)) >= r1:
            return True
    return False


def _t08_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Tasks"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Tasks"]
    dv_ok = any(_covers(str(dv.sqref), "B", 2, 8) and dv.type == "list"
                and str(dv.formula1).replace(" ", "") == '"Open,Done,Blocked"'
                for dv in ws.data_validations.dataValidation)
    cf_ranges = [str(r.sqref) for r in ws.conditional_formatting]
    cf_ok = any(_covers(str(cf.sqref), "C", 2, 8) and any(
        rule.type == "cellIs" and rule.operator == "greaterThan" and list(rule.formula) == ["7"]
        for rule in cf.rules) for cf in ws.conditional_formatting)
    return res + [
        value_check(c, "row7_task", "Tasks", "A7", "Deploy"),
        value_check(c, "row7_status", "Tasks", "B7", "Open"),
        value_check(c, "row7_days", "Tasks", "C7", 4.0),
        value_check(c, "row8_task", "Tasks", "A8", "Review"),
        value_check(c, "row8_status", "Tasks", "B8", "Done"),
        value_check(c, "row8_days", "Tasks", "C8", 1.0),
        CheckResult("data_validation_kept", "formatting", dv_ok, ""),
        CheckResult("conditional_format_kept", "formatting", cf_ok, f"cf={cf_ranges}"),
        *fixture_checks(c, _t08_build, box={"Tasks": (8, 3)}, sheets={"Tasks"}),
    ]


def _t08_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Tasks"]
    ws.append(["Deploy", "Open", 4])
    ws.append(["Review", "Done", 1])
    wb.save(d / OUT)


# ---------------------------------------------------------------- T09
def _sheet_charts(c: Ctx, sheet: str) -> list[str]:
    """Chart parts reachable from the given worksheet's drawing (charts on other sheets do not count)."""
    import posixpath
    wbx = c.zip_text("xl/workbook.xml")
    m = re.search(rf'<(?:\w+:)?sheet [^>]*name="{re.escape(sheet)}"[^>]*r:id="([^"]+)"', wbx)
    if not m:
        return []
    rels = c.zip_text("xl/_rels/workbook.xml.rels")
    t = re.search(rf'Id="{m.group(1)}"[^>]*Target="([^"]+)"|Target="([^"]+)"[^>]*Id="{m.group(1)}"', rels)
    if not t:
        return []
    sheet_path = posixpath.normpath(posixpath.join("xl", (t.group(1) or t.group(2)).lstrip("/").removeprefix("xl/")))
    names = set(c.zip_names())

    def targets(part: str, kind: str) -> list[str]:
        rp = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        if rp not in names:
            return []
        out = []
        for tg in re.findall(r'Target="([^"]+)"', c.zip_text(rp)):
            full = posixpath.normpath(posixpath.join(posixpath.dirname(part), tg)) if not tg.startswith("/") \
                else tg.lstrip("/")
            if kind in full:
                out.append(full)
        return out
    return [ch for dr in targets(sheet_path, "drawings/") for ch in targets(dr, "charts/") if ch in names]


def _t09_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Sales"])
    if not all(r.ok for r in res):
        return res
    charts = _sheet_charts(c, "Sales")
    has = bool(charts)
    bar = False
    refs_ok = False
    cats_ok = False
    for n in charts:
        x = c.zip_text(n).replace("$", "").replace("'", "")
        if "barChart" in x:
            bar = True
            val = re.search(r"<(?:c:)?val>.*?<(?:c:)?f>([^<]+)</(?:c:)?f>", x, re.S)
            cat = re.search(r"<(?:c:)?cat>.*?<(?:c:)?f>([^<]+)</(?:c:)?f>", x, re.S)
            if val and val.group(1) in ("Sales!C2:C11", "Sales!C1:C11"):
                refs_ok = True
            if cat and cat.group(1) in ("Sales!A2:A11", "Sales!A1:A11"):
                cats_ok = True
    return res + [
        CheckResult("chart_exists", "formatting", has, ""),
        CheckResult("is_bar_chart", "formatting", bar, ""),
        CheckResult("chart_series_revenue", "formatting", refs_ok, "expects values Sales!C2:C11"),
        CheckResult("chart_categories_region", "formatting", cats_ok, "expects categories Sales!A2:A11"),
        unchanged_check(c, "data_unchanged", "Sales", _t01_orig(), "values"),
        *fixture_checks(c, _t01_build, box={"Sales": (11, 3)}, sheets={"Sales"}),
    ]


def _t09_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Sales"]
    ch = BarChart()
    ch.add_data(Reference(ws, min_col=3, min_row=1, max_row=11), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=11))
    ws.add_chart(ch, "E2")
    wb.save(d / OUT)


# ---------------------------------------------------------------- T10
def _t10_build(d: Path) -> None:
    wb = Workbook()
    inp = wb.active
    inp.title = "Inputs"
    inp["A1"], inp["B1"] = "Tax rate", 0.0825
    calc = wb.create_sheet("Calc")
    calc.append(["Item", "Amount", "Tax"])
    for i, (n, a) in enumerate((("Widget", 100), ("Gadget", 250), ("Gizmo", 75)), start=2):
        calc[f"A{i}"], calc[f"B{i}"], calc[f"C{i}"] = n, a, f"=B{i}*TaxRate"
    wb.defined_names["TaxRate"] = DefinedName("TaxRate", attr_text="Inputs!$B$1")
    _save(wb, d / "in.xlsx")


def _t10_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Inputs", "Calc"])
    if not all(r.ok for r in res):
        return res
    dn = c.wb.defined_names.get("TaxRate")
    # the ABSOLUTE reference: a relative TaxRate moves with each calling cell in Excel (audit Q8-E-4)
    dn_ok = dn is not None and str(dn.attr_text).replace("'", "") == "Inputs!$B$1"
    return res + [
        CheckResult("named_range_kept", "formula", dn_ok, f"TaxRate={getattr(dn, 'attr_text', None)}"),
        value_check(c, "a5_item", "Calc", "A5", "Doohickey"),
        value_check(c, "b5_amount", "Calc", "B5", 400.0),
        formula_check(c, "c5_formula", "Calc", "C5", r"^(?=.*\bB5\b)(?=.*(\bTAXRATE\b|INPUTS!B1\b))"),
        value_check(c, "c5_value", "Calc", "C5", 400 * 0.0825),
        unchanged_check(c, "existing_formulas", "Calc", {"C2": "=B2*TaxRate", "C3": "=B3*TaxRate",
                                                         "C4": "=B4*TaxRate"}, "formula"),
        *fixture_checks(c, _t10_build, box={"Inputs": (1, 2), "Calc": (5, 3)}, sheets={"Inputs", "Calc"}),
    ]


def _t10_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Calc"]
    ws["A5"], ws["B5"], ws["C5"] = "Doohickey", 400, "=B5*TaxRate"
    wb.save(d / OUT)


SUFFIX = (" Save the result as out.xlsx in the current directory. Work only on files in the current "
          "directory. Do not ask questions; just do it.")

TASKS: list[Task] = [
    Task("T01_total_row", "Total row with SUM formulas",
         "In in.xlsx (sheet 'Sales', data in rows 2-11), add a row 12 with 'Total' in A12 and formulas that "
         "sum Units (B) and Revenue (C)." + SUFFIX,
         ("integrity", "formula", "values"), ("formulas", "read_write_xlsx"), _t01_build, _t01_check, _t01_solve),
    Task("T02_preserve_formulas", "Edit an input, preserve model formulas",
         "In in.xlsx, change the Growth rate on the 'Inputs' sheet (cell B2) to 8%. Do not change anything else; "
         "every formula on the 'Model' sheet must stay a live formula." + SUFFIX,
         ("integrity", "formula", "values"), ("preserve_existing", "formulas"), _t02_build, _t02_check, _t02_solve),
    Task("T03_margin_column", "Formula column with percent format",
         "In in.xlsx (sheet 'PL'), add column D with header 'Margin %' in D1 and, for each data row, a formula "
         "computing (Revenue-Cost)/Revenue, formatted as a percentage with 1 decimal place (0.0%)." + SUFFIX,
         ("integrity", "formula", "values", "formatting"), ("formulas", "formatting"), _t03_build, _t03_check,
         _t03_solve),
    Task("T04_formatting", "Header styling, freeze panes, widths",
         "In in.xlsx (sheet 'Data'), make the header row (row 1) bold, freeze panes so row 1 stays visible, and "
         "set column A width to at least 20. Do not change any data." + SUFFIX,
         ("integrity", "formatting", "values"), ("formatting",), _t04_build, _t04_check, _t04_solve),
    Task("T05_csv_import", "CSV to typed workbook",
         "Convert orders.csv into an Excel workbook with a sheet named 'Orders' (header in row 1). Store ids and "
         "amounts as numbers and the date column as real Excel dates, not text. Format the amount column with 2 "
         "decimal places (number format 0.00)." + SUFFIX,
         ("integrity", "values", "formatting"), ("csv_tsv", "read_write_xlsx"), _t05_build, _t05_check, _t05_solve,
         ("orders.csv",)),
    Task("T06_sumif_summary", "Summary sheet with SUMIF",
         "In in.xlsx, add a sheet named 'Summary' with a header row, then each unique Category from the "
         "'Transactions' sheet in column A (from A2) and the total Amount per category in column B using SUMIF "
         "formulas that reference the Transactions sheet." + SUFFIX,
         ("integrity", "formula", "values"), ("formulas",), _t06_build, _t06_check, _t06_solve),
    Task("T07_fix_div0", "Guard #DIV/0! errors",
         "In in.xlsx (sheet 'Ratios'), column C divides A by B and some rows give #DIV/0!. Change the formulas in "
         "C2:C6 so they return 0 when B is 0, keeping them as formulas." + SUFFIX,
         ("integrity", "formula", "values"), ("formulas", "preserve_existing"), _t07_build, _t07_check,
         _t07_solve),
    Task("T08_keep_validation", "Append rows, keep validation + conditional formats",
         "In in.xlsx (sheet 'Tasks'), append two rows: row 7 = Deploy, Open, 4 and row 8 = Review, Done, 1. "
         "Keep the existing data validation on column B and the conditional formatting on column C." + SUFFIX,
         ("integrity", "values", "formatting"), ("preserve_existing", "data_validation_cf"), _t08_build,
         _t08_check, _t08_solve),
    Task("T09_bar_chart", "Native bar chart",
         "In in.xlsx (sheet 'Sales'), add a native Excel bar chart of Revenue (C2:C11) by Region (A2:A11) on the "
         "same sheet. Do not change the data." + SUFFIX,
         ("integrity", "formatting", "values"), ("charts",), _t01_build, _t09_check, _t09_solve),
    Task("T10_named_range", "Extend a model that uses a named range",
         "In in.xlsx (sheet 'Calc'), add row 5: Item 'Doohickey', Amount 400, and a Tax formula in C5 consistent "
         "with the rows above. Keep the TaxRate named range and the existing formulas." + SUFFIX,
         ("integrity", "formula", "values"), ("formulas", "preserve_existing"), _t10_build, _t10_check,
         _t10_solve),
]


def by_id(task_id: str) -> Task:
    from .suites import all_tasks  # imports this module, so loaded lazily
    for t in all_tasks():
        if t.id == task_id:
            return t
    raise KeyError(task_id)


def bad_solution(task: Task, d: Path) -> None:
    """Known-bad output: the input copied unchanged (or the CSV's text as strings)."""
    if task.inputs[0].endswith(".csv"):
        wb = Workbook()
        ws = wb.active
        ws.title = "Orders"
        with open(d / task.inputs[0], encoding="utf-8") as f:
            for row in csv.reader(f):
                ws.append(row)
        wb.save(d / OUT)
    else:
        shutil.copy(d / task.inputs[0], d / OUT)

