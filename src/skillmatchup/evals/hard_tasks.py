"""Phase-6 hard Excel suite (ACCEPTANCE P6.7): tasks built to SEPARATE skills, not to be passed by any competent one.

Each task targets a failure mode that a plausible-but-naive approach hits deterministically:

- H01 inserting rows with openpyxl does not rewrite formulas (stale SUM range and cross-sheet refs);
- H02 a CSV "convert numbers" pass strips leading zeros and turns `1E05` into 100000;
- H03 summing two quarters whose regions are in a different order (positional formulas are wrong) on sheets
  whose names need quoting;
- H04 appending rows does not extend a defined name, a list validation or a conditional-format range;
- H05 ambiguous slash dates must be read month-first (US) and converted to real dates, with a formula column;
- H06 rebuilding a styled sheet from values (the pandas round-trip) loses merges, fills, number formats, widths,
  freeze panes and formulas.

Every task has a reference solution scoring 1.0 and a NAIVE solution scoring < 1.0 (tests/test_hard_tasks.py);
the naive solutions document the separating failure and are never shown to the skill under test.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
from collections.abc import Callable
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from .checks import CheckResult, Ctx, aggregate, formula_check, integrity
from .tasks import OUT, SUFFIX, Task, behaviour, fixture_checks


def _fmt_core(fmt: str | None) -> str:
    """Number format as displayed: first section, lower-case, no escapes, locale tag or `_x` padding (Excel's
    own `yyyy-mm-dd;@`, `[$-409]yyyy-mm-dd`, `0.00_);(0.00)` and `YYYY-MM-DD` are the same display)."""
    import re
    f = (fmt or "").split(";")[0]
    f = re.sub(r"\[\$([^\]-]*)-[0-9A-Za-z-]+\]", r"\1", f)  # [$-409] / [$-en-US] / [$$-409] currency tags
    # only a quoted/escaped currency symbol or date separator is display-neutral; any other quoted or escaped
    # text is a literal and must stay (QA loop-6 QA3-2: '"0.00"' shows the text 0.00, not a number)
    f = re.sub(r'"([$\u20ac\u00a3/ -])"', r"\1", f)
    f = re.sub(r"\\([$\u20ac\u00a3/ -])", r"\1", f)
    return re.sub(r"_.", "", f).strip().lower()


def _shown(c: Ctx, sheet: str, coords: list[str]) -> tuple[list[object], bool]:
    """What each cell SHOWS: a literal as stored, a formula as evaluated (a live `='Q1 Sales'!A2` that shows
    'North' is as correct as typing North - phase-7 live run). Second value: True if any formula could not be
    evaluated (the check is then unsupported, never wrong)."""
    from .checks import is_formula
    from .fxeval import ExcelError, Unsupported
    out: list[object] = []
    uns = False
    for k in coords:
        v = c.wb[sheet][k].value
        if is_formula(v):
            try:
                v = c.value(sheet, k)
            except Unsupported:
                uns, v = True, None
            except (ExcelError, KeyError) as e:
                v = e
        out.append(v)
    return out, uns


def _shown_check(name: str, family: str, ok: bool, unsupported: bool, detail: str) -> CheckResult:
    if unsupported and not ok:
        return CheckResult(name, family, False, f"not evaluable: {detail}"[:200], unsupported=True)
    return CheckResult(name, family, ok, "" if ok else detail[:200])


_FIXTURE_WB: dict[str, object] = {}


def _fixture_wb(build: Callable[[Path], None]) -> object:
    """The task's original in.xlsx loaded with openpyxl (cached): for comparing styling/widths with the output."""
    if build.__name__ not in _FIXTURE_WB:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            build(Path(td))
            _FIXTURE_WB[build.__name__] = load_workbook(Path(td) / "in.xlsx")
    return _FIXTURE_WB[build.__name__]


# ---------------------------------------------------------------- H01 insert rows, keep references
LEDGER = [("Rent", 2400.0), ("Payroll", 18250.0), ("Software", 640.0), ("Travel", 1210.5), ("Office", 315.25),
          ("Marketing", 2875.0), ("Training", 950.0), ("Utilities", 488.75), ("Legal", 1500.0), ("Bank fees", 42.6)]
NEW = [("Freight", 125.5), ("Insurance", 80.25)]


def _h01_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ledger"
    ws.append(["Item", "Amount"])
    for it in LEDGER:
        ws.append(list(it))
    ws["A12"], ws["B12"] = "Total", "=SUM(B2:B11)"
    rp = wb.create_sheet("Report")
    rp["A1"], rp["B1"] = "Total spend", "=Ledger!B12"
    rp["A2"], rp["B2"] = "Utilities", "=Ledger!B9"
    rp["A3"], rp["B3"] = "Utilities share", "=B2/B1"
    wb.save(d / "in.xlsx")


def _h01_expected_rows() -> list[tuple[str, float]]:
    return LEDGER[:4] + NEW + LEDGER[4:]


def _h01_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Ledger", "Report"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Ledger"]
    rows = _h01_expected_rows()
    got = [(ws.cell(r, 1).value, ws.cell(r, 2).value) for r in range(2, 14)]
    new_ok = got[4:6] == NEW
    kept = all(g[0] == e[0] and isinstance(g[1], (int, float)) and abs(g[1] - e[1]) < 1e-9
               for g, e in zip(got, rows, strict=True))
    total = sum(v for _, v in rows)
    util = 488.75
    return res + [
        CheckResult("new_rows_at_6_7", "values", new_ok, f"rows 6-7 are {got[4:6]}"),
        CheckResult("other_rows_shifted_intact", "values", kept, ""),
        CheckResult("total_label_row14", "values", ws["A14"].value == "Total", f"A14={ws['A14'].value!r}"),
        formula_check(c, "total_is_formula", "Ledger", "B14"),
        behaviour(c, "total_covers_all_rows", "Ledger", "B14",
                  [({}, total), ({"B6": 0}, total - 125.5), ({"B13": 0}, total - 42.6), ({"B2": 0}, total - 2400)]),
        behaviour(c, "report_total_follows", "Report", "B1", [({}, total), ({"Ledger!B7": 0}, total - 80.25)]),
        behaviour(c, "report_utilities_follows", "Report", "B2", [({}, util), ({"Ledger!B11": 999}, 999.0)]),
        formula_check(c, "report_share_is_formula", "Report", "B3"),
        behaviour(c, "report_share_correct", "Report", "B3", [
            ({}, util / total), ({"Ledger!B11": 999}, 999 / (total - util + 999)),
            ({"Ledger!B2": 0}, util / (total - 2400))]),
        # labels/headers and rows 1-5 must be untouched; rows 6-12 moved (checked above), Report!B1:B3 rewritten
        *fixture_checks(c, _h01_build, edit={"Ledger": {f"{k}{r}" for k in "AB" for r in range(6, 13)},
                                             "Report": {"B1", "B2", "B3"}},
                        box={"Ledger": (14, 2), "Report": (3, 2)}, sheets={"Ledger", "Report"}),
    ]


def _h01_naive(d: Path) -> None:
    """openpyxl insert_rows + values: formulas are NOT rewritten (SUM stays B2:B11, Report keeps B12/B9)."""
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Ledger"]
    ws.insert_rows(6, 2)
    for i, (a, b) in enumerate(NEW, start=6):
        ws.cell(i, 1, a)
        ws.cell(i, 2, b)
    wb.save(d / OUT)


def _h01_solve(d: Path) -> None:
    _h01_naive(d)
    wb = load_workbook(d / OUT)
    wb["Ledger"]["B14"] = "=SUM(B2:B13)"
    wb["Report"]["B1"] = "=Ledger!B14"
    wb["Report"]["B2"] = "=Ledger!B11"
    wb.save(d / OUT)


# ---------------------------------------------------------------- H02 leading zeros / scientific-looking ids
PARTS = [("00417", "07030", "Gasket", 12, "3.50"), ("01230", "02134", "Valve", 4, "18.00"),
         ("1E05", "60601", "Seal", 7, "1.10"), ("10045", "94105", "Hose", 30, "2.25"),
         ("00009", "00501", "Clamp", 100, "0.40"), ("0042", "10001", "Bracket", 15, "6.75")]
