"""Deterministic workbook checks. Families: formula, values, formatting, integrity."""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .fxeval import Evaluator, ExcelError, Unsupported

FAMILIES = ("formula", "values", "formatting", "integrity")
MAX_XLSX_BYTES = 20_000_000


class GraderError(Exception):
    """The grading process did not start, was killed or ran out of time: says nothing about the skill."""


@dataclass
class CheckResult:
    name: str
    family: str
    ok: bool
    detail: str = ""
    unsupported: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "family": self.family, "ok": self.ok, "detail": self.detail,
                "unsupported": self.unsupported}


class Ctx:
    """Lazily loaded views of an output workbook."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._wb: Any = None
        self._ev: Evaluator | None = None

    @property
    def wb(self) -> Any:
        if self._wb is None:
            self._wb = load_workbook(self.path, data_only=False)
        return self._wb

    @property
    def ev(self) -> Evaluator:
        if self._ev is None:
            self._ev = Evaluator(self.wb)
        return self._ev

    def value(self, sheet: str, coord: str) -> Any:
        return self.ev.cell_value(sheet, coord)

    def zip_names(self) -> list[str]:
        with zipfile.ZipFile(self.path) as z:
            return z.namelist()

    def zip_text(self, name: str) -> str:
        with zipfile.ZipFile(self.path) as z:
            return z.read(name).decode("utf-8", errors="replace")


def close(a: Any, b: float, tol: float = 1e-6) -> bool:
    return isinstance(a, (int, float)) and not isinstance(a, bool) and abs(float(a) - b) <= tol * max(1, abs(b))


def is_formula(v: Any) -> bool:
    from openpyxl.worksheet.formula import ArrayFormula
    return (isinstance(v, str) and v.startswith("=")) or isinstance(v, ArrayFormula)  # audit Q8-E-5


def formula_text(v: Any) -> str:
    from openpyxl.worksheet.formula import ArrayFormula
    if isinstance(v, ArrayFormula):
        t = str(v.text or "")
        return t if t.startswith("=") else "=" + t
    return str(v)


# ---------------- generic check builders ----------------

def integrity(ctx: Ctx, required_sheets: list[str]) -> list[CheckResult]:
    p = ctx.path
    if not p.exists():
        return [CheckResult("output_exists", "integrity", False, "no output file")]
    if p.stat().st_size > MAX_XLSX_BYTES:
        return [CheckResult("size_limit", "integrity", False, "output too large")]
    if not zipfile.is_zipfile(p):
        return [CheckResult("zip_valid", "integrity", False, "not a zip container")]
    with zipfile.ZipFile(p) as z:
        bad = z.testzip()
        names = set(z.namelist())
    res = [CheckResult("zip_valid", "integrity", bad is None, f"bad member {bad}" if bad else "")]
    parts = {"[Content_Types].xml", "xl/workbook.xml"}
    res.append(CheckResult("ooxml_parts", "integrity", parts <= names, str(sorted(parts - names))))
    try:
        sheets = ctx.wb.sheetnames
        res.append(CheckResult("openpyxl_loads", "integrity", True))
    except Exception as e:  # any load failure is a failed check, not a crash
        return [*res, CheckResult("openpyxl_loads", "integrity", False, type(e).__name__)]
    missing = [s for s in required_sheets if s not in sheets]
    res.append(CheckResult("sheets_present", "integrity", not missing, f"missing {missing}" if missing else ""))
    return res


def value_check(ctx: Ctx, name: str, sheet: str, coord: str, expected: Any, tol: float = 1e-6) -> CheckResult:
    try:
        got = ctx.value(sheet, coord)
    except Unsupported as e:
        return CheckResult(name, "values", False, f"unsupported: {e}", unsupported=True)
    except (KeyError, ExcelError) as e:
        return CheckResult(name, "values", False, f"error {e}")
    if isinstance(got, ExcelError):
        return CheckResult(name, "values", False, f"{sheet}!{coord} -> {got.code}")
    if isinstance(expected, float) or (isinstance(expected, int) and not isinstance(expected, bool)):
        ok = close(got, float(expected), tol)
    else:
        ok = got == expected
    return CheckResult(name, "values", ok, "" if ok else f"{sheet}!{coord}: expected {expected!r}, got {got!r}")


def _norm_formula(f: str, own_sheet: str) -> str:
    """One spelling for pattern checks (audit Q8-D-1): upper case, no `$`, no whitespace outside string literals,
    no quotes around sheet names, no qualifier naming the formula's own sheet. `=SUM(Sales!B2:B11)` on Sales,
    `=SUBTOTAL(9, B2:B11)` and `=B5*'Inputs'!$B$1` match the same patterns as their plain spellings."""
    parts = re.split(r'("(?:[^"]|"")*")', f)  # odd items are string literals: kept as written
    out = []
    for i, part in enumerate(parts):
        if i % 2:
            out.append(part.upper())
            continue
        part = re.sub(r"\s+", "", part).replace("$", "")
        part = re.sub(r"'((?:[^']|'')+)'!", lambda m: m.group(1).replace("''", "'").replace(" ", "") + "!", part)
        own = re.escape(own_sheet.replace(" ", "")) + "!"
        part = re.sub(rf"(?i)(?<![A-Za-z0-9_.]){own}", "", part)
        out.append(part.upper())
    return "".join(out)


def formula_check(ctx: Ctx, name: str, sheet: str, coord: str, pattern: str = "") -> CheckResult:
    try:
        raw = ctx.wb[sheet][coord].value
    except KeyError:
        return CheckResult(name, "formula", False, f"sheet {sheet} missing")
    if not is_formula(raw):
        return CheckResult(name, "formula", False, f"{sheet}!{coord} is not a formula (hardcoded {raw!r})")
    if pattern and not re.search(pattern, _norm_formula(formula_text(raw), sheet)):
        return CheckResult(name, "formula", False, f"{sheet}!{coord}={raw} does not match /{pattern}/")
    return CheckResult(name, "formula", True)


def unchanged_check(ctx: Ctx, name: str, sheet: str, original: dict[str, Any], family: str = "formula") -> CheckResult:
    try:
        ws = ctx.wb[sheet]
    except KeyError:
        return CheckResult(name, family, False, f"sheet {sheet} missing")
    diffs = []
    for coord, val in original.items():
        got = ws[coord].value
        if isinstance(val, float) and isinstance(got, (int, float)):
            if abs(float(got) - val) > 1e-9:
                diffs.append(coord)
        elif got != val:
            diffs.append(coord)
    return CheckResult(name, family, not diffs, f"changed: {diffs[:5]}" if diffs else "")


def aggregate(name: str, family: str, parts: list[CheckResult]) -> CheckResult:
    """One check over many cells. A definite failure anywhere fails it; otherwise, if any cell could not be
    evaluated (Unsupported) the aggregate is `unsupported` (excluded from the score => INCONCLUSIVE), never wrong."""
    bad = [p.name for p in parts if not p.ok and not p.unsupported]
    if bad or not parts:
        return CheckResult(name, family, False, f"bad {bad[:6]}" if bad else "no cells")
    unsup = [p for p in parts if p.unsupported]
    if unsup:
        return CheckResult(name, family, False, f"unsupported: {unsup[0].detail}"[:200], unsupported=True)
    return CheckResult(name, family, True)


def score(results: list[CheckResult]) -> tuple[int, int, float]:
    """(passed, total, ratio). Any integrity failure scores the run 0: a corrupt or
    incomplete workbook is a failed task, whatever else happens to pass. Checks flagged `unsupported` (the safe
    evaluator cannot compute them) are excluded from the ratio and counted separately; the decision rule then
    returns INCONCLUSIVE instead of penalising a possibly-correct skill."""
    if any(r.family == "integrity" and not r.ok for r in results):
        return sum(1 for r in results if r.ok), max(len(results), 1), 0.0
    scored = [r for r in results if not r.unsupported]  # un-evaluable checks are reported, never scored
    passed = sum(1 for r in scored if r.ok)
    if not scored:
        return 0, 1, 0.0
    return passed, len(scored), passed / len(scored)
