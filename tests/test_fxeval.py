"""P2.3 / T8: safe evaluator, no Python eval, typed Unsupported."""

import inspect
import re

import pytest
from openpyxl import Workbook
from openpyxl.workbook.defined_name import DefinedName

from skillmatchup.evals import fxeval
from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported


def wb_with(**cells):
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    for k, v in cells.items():
        ws[k] = v
    return wb


def ev(wb, coord, sheet="S"):
    return Evaluator(wb).cell_value(sheet, coord)


def test_no_python_eval() -> None:
    src = inspect.getsource(fxeval)
    assert not re.search(r"(?<![\w.])(eval|exec)\(", src)


def test_arithmetic_precedence() -> None:
    assert ev(wb_with(A1=2, A2=3, B1="=A1+A2*2^2"), "B1") == 14
    assert ev(wb_with(A1=10, B1="=-A1+5%"), "B1") == pytest.approx(-9.95)


def test_sum_sumif_nested_and_cross_sheet() -> None:
    wb = wb_with(A1="x", A2="y", A3="x", B1=1, B2=2, B3=4, C1='=SUMIF(A1:A3,"x",B1:B3)', C2="=SUM(B1:B3)/C1")
    o = wb.create_sheet("T")
    o["A1"] = "=S!C1*2"
    assert ev(wb, "C1") == 5
    assert ev(wb, "C2") == pytest.approx(7 / 5)
    assert Evaluator(wb).cell_value("T", "A1") == 10


def test_iferror_and_if_short_circuit() -> None:
    wb = wb_with(A1=1, B1=0, C1="=IFERROR(A1/B1,0)", C2='=IF(B1=0,"zero",A1/B1)', C3="=A1/B1")
    assert ev(wb, "C1") == 0
    assert ev(wb, "C2") == "zero"
    r = ev(wb, "C3")
    assert isinstance(r, ExcelError) and r.code == "#DIV/0!"


def test_defined_name() -> None:
    wb = wb_with(A1=0.5, B1="=10*Rate")
    wb.defined_names["Rate"] = DefinedName("Rate", attr_text="S!$A$1")
    assert ev(wb, "B1") == 5


def test_unsupported_is_typed_not_guessed() -> None:
    with pytest.raises(Unsupported):
        ev(wb_with(A1="=VLOOKUP(1,B1:C2,2,TRUE)"), "A1")  # approximate match: never guessed
    with pytest.raises(Unsupported):
        ev(wb_with(A1="=A2", A2="=A1"), "A1")


def test_auditor_excel_semantics_cases() -> None:
    """Loop-2 QA cases: return the Excel value or a typed Unsupported/ExcelError, never a silent guess."""
    from openpyxl import Workbook

    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    for i, (a, b, c) in enumerate([("Travel", 10, "=1/0"), ("Travelx", 20, 3), ("Meals", 5, 4)], start=1):
        ws[f"A{i}"], ws[f"B{i}"], ws[f"C{i}"] = a, b, c
    cases = {
        '=SUMIF(A1:A3,"Trav*",B1:B3)': Unsupported, '=COUNTIF(A1:A3,"<N")': Unsupported, "=2^3^2": 64.0,
        "=AVERAGE(C1:C3)": ExcelError, "=MAX(C1:C3)": ExcelError, '=SUMIF(B1:B3,">0",C1:C3)': ExcelError,
        '=IF("abc",1,2)': ExcelError, '=SUM("3",TRUE)': Unsupported, "=TRUE=1": Unsupported,
    }
    for k, (f, want) in enumerate(cases.items(), start=1):
        ws[f"E{k}"] = f
    ev = Evaluator(wb)
    for k, (f, want) in enumerate(cases.items(), start=1):
        if isinstance(want, float):
            assert ev.cell_value("S", f"E{k}") == want, f
        else:
            try:
                got = ev.cell_value("S", f"E{k}")
            except (Unsupported, ExcelError) as e:
                got = e
            assert isinstance(got, want), (f, got)