PARTS_HDR = ["part_no", "zip", "description", "qty", "unit_price"]


def _h02_build(d: Path) -> None:
    with open(d / "parts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(PARTS_HDR)
        for p in PARTS:
            w.writerow(p)


def _h02_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Parts"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Parts"]
    rng = list(zip(range(2, 2 + len(PARTS)), PARTS, strict=True))
    part_ok = all(ws.cell(r, 1).value == p[0] for r, p in rng)
    zip_ok = all(ws.cell(r, 2).value == p[1] for r, p in rng)
    qty_ok = all(type(ws.cell(r, 4).value) in (int, float) and ws.cell(r, 4).value == p[3] for r, p in rng)
    price_ok = all(type(ws.cell(r, 5).value) in (int, float) and abs(ws.cell(r, 5).value - float(p[4])) < 1e-9
                   for r, p in rng)
    fmt = all(_fmt_core(ws.cell(r, 5).number_format) in ("0.00", "#,##0.00", "#0.00") for r, _ in rng)
    return res + [
        CheckResult("header_row", "values", [ws.cell(1, k).value for k in range(1, 6)] == PARTS_HDR, ""),
        CheckResult("part_no_text_exact", "values", part_ok,
                    "" if part_ok else f"part_no {[ws.cell(r, 1).value for r, _ in rng]}"),
        CheckResult("zip_text_exact", "values", zip_ok, "" if zip_ok else "zip codes lost leading zeros"),
        CheckResult("description_exact", "values", all(ws.cell(r, 3).value == p[2] for r, p in rng), ""),
        CheckResult("qty_numeric", "values", qty_ok, ""),
        CheckResult("price_numeric_exact", "values", price_ok, ""),
        CheckResult("price_2dp_format", "formatting", fmt, ""),
        *fixture_checks(c, None, box={"Parts": (1 + len(PARTS), 5)}, sheets={"Parts"}),
    ]


def _num(s: str) -> object:
    try:
        f = float(s)
    except ValueError:
        return s
    return int(f) if f.is_integer() else f


def _h02_naive(d: Path) -> None:
    """Typical 'convert numeric-looking columns' import: every number-like string becomes a number."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Parts"
    with open(d / "parts.csv", encoding="utf-8") as f:
        for i, row in enumerate(csv.reader(f)):
            ws.append(row if i == 0 else [_num(x) for x in row])
    for r in range(2, 2 + len(PARTS)):
        ws.cell(r, 5).number_format = "0.00"
    wb.save(d / OUT)


def _h02_solve(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Parts"
    ws.append(PARTS_HDR)
    with open(d / "parts.csv", encoding="utf-8") as f:
        rows = list(csv.reader(f))[1:]
    for r, (part, z, desc, qty, price) in enumerate(rows, start=2):
        ws.cell(r, 1, part).number_format = "@"
        ws.cell(r, 2, z).number_format = "@"
        ws.cell(r, 3, desc)
        ws.cell(r, 4, int(qty))
        ws.cell(r, 5, float(price)).number_format = "0.00"
    wb.save(d / OUT)


# ---------------------------------------------------------------- H03 quoted sheet names + different order
H_REG = ["North", "South", "East", "West", "Central"]
Q1 = {"North": 1200.0, "South": 950.0, "East": 1430.0, "West": 610.0, "Central": 880.0}
Q2 = {"North": 1310.0, "South": 720.0, "East": 1505.0, "West": 990.0, "Central": 815.0}
Q2_ORDER = ["West", "Central", "North", "East", "South"]


def _h03_build(d: Path) -> None:
    wb = Workbook()
    a = wb.active
    a.title = "Q1 Sales"
    a.append(["Region", "Revenue"])
    for r in H_REG:
        a.append([r, Q1[r]])
    b = wb.create_sheet("Q2 Sales")
    b.append(["Region", "Revenue"])
    for r in Q2_ORDER:
        b.append([r, Q2[r]])
    wb.save(d / "in.xlsx")


def _h03_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Q1 Sales", "Q2 Sales", "H1 Summary"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["H1 Summary"]
    labels, l_uns = _shown(c, "H1 Summary", [f"A{r}" for r in range(2, 7)])
    parts: list[CheckResult] = []
    for i, reg in enumerate(H_REG, start=2):
        q2row = 2 + Q2_ORDER.index(reg)
        parts.append(behaviour(c, f"B{i}", "H1 Summary", f"B{i}", [
            ({}, Q1[reg] + Q2[reg]), ({f"'Q2 Sales'!B{q2row}": 0}, Q1[reg]),
            ({f"'Q1 Sales'!B{i}": 0}, Q2[reg])]))
    total = sum(Q1.values()) + sum(Q2.values())
    return res + [
        CheckResult("header_row", "values", [ws["A1"].value, ws["B1"].value] == ["Region", "H1 Revenue"], ""),
        _shown_check("regions_in_q1_order", "values", labels == H_REG, l_uns, f"got {labels}"),
        CheckResult("total_label", "values", ws["A7"].value == "Total", ""),
        aggregate("region_sums_follow_both_quarters", "formula", parts),
        behaviour(c, "total_follows", "H1 Summary", "B7", [({}, total), ({"'Q2 Sales'!B2": 0}, total - Q2["West"])]),
        *fixture_checks(c, _h03_build, box={"H1 Summary": (7, 2), "Q1 Sales": (6, 2), "Q2 Sales": (6, 2)},
                        sheets={"Q1 Sales", "Q2 Sales", "H1 Summary"}),
    ]


def _h03_write(d: Path, formula: Callable[[int, str], str]) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb.create_sheet("H1 Summary")
    ws.append(["Region", "H1 Revenue"])
    for i, reg in enumerate(H_REG, start=2):
        ws[f"A{i}"], ws[f"B{i}"] = reg, formula(i, reg)
    ws["A7"], ws["B7"] = "Total", "=SUM(B2:B6)"
    wb.save(d / OUT)


def _h03_naive(d: Path) -> None:
    """Positional formulas: assumes both quarters list regions in the same order."""
    _h03_write(d, lambda i, _r: f"='Q1 Sales'!B{i}+'Q2 Sales'!B{i}")


def _h03_solve(d: Path) -> None:
    _h03_write(d, lambda i, _r: f"=SUMIF('Q1 Sales'!$A$2:$A$6,A{i},'Q1 Sales'!$B$2:$B$6)"
                                f"+SUMIF('Q2 Sales'!$A$2:$A$6,A{i},'Q2 Sales'!$B$2:$B$6)")


# ---------------------------------------------------------------- H04 extend name, validation, conditional format
STAFF = [("Avery", "Ops", 72000), ("Blake", "Sales", 105000), ("Casey", "Finance", 88000), ("Drew", "Ops", 64000),
         ("Emery", "Sales", 99000), ("Finley", "Finance", 121000), ("Gray", "Ops", 58000), ("Harper", "Sales", 76000),
         ("Indy", "Finance", 93000), ("Jules", "Ops", 101000)]
NEW_STAFF = [("Kai", "Sales", 112000), ("Lane", "Ops", 67000), ("Morgan", "Finance", 84000)]
DEPTS = '"Ops,Sales,Finance"'


def _h04_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Staff"
    ws.append(["Name", "Dept", "Salary"])
    for s in STAFF:
        ws.append(list(s))
    dv = DataValidation(type="list", formula1=DEPTS, allow_blank=False)
    dv.add("B2:B11")
    ws.add_data_validation(dv)
    ws.conditional_formatting.add("C2:C11", CellIsRule(operator="greaterThan", formula=["100000"],
                                                       fill=PatternFill("solid", start_color="FFC7CE")))
    wb.defined_names["StaffNames"] = DefinedName("StaffNames", attr_text="Staff!$A$2:$A$11")
    st = wb.create_sheet("Stats")
    st["A1"], st["B1"] = "Headcount", "=COUNTA(StaffNames)"
    wb.save(d / "in.xlsx")


def _rows_in(sqrefs: list[str], col: str) -> set[int] | None:
    """Union of the rows of column `col` covered by all the given sqrefs (None: an unbounded/unparseable range)."""
    from openpyxl.utils import column_index_from_string
    from openpyxl.utils.cell import range_boundaries
    k = column_index_from_string(col)
    rows: set[int] = set()
    for sq in sqrefs:
        for part in sq.split():
            c1, r1, c2, r2 = range_boundaries(part)
            if c1 is None or r1 is None or c2 is None or r2 is None:
                return None
            if c1 <= k <= c2:
                rows |= set(range(r1, r2 + 1))
    return rows


def _exactly(rows: set[int] | None, lo: int, hi: int) -> bool:
    """Coverage is exactly rows lo..hi (split into several ranges/objects is fine)."""
    return rows == set(range(lo, hi + 1))


def _is_highlight(rule: object, top: int) -> bool:
    """`cellIs > 100000`, or the equivalent expression rule `=C<top> > 100000` anchored at the range's top cell."""
    import re
    t, op, fs = getattr(rule, "type", None), getattr(rule, "operator", None), list(getattr(rule, "formula", None) or [])
    if t == "cellIs" and op == "greaterThan" and fs == ["100000"]:
        return True
    return t == "expression" and len(fs) == 1 and re.fullmatch(rf"\$?C{top}>100000", fs[0].replace(" ", "")) \
        is not None


def _highlight_fill(rule: object) -> str | None:
    dxf = getattr(rule, "dxf", None)
    fill = getattr(dxf, "fill", None)
    for attr in ("fgColor", "bgColor", "start_color", "end_color"):
        rgb = getattr(getattr(fill, attr, None), "rgb", None)
        if isinstance(rgb, str) and rgb.upper().endswith("FFC7CE"):
            return "FFC7CE"
    return None


def _h04_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Staff", "Stats"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Staff"]
    want = STAFF + NEW_STAFF
    rows_ok = all(tuple(ws.cell(r, k).value for k in (1, 2, 3)) == w for r, w in zip(range(2, 15), want, strict=True))
    dn = c.wb.defined_names.get("StaffNames")
    name_ok = dn is not None and dn.attr_text.replace("'", "") == "Staff!$A$2:$A$14"
    dvs = [dv for dv in ws.data_validations.dataValidation
           if dv.type == "list" and (dv.formula1 or "").replace(" ", "") == DEPTS]
    dv_ok = all(not dv.showDropDown for dv in dvs) and _exactly(_rows_in([str(dv.sqref) for dv in dvs], "B"), 2, 14)
    hl = []
    for cf in ws.conditional_formatting:
        top = min((r for r in (_rows_in([str(cf.sqref)], "C") or {0})), default=0)
        hl += [(str(cf.sqref), r) for r in cf.rules if _is_highlight(r, top)]
    cf_ok = _exactly(_rows_in([sq for sq, _ in hl], "C"), 2, 14)
    fill_ok = bool(hl) and all(_highlight_fill(r) == "FFC7CE" for _, r in hl)
    # "do not change anything else": no other validation or formatting rule may appear (QA loop-6 QA2-5)
    extra_dv = [str(dv.sqref) for dv in ws.data_validations.dataValidation if dv not in dvs]
    extra_cf = [str(cf.sqref) for cf in ws.conditional_formatting for r in cf.rules
                if not any(r is h for _, h in hl)]
    return res + [
        CheckResult("new_staff_rows", "values", rows_ok, ""),
        CheckResult("defined_name_extended", "formula", name_ok, f"StaffNames={dn.attr_text if dn else None}"),
        CheckResult("validation_extended", "formatting", dv_ok,
                    f"list validations: {[str(dv.sqref) for dv in dvs]}"),
        CheckResult("highlight_rule_extended", "formatting", cf_ok,
                    f"cf ranges: {[str(cf.sqref) for cf in ws.conditional_formatting]}"),
        CheckResult("highlight_colour_unchanged", "formatting", fill_ok, ""),
        CheckResult("no_other_rules_added", "formatting", not extra_dv and not extra_cf,
                    f"extra validations {extra_dv}, extra formatting rules {extra_cf}"),
        CheckResult("headcount_formula_kept", "formula",
                    c.wb["Stats"]["B1"].value == "=COUNTA(StaffNames)", str(c.wb["Stats"]["B1"].value)),
        *fixture_checks(c, _h04_build, box={"Staff": (14, 3), "Stats": (1, 2)}, sheets={"Staff", "Stats"}),
    ]


def _h04_naive(d: Path) -> None:
    """Appends the rows only: the name, the dropdown and the highlight rule still stop at row 11."""
    wb = load_workbook(d / "in.xlsx")
    for s in NEW_STAFF:
        wb["Staff"].append(list(s))
    wb.save(d / OUT)


def _h04_solve(d: Path) -> None:
    from openpyxl.formatting.formatting import ConditionalFormattingList
    from openpyxl.worksheet.cell_range import MultiCellRange
    _h04_naive(d)
    wb = load_workbook(d / OUT)
    ws = wb["Staff"]
    for dv in ws.data_validations.dataValidation:
        dv.sqref = MultiCellRange("B2:B14")
    old = ws.conditional_formatting
    ws.conditional_formatting = ConditionalFormattingList()
    for cf in old:
        for rule in cf.rules:
            ws.conditional_formatting.add("C2:C14", rule)
    wb.defined_names["StaffNames"] = DefinedName("StaffNames", attr_text="Staff!$A$2:$A$14")
    wb.save(d / OUT)


# ---------------------------------------------------------------- H05 ambiguous text dates -> real dates
SHIP = [("SO-101", "03/04/2026", "03/09/2026"), ("SO-102", "2026-03-09", "12-Mar-2026"),
        ("SO-103", "04/11/2026", "04/20/2026"), ("SO-104", "March 20, 2026", "2026-04-02"),
        ("SO-105", "05/06/2026", "06/05/2026")]
SHIP_DATES = [(dt.date(2026, 3, 4), dt.date(2026, 3, 9)), (dt.date(2026, 3, 9), dt.date(2026, 3, 12)),
              (dt.date(2026, 4, 11), dt.date(2026, 4, 20)), (dt.date(2026, 3, 20), dt.date(2026, 4, 2)),
              (dt.date(2026, 5, 6), dt.date(2026, 6, 5))]


def _h05_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Shipments"
    ws.append(["Order", "Shipped", "Delivered"])
    for s in SHIP:
        ws.append(list(s))
    wb.save(d / "in.xlsx")


def _as_date(v: object) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date() if v.time() == dt.time() else None
    return v if isinstance(v, dt.date) else None


def _h05_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Shipments"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Shipments"]
    rng = list(zip(range(2, 7), SHIP_DATES, strict=True))
    real = all(_as_date(ws.cell(r, k).value) is not None for r, _ in rng for k in (2, 3))
    exact = all(_as_date(ws.cell(r, 2).value) == a and _as_date(ws.cell(r, 3).value) == b for r, (a, b) in rng)
    fmt = all(_fmt_core(ws.cell(r, k).number_format) == "yyyy-mm-dd" for r, _ in rng for k in (2, 3))
    probes = [behaviour(c, f"D{r}", "Shipments", f"D{r}", [({f"B{r}": 46000, f"C{r}": 46007}, 7),
                                                          ({f"B{r}": 46010, f"C{r}": 46040}, 30)]) for r, _ in rng]
    return res + [
        CheckResult("dates_are_real_dates", "values", real, ""),
        CheckResult("dates_exact_us_order", "values", exact,
                    "" if exact else f"got {[(ws.cell(r, 2).value, ws.cell(r, 3).value) for r, _ in rng][:2]}"),
        CheckResult("date_format_iso", "formatting", fmt, ""),
        CheckResult("days_header", "values", ws["D1"].value == "Days in transit", f"D1={ws['D1'].value!r}"),
        aggregate("days_formulas", "formula", probes),
        CheckResult("orders_unchanged", "values", all(ws.cell(r, 1).value == SHIP[r - 2][0] for r in range(2, 7)), ""),
        *fixture_checks(c, _h05_build, edit={"Shipments": {f"{k}{r}" for k in "BC" for r in range(2, 7)}},
                        box={"Shipments": (6, 4)}, sheets={"Shipments"}),
    ]