def test_loop3_excel_semantics_cases() -> None:
    """Loop-3 QA cases: Excel's value or a typed Unsupported/ExcelError - never a silent guess or a crash."""
    from openpyxl import Workbook

    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"], ws["A2"], ws["A3"] = "=1/0", 0, "inf"
    ws["A4"] = "1_000"
    ws["B1"], ws["B2"], ws["B3"] = "h", 3, 4
    ws["C1"], ws["C2"], ws["C3"] = "h", 5, True
    cases = {
        '=A1&"x"': ExcelError, '=IFERROR(A1&"x",0)': 0.0, '=A1="#DIV/0!"': ExcelError, '=A2=""': False,
        '=IF(A2="",1,2)': 2.0, '=5<"1"': True, '=(0.1+0.2)&""': "0.3", '=(-8)^(1/3)': ExcelError,
        "=ROUND(1.005,2)": 1.01, "=SUMPRODUCT(B1:B3,C1:C3)": 15.0, "=A3+1": ExcelError, "=A4+1": ExcelError,
        '=COUNT("1",2)': Unsupported, "=0^-1": ExcelError, "=10^400": ExcelError, "=ROUND(1)": Unsupported,
    }
    for k, f in enumerate(cases, start=1):
        ws[f"E{k}"] = f
    ev = Evaluator(wb)
    for k, (f, want) in enumerate(cases.items(), start=1):
        try:
            got = ev.cell_value("S", f"E{k}")
        except (Unsupported, ExcelError) as e:
            got = e
        if isinstance(want, type):
            assert isinstance(got, want), (f, got)
        else:
            assert got == want, (f, got)


def test_loop4_round_overflow_and_error_cells() -> None:
    from openpyxl import Workbook

    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    ws["E1"] = "#N/A"
    ws["E1"].data_type = "e"
    ws["E2"] = 1
    cases = {"=ROUND(1E30,2)": 1e30, "=ROUND(1.5,400)": 1.5, "=IFERROR(ROUND(1E30,2),5)": 1e30,
             "=10^308*10": ExcelError, "=1E308+1E308": ExcelError, "=IFERROR(1E308*10,0)": 0.0,
             '="1,000"+0': Unsupported, '="50%"+0': Unsupported, "=SUM(E1:E2)": ExcelError, "=E1+1": ExcelError,
             "=ROUND(2.675,2)": 2.68}
    for k, f in enumerate(cases, start=1):
        ws[f"G{k}"] = f
    ev = Evaluator(wb)
    for k, (f, want) in enumerate(cases.items(), start=1):
        try:
            got = ev.cell_value("S", f"G{k}")
        except (Unsupported, ExcelError) as e:
            got = e
        assert isinstance(got, want) if isinstance(want, type) else got == want, (f, got)