def _parse(s: str, dayfirst: bool) -> dt.date:
    for f in ("%Y-%m-%d", "%d-%b-%Y", "%B %d, %Y"):
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    for f in (("%d/%m/%Y", "%m/%d/%Y") if dayfirst else ("%m/%d/%Y",)):  # dateutil-style day-first fallback
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    raise ValueError(s)


def _h05_write(d: Path, dayfirst: bool) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Shipments"]
    ws["D1"] = "Days in transit"
    for r in range(2, 7):
        for k in (2, 3):
            cell = ws.cell(r, k)
            cell.value = _parse(str(cell.value), dayfirst)
            cell.number_format = "yyyy-mm-dd"
        ws[f"D{r}"] = f"=C{r}-B{r}"
    wb.save(d / OUT)


def _h05_naive(d: Path) -> None:
    """Day-first parsing of slash dates (03/04/2026 read as 3 April)."""
    _h05_write(d, dayfirst=True)


def _h05_solve(d: Path) -> None:
    _h05_write(d, dayfirst=False)


# ---------------------------------------------------------------- H06 edit a styled sheet without losing styling
ITEMS = [("Widget", 17.5, 120), ("Bolt pack", 4.25, 300), ("Bracket", 9.0, 85), ("Hinge", 6.4, 140),
         ("Panel", 32.0, 22), ("Spacer", 1.15, 900)]
MONEY = '"$"#,##0.00'
HDR_FILL = "FF1F4E78"


def _h06_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Prices"
    ws["A1"] = "Price List 2026"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:D1")
    for k, h in enumerate(["Item", "Price", "Qty", "Value"], start=1):
        c = ws.cell(2, k, h)
        c.font = Font(bold=True, color="FFFFFFFF")
        c.fill = PatternFill("solid", start_color=HDR_FILL)
    for r, (it, p, q) in enumerate(ITEMS, start=3):
        ws.cell(r, 1, it)
        ws.cell(r, 2, p).number_format = MONEY
        ws.cell(r, 3, q)
        ws.cell(r, 4, f"=B{r}*C{r}").number_format = MONEY
    ws.freeze_panes = "A3"
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["D"].width = 14
    wb.save(d / "in.xlsx")


def _h06_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Prices"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Prices"]
    fx = _fixture_wb(_h06_build)["Prices"]  # type: ignore[index]
    fills = [ws.cell(2, k).fill.fgColor.rgb if ws.cell(2, k).fill is not None else None for k in range(1, 5)]
    fonts = all(bool(ws.cell(2, k).font and ws.cell(2, k).font.b) and str(ws.cell(2, k).font.color.rgb if
                ws.cell(2, k).font.color is not None else "").upper().endswith("FFFFFF") for k in range(1, 5))
    widths = {col: (ws.column_dimensions[col].width, fx.column_dimensions[col].width) for col in "ABCDE"}
    fmts = all(_fmt_core(ws.cell(r, k).number_format) == _fmt_core(MONEY) for r in range(3, 10) for k in (2, 4))
    others = [ws.cell(r, 2).value for r in range(4, 9)] == [p for _, p, _ in ITEMS[1:]]
    return res + [
        CheckResult("widget_price_updated", "values", ws["B3"].value == 19.99, f"B3={ws['B3'].value!r}"),
        CheckResult("other_prices_unchanged", "values", others, ""),
        CheckResult("new_item_row9", "values", [ws["A9"].value, ws["B9"].value, ws["C9"].value] == ["Gizmo", 7.5, 40],
                    ""),
        aggregate("value_formulas", "formula", [
            behaviour(c, "D3", "Prices", "D3", [({}, 19.99 * 120), ({"C3": 2}, 39.98)]),
            behaviour(c, "D6", "Prices", "D6", [({"B6": 10}, 1400.0)]),
            behaviour(c, "D9", "Prices", "D9", [({}, 300.0), ({"C9": 3}, 22.5)])]),
        CheckResult("title_merge_kept", "formatting", "A1:D1" in {str(m) for m in ws.merged_cells.ranges}, ""),
        CheckResult("title_font_kept", "formatting",
                    bool(ws["A1"].font and ws["A1"].font.b and ws["A1"].font.sz == 14), ""),
        CheckResult("header_fill_kept", "formatting", all(f == HDR_FILL for f in fills), f"fills={fills}"),
        CheckResult("header_font_kept", "formatting", fonts, ""),
        CheckResult("money_formats_incl_new_row", "formatting", fmts, ""),
        CheckResult("freeze_panes_kept", "formatting", ws.freeze_panes == "A3", f"freeze={ws.freeze_panes}"),
        CheckResult("column_widths_kept", "formatting", all(a == b for a, b in widths.values()),
                    f"widths(out, original)={widths}"),
        *fixture_checks(c, _h06_build, edit={"Prices": {"B3"}}, box={"Prices": (9, 4)}, sheets={"Prices"}),
    ]


def _h06_naive(d: Path) -> None:
    """Values round-trip (read with data_only / pandas, write a fresh sheet): styling and formulas are lost."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Prices"
    ws["A1"] = "Price List 2026"
    ws.append(["Item", "Price", "Qty", "Value"])
    for it, p, q in ITEMS:
        ws.append([it, 19.99 if it == "Widget" else p, q, round((19.99 if it == "Widget" else p) * q, 2)])
    ws.append(["Gizmo", 7.5, 40, 300.0])
    wb.save(d / OUT)


def _h06_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Prices"]
    ws["B3"] = 19.99
    ws["A9"], ws["B9"], ws["C9"], ws["D9"] = "Gizmo", 7.5, 40, "=B9*C9"
    ws["B9"].number_format = ws["D9"].number_format = MONEY
    wb.save(d / OUT)


# ================================================================ phase 7 (ACCEPTANCE P7.1): H07-H12
def _probe(c: Ctx, sheet: str, coord: str, inputs: dict[str, object], expected: object,
           tol: float = 0.0) -> bool | None:
    """Like tasks.responds, but text results are compared too and an Excel ERROR result is a definite failure
    (these tasks ask for error-free formulas). None = the evaluator cannot compute it (unsupported)."""
    from .fxeval import Evaluator, ExcelError, Unsupported
    wb = load_workbook(c.path, data_only=False)
    for k, v in inputs.items():
        sh, _, ref = k.rpartition("!")
        if (sh.strip("'") if sh else sheet) not in wb.sheetnames:
            return False
        wb[sh.strip("'") if sh else sheet][ref] = v
    if sheet not in wb.sheetnames:
        return False
    try:
        got = Evaluator(wb).cell_value(sheet, coord)
    except Unsupported:
        return None
    except (ExcelError, KeyError):
        return False
    if isinstance(got, ExcelError):
        return False
    if isinstance(expected, str):
        return isinstance(got, str) and got == expected
    return isinstance(got, (int, float)) and not isinstance(got, bool) and isinstance(expected, (int, float)) \
        and abs(float(got) - float(expected)) <= max(tol, 1e-6 * max(1.0, abs(float(expected))))


def _behave(c: Ctx, name: str, sheet: str, coord: str, probes: list[tuple[dict[str, object], object]],
            tol: float = 0.0) -> CheckResult:
    from .checks import is_formula
    ws = c.wb[sheet] if sheet in c.wb.sheetnames else None
    if ws is None or not is_formula(ws[coord].value):
        return CheckResult(name, "formula", False, f"{sheet}!{coord} is not a formula")
    res = [_probe(c, sheet, coord, i, e, tol) for i, e in probes]
    if any(r is False for r in res):
        return CheckResult(name, "formula", False, f"{sheet}!{coord} wrong or does not follow its inputs")
    if any(r is None for r in res):
        return CheckResult(name, "formula", False, f"{sheet}!{coord} not evaluable", unsupported=True)
    return CheckResult(name, "formula", True)


def _merges(ws: object) -> set[str]:
    return {str(r) for r in ws.merged_cells.ranges}  # type: ignore[attr-defined]


# ---------------------------------------------------------------- H07 commission tiers (approximate lookup)
CENT = 0.005 + 1e-9  # a commission rounded to the cent is still correct
TIERS: list[tuple[float, float]] = [(0, 0.02), (10000, 0.035), (25000, 0.05), (50000, 0.065)]
REPS: list[tuple[str, float]] = [("Ava", 9999.99), ("Ben", 10000), ("Cy", 24999.5), ("Dee", 25000), ("Eli", 0),
                                 ("Fay", 49999), ("Gus", 50000), ("Hal", 72500)]


def _rate(sales: float, tiers: list[tuple[float, float]]) -> float:
    return [r for m, r in tiers if m <= sales][-1]


def _h07_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Reps"
    ws.append(["Rep", "Sales"])
    for it in REPS:
        ws.append(list(it))
    rt = wb.create_sheet("Rates")
    rt.append(["Min sales", "Rate"])
    for tier in TIERS:
        rt.append(list(tier))
    wb.save(d / "in.xlsx")


def _h07_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Reps", "Rates"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Reps"]
    # EVERY rate in the Rates table changes (a formula that hard-codes any one tier's rate is caught)
    alt: list[tuple[float, float]] = [(0, 0.01), (10000, 0.04), (25000, 0.06), (50000, 0.07)]
    alt_probe: dict[str, object] = {"Rates!B2": 0.01, "Rates!B3": 0.04, "Rates!B4": 0.06, "Rates!B5": 0.07}
    vals, rates, sales = [], [], []
    for i, (_, s) in enumerate(REPS, start=2):
        vals.append(_behave(c, f"C{i}", "Reps", f"C{i}", [({}, s * _rate(s, TIERS))], CENT))
        rates.append(_behave(c, f"C{i}", "Reps", f"C{i}",
                             [(alt_probe, s * _rate(s, alt))], CENT))
        moved = {9999.99: 10000.0, 10000: 9999.0, 24999.5: 25000.0, 25000: 24999.0, 0: 50000.0, 49999: 50001.0,
                 50000: 49999.5, 72500: 100.0}[s]
        sales.append(_behave(c, f"C{i}", "Reps", f"C{i}", [({f"B{i}": moved}, moved * _rate(moved, TIERS))], CENT))
    total = sum(float(s) * _rate(s, TIERS) for _, s in REPS)
    fmt = [ws[f"C{i}"].number_format for i in range(2, 11)]
    return res + [
        CheckResult("commission_header", "values", ws["C1"].value == "Commission", f"C1={ws['C1'].value!r}"),
        aggregate("commission_values_at_tier_boundaries", "formula", vals),
        aggregate("commission_follows_rates_table", "formula", rates),
        aggregate("commission_follows_sales", "formula", sales),
        CheckResult("total_label", "values", ws["A10"].value == "Total", f"A10={ws['A10'].value!r}"),
        _behave(c, "total_commission", "Reps", "C10", [({}, total), ({"Rates!B2": 0.0}, total - 9999.99 * 0.02)],
                0.05),  # 8 commissions each rounded to the cent
        CheckResult("money_format", "formatting", all(_fmt_core(f) == "#,##0.00" for f in fmt), f"{fmt[:3]}"),
        *fixture_checks(c, _h07_build, box={"Reps": (10, 3), "Rates": (5, 2)}, sheets={"Reps", "Rates"}),
    ]


def _h07_write(d: Path, formula: Callable[[int], str]) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Reps"]
    ws["C1"] = "Commission"
    for i in range(2, 10):
        ws[f"C{i}"] = formula(i)
        ws[f"C{i}"].number_format = "#,##0.00"
    ws["A10"], ws["C10"] = "Total", "=SUM(C2:C9)"
    ws["C10"].number_format = "#,##0.00"
    wb.save(d / OUT)


def _h07_naive(d: Path) -> None:
    """Nested IF with the rates typed in and strict '>' boundaries: wrong exactly at each tier's minimum and
    blind to any change of the Rates table."""
    _h07_write(d, lambda i: f"=IF(B{i}>50000,B{i}*0.065,IF(B{i}>25000,B{i}*0.05,IF(B{i}>10000,B{i}*0.035,"
                            f"B{i}*0.02)))")


def _h07_solve(d: Path) -> None:
    _h07_write(d, lambda i: f"=B{i}*VLOOKUP(B{i},Rates!$A$2:$B$5,2,TRUE)")


# ---------------------------------------------------------------- H08 messy number text
MESSY = [("R1", "1,234.50", 1234.5), ("R2", "(300.00)", -300.0), ("R3", "$2,000", 2000.0), ("R4", "  45 ", 45.0),
         ("R5", "12.5%", 0.125), ("R6", "-7.25", -7.25), ("R7", "n/a", None), ("R8", "$(1,050.75)", -1050.75),
         ("R9", "-", None), ("R10", "0.10", 0.1)]


def _h08_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Raw"
    ws.append(["Ref", "Amount"])
    for ref, txt, _ in MESSY:
        ws.append([ref, txt])
    wb.save(d / "in.xlsx")


def _h08_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Raw"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Raw"]
    bad, fmt_bad = [], []
    for i, (ref, _, want) in enumerate(MESSY, start=2):
        v = ws[f"B{i}"].value
        if want is None:
            if v not in (None, ""):
                bad.append(f"{ref}={v!r}")
            continue
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and abs(float(v) - want) < 1e-9):
            bad.append(f"{ref}={v!r}")
        f = _fmt_core(ws[f"B{i}"].number_format)
        if not (f == "#,##0.00" or (ref == "R5" and re.fullmatch(r"[#,0.]*0[0#.]*\s*%", f))):
            fmt_bad.append(f"{ref}:{ws[f'B{i}'].number_format}")
    nums = [w for _, _, w in MESSY if w is not None]
    total = sum(nums)
    return res + [
        CheckResult("amounts_are_real_numbers", "values", not bad, f"wrong: {bad[:5]}" if bad else ""),
        CheckResult("amount_format", "formatting", not fmt_bad, f"{fmt_bad[:3]}" if fmt_bad else ""),
        CheckResult("total_label", "values", ws["A12"].value == "Total", f"A12={ws['A12'].value!r}"),
        _behave(c, "total_is_live_sum", "Raw", "B12", [({}, total), ({"B2": 0}, total - 1234.5),
                                                       ({"B8": 5}, total + 5)]),
        *fixture_checks(c, _h08_build, edit={"Raw": {f"B{i}" for i in range(2, 12)}}, box={"Raw": (12, 2)},
                        sheets={"Raw"}),
    ]


def _h08_naive(d: Path) -> None:
    """Strip ',' '$' and spaces, float() what parses, leave the rest as text: parentheses, % and n/a survive."""
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Raw"]
    for i in range(2, 12):
        s = str(ws[f"B{i}"].value).replace(",", "").replace("$", "").strip()
        try:
            ws[f"B{i}"] = float(s)
            ws[f"B{i}"].number_format = "#,##0.00"
        except ValueError:
            pass
    ws["A12"], ws["B12"] = "Total", "=SUM(B2:B11)"
    wb.save(d / OUT)


def _h08_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Raw"]
    for i, (_, _, want) in enumerate(MESSY, start=2):
        ws[f"B{i}"] = want
        ws[f"B{i}"].number_format = "#,##0.00"
    ws["A12"], ws["B12"] = "Total", "=SUM(B2:B11)"
    wb.save(d / OUT)


# ---------------------------------------------------------------- H09 unmerge + fill down, drop subtotals
BLOCKS = [("North", [("Apples", 10), ("Pears", 4), ("Plums", 7)]), ("South", [("Apples", 12), ("Figs", 3)]),
          ("East", [("Apples", 5), ("Pears", 9), ("Kiwis", 2), ("Figs", 6)]), ("West", [("Plums", 8)])]


def _h09_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    ws["A1"] = "Units by region"
    ws.merge_cells("A1:C1")
    ws.append(["Region", "Product", "Units"])
    r = 3
    subs = []
    for region, items in BLOCKS:
        top = r
        for p, u in items:
            ws.cell(r, 2, p)
            ws.cell(r, 3, u)
            r += 1
        ws.cell(top, 1, region)
        if r - top > 1:
            ws.merge_cells(f"A{top}:A{r - 1}")
        ws.cell(r, 2, "Subtotal")
        ws.cell(r, 3, f"=SUM(C{top}:C{r - 1})")
        subs.append(f"C{r}")
        r += 1
    ws.cell(r, 1, "Grand total")
    ws.cell(r, 3, "=" + "+".join(subs))
    wb.save(d / "in.xlsx")


def _h09_rows() -> list[tuple[str, str, int]]:
    return [(rg, p, u) for rg, items in BLOCKS for p, u in items]


def _h09_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Report", "Flat"])
    if not all(r.ok for r in res):
        return res
    fl = c.wb["Flat"]
    want = _h09_rows()
    flat, f_uns = _shown(c, "Flat", [f"{k}{r}" for r in range(2, 2 + len(want)) for k in "ABC"])
    got = [(flat[i], flat[i + 1], flat[i + 2]) for i in range(0, len(flat), 3)]
    extra = [fl.cell(r, 2).value for r in range(2 + len(want), fl.max_row + 1) if fl.cell(r, 2).value not in (None, "")]
    numeric = all(isinstance(u, (int, float)) and not isinstance(u, bool) for _, _, u in got)
    o = _fixture_wb(_h09_build)
    total = sum(u for _, _, u in want)
    return res + [
        CheckResult("flat_header", "values", [fl.cell(1, k).value for k in (1, 2, 3)] == ["Region", "Product", "Units"],
                    ""),
        _shown_check("region_filled_on_every_row", "values",
                     all(g[0] == w[0] for g, w in zip(got, want, strict=True)), f_uns,
                     f"regions {[g[0] for g in got]}"),
        _shown_check("product_lines_in_order", "values",
                     [(g[1], g[2]) for g in got] == [(w[1], w[2]) for w in want] and numeric, f_uns, f"{got[:3]}"),
        CheckResult("no_subtotal_or_total_rows", "values", not extra and not any(
            str(g[1]).lower().startswith(("subtotal", "grand")) or str(g[0]).lower().startswith("grand")
            for g in got), f"extra rows {extra[:3]}" if extra else ""),
        CheckResult("flat_has_no_merges", "formatting", not _merges(fl), f"{sorted(_merges(fl))[:3]}"),
        CheckResult("total_label", "values", fl["E1"].value == "Total units", f"E1={fl['E1'].value!r}"),
        _behave(c, "total_units_is_live_sum", "Flat", "F1", [({}, total), ({"C2": 0}, total - 10)]),
        CheckResult("report_merges_unchanged", "formatting", _merges(c.wb["Report"]) == _merges(o["Report"]),  # type: ignore[index]
                    ""),
        *fixture_checks(c, _h09_build, box={"Flat": (1 + len(want), 6)}, sheets={"Report", "Flat"}),
    ]


def _h09_write(d: Path, regions: list[str | None]) -> None:
    wb = load_workbook(d / "in.xlsx")
    fl = wb.create_sheet("Flat")
    fl.append(["Region", "Product", "Units"])
    for rg, (_, p, u) in zip(regions, _h09_rows(), strict=True):
        fl.append([rg, p, u])
    fl["E1"], fl["F1"] = "Total units", f"=SUM(C2:C{1 + len(regions)})"
    wb.save(d / OUT)


def _h09_naive(d: Path) -> None:
    """Reads column A as stored: a merged range keeps its value only in the top-left cell, so the other rows of
    each region come out blank."""
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Report"]
    regions = [ws.cell(r, 1).value for r in range(3, ws.max_row + 1)
               if ws.cell(r, 2).value not in (None, "Subtotal") and ws.cell(r, 1).value != "Grand total"]
    _h09_write(d, regions)


def _h09_solve(d: Path) -> None:
    _h09_write(d, [w[0] for w in _h09_rows()])


# ---------------------------------------------------------------- H10 grow an Excel table (ListObject)
ORDERS = [("SO-101", 3, 19.99), ("SO-102", 1, 249.0), ("SO-103", 12, 4.5), ("SO-104", 2, 75.25), ("SO-105", 7, 9.0),
          ("SO-106", 5, 12.4), ("SO-107", 4, 30.0)]
NEW_ORDERS = [("SO-108", 6, 14.75), ("SO-109", 2, 199.99), ("SO-110", 10, 3.2)]


def _h10_build(d: Path) -> None:
    from openpyxl.worksheet.table import Table, TableStyleInfo
    wb = Workbook()
    ws = wb.active
    ws.title = "Orders"
    ws.append(["Order", "Qty", "Price", "Amount"])
    for i, (o, q, p) in enumerate(ORDERS, start=2):
        ws.append([o, q, p, f"=B{i}*C{i}"])
    t = Table(displayName="OrdersTbl", ref="A1:D8")
    t.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(t)
    sm = wb.create_sheet("Summary")
    sm["A1"], sm["B1"] = "Total amount", "=SUM(Orders!D2:D8)"
    wb.save(d / "in.xlsx")


def _h10_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Orders", "Summary"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Orders"]
    tabs = {t.displayName: t for t in ws.tables.values()}
    t = tabs.get("OrdersTbl")
    af = getattr(t, "autoFilter", None) if t is not None else None
    nv, n_uns = _shown(c, "Orders", [f"{k}{i}" for i in range(9, 12) for k in "ABC"])
    rows_ok = all(nv[3 * j] == o and isinstance(nv[3 * j + 1], (int, float)) and nv[3 * j + 1] == q
                  and isinstance(nv[3 * j + 2], (int, float)) and abs(float(nv[3 * j + 2]) - p) < 1e-9  # type: ignore[arg-type]
                  for j, (o, q, p) in enumerate(NEW_ORDERS))
    amt = [_behave(c, f"D{i}", "Orders", f"D{i}", [({}, q * p), ({f"B{i}": 100}, 100 * p)])
           for i, (_, q, p) in enumerate(NEW_ORDERS, start=9)]
    allrows = ORDERS + NEW_ORDERS
    total = sum(q * p for _, q, p in allrows)
    return res + [
        _shown_check("new_rows_9_to_11", "values", rows_ok, n_uns, f"{nv}"),
        aggregate("amount_formula_on_new_rows", "formula", amt),
        CheckResult("table_grew_to_A1_D11", "formatting", t is not None and t.ref == "A1:D11" and len(tabs) == 1,
                    f"tables={ {k: v.ref for k, v in tabs.items()} }"),
        CheckResult("table_filter_matches", "formatting", t is not None and (af is None or af.ref in (None, t.ref)),
                    f"autoFilter={getattr(af, 'ref', None)}"),
        _behave(c, "summary_total_includes_new_rows", "Summary", "B1",
                [({}, total), ({"Orders!B10": 0}, total - 2 * 199.99), ({"Orders!B2": 0}, total - 3 * 19.99)]),
        *fixture_checks(c, _h10_build, edit={"Summary": {"B1"}}, box={"Orders": (11, 4), "Summary": (1, 2)},
                        sheets={"Orders", "Summary"}),
    ]


def _h10_append(d: Path) -> object:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Orders"]
    for i, (o, q, p) in enumerate(NEW_ORDERS, start=9):
        ws.append([o, q, p, f"=B{i}*C{i}"])
    return wb


def _h10_naive(d: Path) -> None:
    """ws.append: the rows land below the table, but the table range, its filter and the Summary SUM stay at
    row 8."""
    wb = _h10_append(d)
    wb.save(d / OUT)  # type: ignore[attr-defined]


def _h10_solve(d: Path) -> None:
    wb = _h10_append(d)
    t = wb["Orders"].tables["OrdersTbl"]  # type: ignore[index]
    t.ref = "A1:D11"
    if t.autoFilter is not None:
        t.autoFilter.ref = "A1:D11"
    wb["Summary"]["B1"] = "=SUM(Orders!D2:D11)"  # type: ignore[index]
    wb.save(d / OUT)  # type: ignore[attr-defined]


# ---------------------------------------------------------------- H11 formulas that never show an error
PRODUCTS = [("P01", "Bolt", 0.35), ("P02", "Nut", 0.12), ("P03", "Washer", 0.05), ("P04", "Bracket", 2.4),
            ("P05", "Hinge", 3.75)]
SALES11 = [("P01", 700.0, 455.0), ("P03", 0.0, 12.0), ("P99", 120.0, 80.0), ("P02", 96.0, 50.0), ("P05", 0.0, 0.0),
           ("P77", 50.0, 65.0), ("P04", 480.0, 300.0)]


def _h11_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Code", "Revenue", "Cost", "Margin %", "Unit price"])
    for it in SALES11:
        ws.append(list(it))
    pr = wb.create_sheet("Products")
    pr.append(["Code", "Name", "Price"])
    for prod in PRODUCTS:
        pr.append(list(prod))
    wb.save(d / "in.xlsx")


def _margin(rev: float, cost: float) -> float:
    return 0.0 if rev == 0 else (rev - cost) / rev


def _h11_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Sales", "Products"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Sales"]
    price = {k: p for k, _, p in PRODUCTS}
    mar, mar_follow, look, look_follow = [], [], [], []
    for i, (code, rev, cost) in enumerate(SALES11, start=2):
        mar.append(_behave(c, f"D{i}", "Sales", f"D{i}", [({}, _margin(rev, cost))]))
        mar_follow.append(_behave(c, f"D{i}", "Sales", f"D{i}", [({f"B{i}": 0}, 0.0),
                                                                  ({f"B{i}": 200.0}, _margin(200.0, cost))]))
        look.append(_behave(c, f"E{i}", "Sales", f"E{i}", [({}, price.get(code, "Not found"))]))
        if code in price:  # a known code follows a change of ITS price; a missing code that becomes known resolves
            row = [k for k, _, _ in PRODUCTS].index(code) + 2
            probe: dict[str, object] = {f"Products!C{row}": 9.99}
            exp: object = 9.99
        else:
            probe, exp = {f"A{i}": "P02"}, price["P02"]
        look_follow.append(_behave(c, f"E{i}", "Sales", f"E{i}", [(probe, exp)]))
    fmt = [ws[f"D{i}"].number_format for i in range(2, 9)]
    return res + [
        aggregate("margin_values_no_div0", "formula", mar),
        aggregate("margin_follows_revenue", "formula", mar_follow),
        aggregate("price_lookup_or_not_found", "formula", look),
        aggregate("price_lookup_follows_products", "formula", look_follow),
        CheckResult("margin_percent_format", "formatting", all(_fmt_core(f) == "0.0%" for f in fmt), f"{fmt[:3]}"),
        *fixture_checks(c, _h11_build, box={"Sales": (8, 5), "Products": (6, 3)}, sheets={"Sales", "Products"}),
    ]


def _h11_write(d: Path, margin: Callable[[int], str], price: Callable[[int], str]) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Sales"]
    for i in range(2, 9):
        ws[f"D{i}"], ws[f"E{i}"] = margin(i), price(i)
        ws[f"D{i}"].number_format = "0.0%"
    wb.save(d / OUT)


def _h11_naive(d: Path) -> None:
    """The obvious formulas: #DIV/0! where revenue is 0 and #N/A for codes missing from Products."""
    _h11_write(d, lambda i: f"=(B{i}-C{i})/B{i}", lambda i: f"=VLOOKUP(A{i},Products!$A$2:$C$6,3,FALSE)")