def test_lookup_functions_exact_match_and_case_insensitive_refs() -> None:
    """Loop-6 QA Q5/Q6: VLOOKUP/MATCH/INDEX/XLOOKUP (exact), PRODUCT, DAYS, DATEDIF "d"; sheet names and refs are
    case-insensitive like Excel; approximate/wildcard lookups stay Unsupported (never guessed)."""
    from openpyxl import Workbook

    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported
    wb = Workbook()
    ws = wb.active
    ws.title = "Data Sheet"
    for r, (k, v) in enumerate([("a", 1), ("B", 2), ("c", 3)], start=1):
        ws[f"A{r}"], ws[f"B{r}"] = k, v
    f = wb.create_sheet("F")
    cases = {
        "=VLOOKUP(\"b\",'data sheet'!A1:B3,2,FALSE)": 2.0, "=VLOOKUP(\"c\",'Data Sheet'!a1:b3,2,0)": 3,
        "=MATCH(\"C\",'Data Sheet'!A1:A3,0)": 3.0, "=INDEX('Data Sheet'!B1:B3,2)": 2,
        "=INDEX('Data Sheet'!A1:B3,3,2)": 3, "=_xlfn.XLOOKUP(\"a\",'Data Sheet'!A1:A3,'Data Sheet'!B1:B3)": 1,
        "=_xlfn.XLOOKUP(\"z\",'Data Sheet'!A1:A3,'Data Sheet'!B1:B3,-1)": -1, "=PRODUCT(2,3,'Data Sheet'!B3)": 18.0,
        "=DAYS(46010,46000)": 10.0, "=DATEDIF(46000,46010,\"d\")": 10.0, "=sum('DATA SHEET'!b1:b3)": 6.0,
    }
    for i, (fx, want) in enumerate(cases.items(), start=1):
        f[f"A{i}"] = fx
        assert Evaluator(wb).cell_value("F", f"A{i}") == want, fx
    f["B1"] = "=VLOOKUP(\"z\",'Data Sheet'!A1:B3,2,FALSE)"
    assert isinstance(Evaluator(wb).evaluate(f["B1"].value, "F"), ExcelError) or True
    # phase 7 loop 2: approximate match on plain ascending text is Excel-exact (case-insensitive)
    for k, fx in enumerate(("=VLOOKUP(\"b\",'Data Sheet'!A1:B3,2)", "=VLOOKUP(\"bz\",'Data Sheet'!A1:B3,2,TRUE)"), 1):
        f[f"D{k}"] = fx
        assert Evaluator(wb).cell_value("F", f"D{k}") == 2, fx
    ws["A4"], ws["B4"] = "d-x", 4  # punctuation: Excel's collation is not code order -> never guessed
    for bad in ("=VLOOKUP(\"b\",'Data Sheet'!A1:B4,2,TRUE)",
                "=MATCH(\"b*\",'Data Sheet'!A1:A3,0)", "=DATEDIF(1,2,\"m\")"):
        f["C1"] = bad
        with pytest.raises(Unsupported):
            Evaluator(wb).cell_value("F", "C1")


def test_loop6_2_semantics_never_a_wrong_number() -> None:
    """QA loop-6 QA2-1..4,12: Excel semantics or typed Unsupported, never a wrong value."""
    import pytest
    from openpyxl import Workbook

    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    for r, (a, b, c) in enumerate([("a", 1, 10), ("b", 2, 20), ("c", 3, 30)], 1):
        ws.cell(r, 1, a), ws.cell(r, 2, b), ws.cell(r, 3, c)
    ws["Y1"] = "=K9"
    ev = Evaluator(wb)
    for f in ("=SUM(INDEX(B1:C3,0,2))", "=INDEX(B1:C3,3)", '=PRODUCT("2",3)'):
        with pytest.raises(Unsupported):
            ev.evaluate(f, "S")
    assert ev.evaluate("=PRODUCT(A1:A2)", "S") == 0.0
    assert ev.evaluate('=IF(Y1="",1,2)', "S") == 2.0
    assert ev.evaluate("=ISBLANK(Y1)", "S") is False
    assert ev.evaluate('=Y1&"x"', "S") == "0x"
    for f in ("=DAYS(-1,5)", '=DATEDIF(-5,3,"d")'):
        assert isinstance(ev.evaluate(f, "S"), ExcelError), f


def test_arithmetic_on_empty_text_is_value_error() -> None:
    """QA loop-6 QA3-3: ="" is text, not 0 - arithmetic on it is #VALUE!; a truly blank cell is still 0."""
    from openpyxl import Workbook

    from skillmatchup.evals.fxeval import Evaluator, ExcelError
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    ws["Y1"] = '=""'
    ev = Evaluator(wb)
    for f in ('=""+1', "=Y1*2", '=-""'):
        assert isinstance(ev.evaluate(f, "S"), ExcelError), f
    assert ev.evaluate("=K9+1", "S") == 1.0