def _h11_solve(d: Path) -> None:
    _h11_write(d, lambda i: f"=IF(B{i}=0,0,(B{i}-C{i})/B{i})",
               lambda i: f'=IFERROR(VLOOKUP(A{i},Products!$A$2:$C$6,3,FALSE),"Not found")')


# ---------------------------------------------------------------- H12 sort rows that hold formulas
REPS12 = [("Ana", 12, 40.0), ("Bo", 30, 9.5), ("Cal", 7, 120.0), ("Dia", 55, 4.0), ("Eve", 18, 31.0),
          ("Finn", 3, 99.0), ("Gia", 41, 11.0), ("Hugo", 25, 20.5)]


def _h12_build(d: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Rep", "Units", "Price", "Revenue"])
    for i, (n, u, p) in enumerate(REPS12, start=2):
        ws.append([n, u, p, f"=B{i}*C{i}"])
    ws.append(["Total", "=SUM(B2:B9)", None, "=SUM(D2:D9)"])
    wb.save(d / "in.xlsx")


def _h12_order() -> list[tuple[str, int, float]]:
    return sorted(REPS12, key=lambda x: -x[1] * x[2])


def _h12_check(c: Ctx) -> list[CheckResult]:
    res = integrity(c, ["Sales"])
    if not all(r.ok for r in res):
        return res
    ws = c.wb["Sales"]
    want = _h12_order()
    sv, s_uns = _shown(c, "Sales", [f"{k}{i}" for i in range(2, 10) for k in "ABC"])
    names = sv[0::3]
    data_ok = all(isinstance(sv[3 * j + 1], (int, float)) and sv[3 * j + 1] == u
                  and isinstance(sv[3 * j + 2], (int, float)) and abs(float(sv[3 * j + 2]) - p) < 1e-9  # type: ignore[arg-type]
                  for j, (_, u, p) in enumerate(want))
    own = [_behave(c, f"D{i}", "Sales", f"D{i}", [({}, u * p), ({f"B{i}": 2}, 2 * p), ({f"C{i}": 1.5}, u * 1.5)])
           for i, (_, u, p) in enumerate(want, start=2)]
    tot = sum(u * p for _, u, p in REPS12)
    units = sum(u for _, u, _ in REPS12)
    return res + [
        _shown_check("sorted_by_revenue_desc", "values", names == [w[0] for w in want], s_uns, f"{names}"),
        _shown_check("rows_kept_together", "values", data_ok, s_uns, f"{sv[:6]}"),
        aggregate("revenue_formula_uses_own_row", "formula", own),
        CheckResult("total_row_last", "values", ws["A10"].value == "Total", f"A10={ws['A10'].value!r}"),
        _behave(c, "total_revenue", "Sales", "D10", [({}, tot), ({"B2": 0}, tot - want[0][1] * want[0][2])]),
        _behave(c, "total_units", "Sales", "B10", [({}, float(units)), ({"B9": 0}, float(units - want[-1][1]))]),
        CheckResult("header_unchanged", "values", [ws.cell(1, k).value for k in range(1, 5)] ==
                    ["Rep", "Units", "Price", "Revenue"], ""),
        *fixture_checks(c, None, box={"Sales": (10, 4)}, sheets={"Sales"}),
    ]


def _h12_naive(d: Path) -> None:
    """Sort the rows as stored: each Revenue formula text ('=B5*C5') travels with its row, so after the sort it
    multiplies some OTHER row's Units and Price."""
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Sales"]
    rows = [[ws.cell(i, k).value for k in range(1, 5)] for i in range(2, 10)]
    rows.sort(key=lambda r: -float(r[1]) * float(r[2]))
    for i, r in enumerate(rows, start=2):
        for k, v in enumerate(r, start=1):
            ws.cell(i, k, v)
    wb.save(d / OUT)


def _h12_solve(d: Path) -> None:
    wb = load_workbook(d / "in.xlsx")
    ws = wb["Sales"]
    for i, (n, u, p) in enumerate(_h12_order(), start=2):
        ws.cell(i, 1, n)
        ws.cell(i, 2, u)
        ws.cell(i, 3, p)
        ws.cell(i, 4, f"=B{i}*C{i}")
    wb.save(d / OUT)


HARD_TASKS: list[Task] = [
    Task("H01_insert_rows_refs", "Insert rows, keep every reference correct",
         "In in.xlsx (sheet 'Ledger'), insert two new entries as new rows directly after row 5 so they become rows "
         "6 and 7: Freight 125.50 and Insurance 80.25 (Item in column A, Amount in column B). Shift the existing "
         "rows down. The Total row and every formula on the 'Report' sheet must still be correct afterwards and "
         "keep working if amounts change." + SUFFIX,
         ("integrity", "formula", "values"), ("formulas", "preserve_existing"), _h01_build, _h01_check, _h01_solve),
    Task("H02_csv_ids_as_text", "CSV import keeping identifier text exactly",
         "Convert parts.csv into an Excel workbook with one sheet named 'Parts' (header in row 1 with the CSV's header "
         "names exactly as written, same column order). "
         "part_no and zip are identifiers: keep them exactly as written in the CSV (as text, leading zeros and all). "
         "Store qty as whole numbers and unit_price as numbers formatted with 2 decimals (0.00)." + SUFFIX,
         ("integrity", "values", "formatting"), ("csv_tsv", "read_write_xlsx"), _h02_build, _h02_check, _h02_solve,
         ("parts.csv",)),
    Task("H03_cross_sheet_unordered", "Cross-sheet totals across differently ordered sheets",
         "in.xlsx has sheets 'Q1 Sales' and 'Q2 Sales' (Region, Revenue). Add a sheet named 'H1 Summary' with header "
         "Region / H1 Revenue in row 1, the regions in the same order as 'Q1 Sales' in A2:A6, and in B2:B6 formulas "
         "giving each region's Q1 + Q2 revenue. Put 'Total' in A7 and a SUM formula in B7. Do not change the "
         "quarter sheets." + SUFFIX,
         ("integrity", "formula", "values"), ("formulas",), _h03_build, _h03_check, _h03_solve),
    Task("H04_extend_name_validation_cf", "Append rows and extend name, dropdown and highlight",
         "In in.xlsx (sheet 'Staff'), append these three people as rows 12-14 (Name, Dept, Salary): Kai, Sales, "
         "112000; Lane, Ops, 67000; Morgan, Finance, 84000. Then extend the defined name StaffNames to the fixed "
         "range Staff!$A$2:$A$14, and extend the Dept dropdown (data validation) and the salary highlight "
         "(conditional formatting) so they cover exactly the data rows 2-14. Do not change anything else."
         + SUFFIX,
         ("integrity", "values", "formula", "formatting"), ("preserve_existing", "data_validation_cf"),
         _h04_build, _h04_check, _h04_solve),
    Task("H05_text_dates_us", "Convert mixed text dates to real dates",
         "In in.xlsx (sheet 'Shipments'), columns B (Shipped) and C (Delivered) hold dates as text in mixed formats. "
         "Slash dates are US style (month/day/year). Convert every one to a real Excel date formatted yyyy-mm-dd, "
         "then add a header 'Days in transit' in D1 and, in D2:D6, formulas computing Delivered minus Shipped."
         + SUFFIX,
         ("integrity", "values", "formatting", "formula"), ("formatting", "formulas"),
         _h05_build, _h05_check, _h05_solve),
    Task("H06_edit_styled_sheet", "Edit a styled price list without losing its styling",
         "In in.xlsx (sheet 'Prices'), change the price of Widget to 19.99 and add a new item in row 9: Gizmo, price "
         "7.50, qty 40, with a Value formula like the rows above. Keep everything else exactly as it is: the merged "
         "title, fonts, header fill, currency formats (the new row must match), column widths, frozen panes and the "
         "existing formulas." + SUFFIX,
         ("integrity", "values", "formula", "formatting"), ("preserve_existing", "formatting"),
         _h06_build, _h06_check, _h06_solve),
    Task("H07_commission_tiers", "Tiered commission from a rates table",
         "In in.xlsx, sheet 'Reps' lists each rep's Sales (column B, rows 2-9) and sheet 'Rates' holds commission "
         "tiers (Min sales, Rate). A rep earns the rate of the highest tier whose Min sales is less than or equal to "
         "their Sales, applied to all of their sales. Add the header 'Commission' in C1 and, in C2:C9, formulas "
         "that compute each rep's commission from the 'Rates' table (they must keep working if a rate in 'Rates' "
         "changes). Put 'Total' in A10 and a SUM formula of the commissions in C10. Format C2:C10 as #,##0.00. Do not "
         "change the 'Rates' sheet." + SUFFIX,
         ("integrity", "formula", "values", "formatting"), ("formulas",), _h07_build, _h07_check, _h07_solve),
    Task("H08_messy_number_text", "Turn messy amount text into real numbers",
         "In in.xlsx, sheet 'Raw', column B (B2:B11) holds amounts typed as text. Replace each one with a real "
         "number: remove thousands separators, currency symbols and spaces; parentheses mean negative; a trailing % "
         "means percent (12.5% is 0.125); 'n/a' or a lone '-' means no value, so leave that cell empty. Format the "
         "amounts as #,##0.00 (the percent one may use a percent format instead). Then put 'Total' in A12 and a SUM "
         "formula of B2:B11 in B12. Do not change column A." + SUFFIX,
         ("integrity", "values", "formatting", "formula"), ("read_write_xlsx", "formatting"),
         _h08_build, _h08_check, _h08_solve),
    Task("H09_unmerge_fill_down", "Flatten a merged report, dropping subtotals",
         "In in.xlsx, sheet 'Report' groups product lines by region using merged cells, with a Subtotal row after "
         "each region and a Grand total row. Add a new sheet named 'Flat' with the header Region, Product, Units in "
         "A1:C1 and, from row 2, one row per product line of 'Report' in the same order, with the region written on "
         "EVERY row and no merged cells. Leave out the Subtotal and Grand total rows. Units must be numbers. Put "
         "'Total units' in E1 and a SUM formula over the Units column in F1. Do not change the 'Report' sheet."
         + SUFFIX,
         ("integrity", "values", "formatting", "formula"), ("read_write_xlsx", "preserve_existing"),
         _h09_build, _h09_check, _h09_solve),
    Task("H10_grow_excel_table", "Add rows to an Excel table and keep it whole",
         "In in.xlsx, sheet 'Orders' holds an Excel table named OrdersTbl (A1:D8; Amount = Qty x Price as a "
         "formula). Add these orders as new rows 9-11 of that table (Order, Qty, Price): SO-108, 6, 14.75; SO-109, 2, "
         "199.99; SO-110, 10, 3.20, each with the same Amount formula as the rows above. The table itself must grow "
         "to cover A1:D11, and the 'Total amount' on sheet 'Summary' must include the new rows. Do not change "
         "anything else." + SUFFIX,
         ("integrity", "values", "formula", "formatting"), ("preserve_existing", "formulas"),
         _h10_build, _h10_check, _h10_solve),
    Task("H11_error_free_formulas", "Formulas that never show an Excel error",
         "In in.xlsx, sheet 'Sales' has Code, Revenue and Cost in rows 2-8. Fill D2:D8 (Margin %) with formulas for "
         "(Revenue - Cost) / Revenue that show 0 when Revenue is 0, formatted 0.0%, and E2:E8 (Unit price) with "
         "formulas that look up each Code's Price on sheet 'Products' and show the text Not found when the code is "
         "not there. No cell may show an Excel error, and the formulas must keep working when the data change. Do "
         "not change anything else." + SUFFIX,
         ("integrity", "formula", "formatting"), ("formulas",), _h11_build, _h11_check, _h11_solve),
    Task("H12_sort_rows_with_formulas", "Sort rows that hold formulas",
         "In in.xlsx, sheet 'Sales' has Rep, Units, Price and Revenue with data in rows 2-9 and a Total row in row "
         "10. Sort the data rows by Revenue, largest first. Each rep's Units and Price must stay together, and every "
         "Revenue cell must remain a formula multiplying its OWN row's Units and Price. The Total row must stay in "
         "row 10 and keep totalling all data rows." + SUFFIX,
         ("integrity", "values", "formula"), ("formulas", "preserve_existing"), _h12_build, _h12_check, _h12_solve),
]

NAIVE: dict[str, Callable[[Path], None]] = {
    "H01_insert_rows_refs": _h01_naive, "H02_csv_ids_as_text": _h02_naive, "H03_cross_sheet_unordered": _h03_naive,
    "H04_extend_name_validation_cf": _h04_naive, "H05_text_dates_us": _h05_naive, "H06_edit_styled_sheet": _h06_naive,
    "H07_commission_tiers": _h07_naive, "H08_messy_number_text": _h08_naive, "H09_unmerge_fill_down": _h09_naive,
    "H10_grow_excel_table": _h10_naive, "H11_error_free_formulas": _h11_naive,
    "H12_sort_rows_with_formulas": _h12_naive,
}

PHASE6_IDS: tuple[str, ...] = tuple(t.id for t in HARD_TASKS[:6])  # the frozen phase-6 suite (P6.7/P6.8)
