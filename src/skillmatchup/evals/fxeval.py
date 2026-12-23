"""Safe, deterministic evaluator for a subset of Excel formulas.

Never uses Python eval/exec (THREAT_MODEL T8, criterion P2.3). Anything outside
the supported subset raises `Unsupported` - the checker then reports the check
as "unsupported", never a guessed value.
"""

from __future__ import annotations

import datetime as _dt
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import Token
from openpyxl.utils.cell import column_index_from_string, get_column_letter, range_boundaries
from openpyxl.worksheet.formula import ArrayFormula

_PLAIN = re.compile(r"[A-Za-z0-9 ]*")

class Unsupported(Exception):
    """Formula uses a feature outside the evaluator's subset."""


class _Deferred:
    """An argument that could not be evaluated, kept until it is actually needed (XLOOKUP if_not_found)."""

    def __init__(self, exc: Exception) -> None:
        self.exc = exc


class _Omitted:
    """A syntactically omitted XLOOKUP argument (`,,`), distinct from a reference to an empty cell (None)."""


_OMITTED = _Omitted()


class ExcelError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class RangeVal:
    values: tuple[Any, ...]
    width: int = 1  # columns; values are row-major
    cells: tuple[tuple[str, str], ...] = ()  # (sheet, coord) of each value, when it came from a reference

    def rows(self) -> list[tuple[Any, ...]]:
        w = max(1, self.width)
        return [self.values[i:i + w] for i in range(0, len(self.values), w)]


_REF = re.compile(r"^(?:(?P<sheet>'[^']+'|[A-Za-z0-9_.]+)!)?(?P<ref>\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)$",
                  re.I)  # Excel references and sheet names are case-insensitive
_COLRANGE = re.compile(r"^(?:(?P<sheet>'[^']+'|[A-Za-z0-9_.]+)!)?(?P<ref>\$?[A-Z]{1,3}:\$?[A-Z]{1,3})$", re.I)


_NUMTEXT = re.compile(r"^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$")


def _num(v: Any) -> float:
    if isinstance(v, ExcelError):
        raise v
    if v is None:
        return 0.0
    if v == "":  # empty TEXT (e.g. a ="" cell) is not a number: Excel gives #VALUE! (QA loop-6 QA3-3)
        raise ExcelError("#VALUE!")
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):  # only text Excel itself parses as a number (no 'inf', 'nan', '1_000')
        if not _NUMTEXT.match(v):
            if re.search(r"\d", v) and re.search(r"[A-Za-z\s/:\-]", v.strip()):
                # digits mixed with letters, spaces or date separators ("1 Jan 2020", "Jan 1", "12:00"): Excel may
                # read it as a date/time - not judged (B3-10, audit Q8-B-3)
                raise Unsupported(f"date/time-like text coercion {v!r}")
            if re.search(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|mon|tue|wed|thu|fri|sat|sun)", v):
                raise Unsupported(f"date-like text coercion {v!r}")
            if re.match(r"^\s*[-+(]?\s*[$\u20ac\u00a3]?\s*[\d.,]+\s*%?\s*\)?\s*$", v) and re.search(r"\d", v):
                raise Unsupported(f"locale/currency/percent text coercion {v!r}")  # Excel may coerce it
            raise ExcelError("#VALUE!")
        return float(v)
    raise Unsupported(f"non-numeric value {type(v).__name__}")


def _absolute_only(name: str, ref: str) -> str:
    """A defined name whose reference is relative (no `$` on a row or column) moves with the calling cell in
    Excel; that is not modelled, so it is never judged (audit Q8-E-4)."""
    body = re.sub(r"'(?:[^']|'')*'!|[A-Za-z_][\w.]*!", "", ref)
    cells = re.findall(r"(\$?)[A-Za-z]{1,3}(\$?)\d+", body)
    cols = re.findall(r"(\$?)[A-Za-z]{1,3}:(\$?)[A-Za-z]{1,3}(?!\d)", body)
    if any(not a or not b for a, b in cells + cols):
        raise Unsupported(f"relative defined name {name!r} ({ref})")
    return ref


def _shape(r: RangeVal) -> tuple[int, int]:
    return len(r.rows()), max(1, r.width)


def _flat(args: list[Any]) -> list[Any]:
    out: list[Any] = []
    for a in args:
        if isinstance(a, RangeVal):
            out.extend(a.values)
        else:
            out.append(a)
    return out


def _numeric_text_hit(v: Any) -> bool:
    if isinstance(v, bool):
        raise Unsupported("criteria over logical cells")
    if isinstance(v, str) and _NUMTEXT.match(v):
        raise Unsupported("numeric criteria against numeric text")  # Excel's rule is not modelled (B3-8)
    return False


def _criteria(crit: Any) -> Callable[[Any], bool]:
    if isinstance(crit, bool):
        raise Unsupported("logical criteria")
    if isinstance(crit, RangeVal):  # a range as the criteria (audit Q8-E-3): one cell is that cell's value
        if len(crit.values) != 1:
            raise Unsupported("a multi-cell range as criteria (spill / implicit intersection)")
        crit = crit.values[0]
        if isinstance(crit, bool):
            raise Unsupported("logical criteria")
    if crit is None:  # a blank criteria cell: Excel's rule differs by function (audit Q8-B-1)
        raise Unsupported("blank criteria cell")
    if isinstance(crit, ExcelError):
        raise crit
    if isinstance(crit, (int, float)):  # a number is compared as that number, not its 15-digit text (Q8-E-2)
        want = float(crit)
        return lambda v: (isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) == want) or (
            _numeric_text_hit(v))
    s = _fmt(crit) if isinstance(crit, (int, float)) else str(crit)  # 5 and "5" are the same criterion (B3-8)
    m = re.match(r"^(<=|>=|<>|<|>|=)?(.*)$", s)
    assert m
    op, rhs = m.group(1) or "=", m.group(2)
    if any(ch in rhs for ch in "*?~"):
        raise Unsupported("wildcard criteria")
    rnum: float | None = float(rhs) if _NUMTEXT.match(rhs) else None  # never '1_0' / 'nan' / 'inf'
    if rnum is None and re.search(r"\d", rhs) and (
            re.match(r"^\s*[-+(]?\s*[$\u20ac\u00a3]?\s*[\d.,]+\s*%?\s*\)?\s*$", rhs)  # 50%, 1,000, $5
            or re.search(r"\d\s*[/:\-]\s*\d", rhs)  # 1/1/2020, 12:00, 2020-01-01
            or re.search(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", rhs)):
        raise Unsupported(f"criteria Excel may read as a number/date {rhs!r}")  # audit Q8-D-4
    if s == "=":  # a bare "=" matches only truly empty cells, not ="" text (audit Q8-D-6)
        return lambda v: v is None
    if s == "<>":  # ...and a bare "<>" is its complement: every cell that is not truly empty (audit Q8-E-7)
        return lambda v: v is not None

    def test(v: Any) -> bool:
        if rnum is not None and isinstance(v, (int, float)) and not isinstance(v, bool):
            a, b = float(v), rnum
            return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
        if rnum is not None and isinstance(v, str) and _NUMTEXT.match(v):
            raise Unsupported("numeric criteria against numeric text")  # Excel's rule is not modelled (B3-8)
        if isinstance(v, bool):
            raise Unsupported("criteria over logical cells")
        if rnum is None and op not in ("=", "<>"):
            raise Unsupported("text comparison criteria")
        sv = "" if v is None else str(v)
        if op == "=":
            return sv.lower() == rhs.lower()
        if op == "<>":
            return sv.lower() != rhs.lower()
        return False

    return test


class Evaluator:
    def __init__(self, wb: Any) -> None:
        self.wb = wb
        self._cache: dict[tuple[str, str], Any] = {}
        self._stack: set[tuple[str, str]] = set()

    # ---- references -------------------------------------------------
    def _sheet(self, name: str | None, default: str) -> Any:
        n = default if name is None else name.strip("'")
        real = {x.lower(): x for x in self.wb.sheetnames}.get(n.lower())
        if real is None:
            raise ExcelError("#REF!")
        return self.wb[real]

    def _sheet_name(self, name: str) -> str:
        return str(self._sheet(name, name).title)

    def cell_value(self, sheet: str, coord: str) -> Any:
        key = (sheet, coord.replace("$", "").upper())
        if key in self._cache:
            return self._cache[key]
        if key in self._stack:
            raise Unsupported("circular reference")
        ws = self._sheet(sheet, sheet)
        raw = ws[key[1]].value
        if isinstance(raw, ArrayFormula):  # a t="array" formula (audit Q8-E-5): one cell evaluates as usual
            if str(raw.ref or key[1]).replace("$", "").upper() not in (key[1], f"{key[1]}:{key[1]}"):
                raise Unsupported(f"multi-cell array formula at {key[1]}")
            raw = raw.text if str(raw.text or "").startswith("=") else f"={raw.text}"
        if isinstance(raw, str) and raw.startswith("="):
            self._stack.add(key)
            try:
                val = self.evaluate(raw, sheet)
            except ZeroDivisionError as e:  # never an untyped crash: map to Excel errors / Unsupported
                raise ExcelError("#DIV/0!") from e
            except OverflowError as e:
                raise ExcelError("#NUM!") from e
            except RecursionError as e:  # a long dependency chain: not judged, never a scored failure (B3-11)
                raise Unsupported("dependency chain too deep") from e
            except (IndexError, TypeError, ValueError, ArithmeticError) as e:  # incl. decimal.InvalidOperation
                raise Unsupported(f"cannot evaluate {raw!r}: {type(e).__name__}") from e
            finally:
                self._stack.discard(key)
        elif isinstance(raw, str) and ws[key[1]].data_type == "e":
            val = ExcelError(raw)  # a typed error cell (#N/A, #REF!, ...) is an error value, not text
        elif isinstance(raw, (_dt.datetime, _dt.date, _dt.time, _dt.timedelta)):
            # a real date/time cell is a serial number in Excel; not modelled here, so never judged (audit Q8-C-1)
            raise Unsupported(f"date/time cell {key[1]}")
        else:
            val = raw
        if val is None and isinstance(raw, str) and raw.startswith("="):
            val = 0.0  # a formula that resolves to an empty cell shows 0 in Excel, and is not blank (QA2-4)
        self._cache[key] = val
        return val

    def _resolve_ref(self, text: str, cur: str) -> Any:
        m = _REF.match(text)
        if m:
            sheet = m.group("sheet")
            ref = m.group("ref").replace("$", "").upper()
            sname = self._sheet_name(cur if sheet is None else sheet.strip("'"))
            if ":" not in ref:
                return self.cell_value(sname, ref)
            c_a, r_a, c_b, r_b = range_boundaries(ref)  # B13:B2 is B2:B13 in Excel (audit Q8-E-1)
            min_col, max_col = min(int(c_a), int(c_b)), max(int(c_a), int(c_b))
            min_row, max_row = min(int(r_a), int(r_b)), max(int(r_a), int(r_b))
            vals = []
            where = []
            for r in range(int(min_row), int(max_row) + 1):
                for c in range(int(min_col), int(max_col) + 1):
                    vals.append(self.cell_value(sname, f"{get_column_letter(c)}{r}"))
                    where.append((sname, f"{get_column_letter(c)}{r}"))
            return RangeVal(tuple(vals), int(max_col) - int(min_col) + 1, tuple(where))
        m = _COLRANGE.match(text)
        if m:
            sheet = m.group("sheet")
            sname = self._sheet_name(cur if sheet is None else sheet.strip("'"))
            ws = self._sheet(sname, cur)
            a, b = m.group("ref").replace("$", "").upper().split(":")
            c1, c2 = sorted((column_index_from_string(a), column_index_from_string(b)))  # B:A is A:B
            vals = []
            where = []
            for r in range(1, ws.max_row + 1):
                for c in range(c1, c2 + 1):
                    vals.append(self.cell_value(sname, f"{get_column_letter(c)}{r}"))
                    where.append((sname, f"{get_column_letter(c)}{r}"))
            return RangeVal(tuple(vals), c2 - c1 + 1, tuple(where))
        dn = self._defined_name(text, cur)
        if dn is not None:
            return self._resolve_ref(dn, cur)
        if text.startswith("#"):
            raise ExcelError(text)
        raise Unsupported(f"reference {text!r}")

    def _defined_name(self, name: str, cur: str | None = None) -> str | None:
        for ws in self.wb.worksheets:  # a sheet-scoped name (audit Q8-D-5): Excel prefers it on its own sheet
            local = getattr(ws, "defined_names", {})
            hit = next((v for k, v in local.items() if k.upper() == name.upper()), None) if local else None
            if hit is not None:
                if ws.title == cur:
                    return _absolute_only(name, str(hit.attr_text))
                raise Unsupported(f"name {name!r} is also scoped to sheet {ws.title!r}")
        names = self.wb.defined_names
        dn = names.get(name) if hasattr(names, "get") else None
        if dn is None:
            return None
        return _absolute_only(name, str(dn.attr_text))

    # ---- parsing ----------------------------------------------------
    def evaluate(self, formula: str, sheet: str) -> Any:
        try:
            tokens = [t for t in Tokenizer(formula).items if t.type != Token.WSPACE]
        except Exception as e:  # tokenizer raises on malformed formulas
            raise Unsupported(f"tokenize: {e}") from e
        saved = (getattr(self, "_toks", None), getattr(self, "_pos", 0), getattr(self, "_cur", sheet))
        self._toks = tokens
        self._pos = 0
        self._cur = sheet
        try:
            try:
                val = self._expr(0)
            except ExcelError as e:
                return e
            if self._pos != len(tokens):
                raise Unsupported("trailing tokens")
        finally:
            self._toks, self._pos, self._cur = saved  # type: ignore[assignment]
        if isinstance(val, RangeVal):
            if len(val.values) == 1:
                return val.values[0]
            raise Unsupported("range result")
        if isinstance(val, float) and (math.isinf(val) or math.isnan(val)):
            return ExcelError("#NUM!")  # no evaluation ever yields inf/nan
        return val

    _BIN = {
        "=": 1, "<>": 1, "<": 1, ">": 1, "<=": 1, ">=": 1,
        "&": 2, "+": 3, "-": 3, "*": 4, "/": 4, "^": 5,
    }

    def _peek(self) -> Token | None:
        return self._toks[self._pos] if self._pos < len(self._toks) else None

    def _next(self) -> Token:
        t = self._toks[self._pos]
        self._pos += 1
        return t

    def _expr(self, min_prec: int) -> Any:
        left = self._unary()
        while True:
            t = self._peek()
            if t is None or t.type != Token.OP_IN or t.value not in self._BIN:
                break
            prec = self._BIN[t.value]
            if prec < min_prec:
                break
            self._next()
            right = self._expr(prec + 1)  # Excel evaluates every binary operator left to right, including ^
            left = self._binop(t.value, left, right)
        return left

    def _unary(self) -> Any:
        t = self._peek()
        if t is not None and t.type == Token.OP_PRE:
            self._next()
            v = self._unary()
            return -_num(v) if t.value == "-" else v  # Excel's unary + leaves the value as it is (audit Q8-C-2)
        v = self._primary()
        t = self._peek()
        if t is not None and t.type == Token.OP_POST and t.value == "%":
            self._next()
            v = _num(v) / 100.0
        return v

    def _primary(self) -> Any:
        t = self._next()
        if t.type == Token.OPERAND:
            if t.subtype == Token.NUMBER:
                return float(t.value)
            if t.subtype == Token.TEXT:
                return t.value[1:-1].replace('""', '"')
            if t.subtype == Token.LOGICAL:
                return t.value.upper() == "TRUE"
            if t.subtype == Token.ERROR:
                raise ExcelError(t.value)
            return self._resolve_ref(t.value, self._cur)
        if t.type == Token.PAREN and t.subtype == Token.OPEN:
            v = self._expr(0)
            close = self._next()
            if close.type != Token.PAREN:
                raise Unsupported("paren")
            return v
        if t.type == Token.FUNC and t.subtype == Token.OPEN:
            name = t.value[:-1].upper().removeprefix("_XLFN.")
            args: list[Any] = []
            lazy: list[tuple[int, int]] = []
            if name in ("IF", "IFERROR", "IFNA"):
                return self._lazy_func(name)
            nt = self._peek()
            if nt is not None and nt.type == Token.FUNC and nt.subtype == Token.CLOSE:
                self._next()
            else:
                while True:
                    nt = self._peek()
                    if nt is not None and ((nt.type == Token.SEP and nt.subtype == Token.ARG) or
                                           (nt.type == Token.FUNC and nt.subtype == Token.CLOSE)):
                        if name not in ("XLOOKUP", "VLOOKUP", "MATCH"):
                            raise Unsupported(f"{name} with an omitted argument")
                        # omitted argument: Excel treats it as missing/FALSE/0; XLOOKUP must tell "omitted" from
                        # "a reference to an empty cell" (an empty if_not_found cell gives 0, not #N/A: audit Q8-2)
                        args.append(_OMITTED if name == "XLOOKUP" else None)
                    else:
                        start = self._pos
                        try:
                            args.append(self._expr(0))
                        except ExcelError as e:  # an error is a VALUE of this argument; resume at its end (B3-1)
                            args.append(e)
                            self._pos = start
                            self._skip_arg()
                        except Unsupported as e:
                            if not (name == "XLOOKUP" and len(args) == 3):
                                raise
                            args.append(_Deferred(e))  # only needed if the key is not found (QA2-9)
                            self._skip_arg()
                    sep = self._next()
                    if sep.type == Token.FUNC and sep.subtype == Token.CLOSE:
                        break
                    if not (sep.type == Token.SEP and sep.subtype == Token.ARG):
                        raise Unsupported("function args")
            del lazy
            try:
                r = self._call(name, args)
            except OverflowError as e:  # an overflow is Excel's #NUM! VALUE, so ISERROR/IFERROR see it (B3-9)
                raise ExcelError("#NUM!") from e
            if isinstance(r, float) and (math.isinf(r) or math.isnan(r)):
                raise ExcelError("#NUM!")
            return r
        raise Unsupported(f"token {t.type}:{t.value}")

    def _skip_arg(self) -> None:
        depth = 0
        while True:
            t = self._peek()
            if t is None:
                raise Unsupported("unterminated")
            if depth == 0 and (
                (t.type == Token.SEP and t.subtype == Token.ARG)
                or (t.type == Token.FUNC and t.subtype == Token.CLOSE)
            ):
                return
            if t.subtype == Token.OPEN:
                depth += 1
            elif t.subtype == Token.CLOSE:
                depth -= 1
            self._next()

    def _lazy_func(self, name: str) -> Any:
        def arg() -> Any:
            start = self._pos
            try:
                return self._expr(0), None
            except ExcelError as e:  # the error may be raised mid-argument: skip the WHOLE argument from its start
                self._pos = start    # so the next separator is the real one (battery B3-1)
                self._skip_arg()
                return None, e

        def sep() -> bool:
            s = self._next()
            return bool(s.type == Token.FUNC and s.subtype == Token.CLOSE)

        if name in ("IFERROR", "IFNA"):
            v, err = arg()
            sep()
            e = err if err is not None else (v if isinstance(v, ExcelError) else None)
            if e is None or (name == "IFNA" and e.code != "#N/A"):
                if e is not None:
                    self._skip_arg()
                    self._next()
                    raise e
                self._skip_arg()
                self._next()
                return v
            fb, err2 = arg()
            self._next()
            if err2:
                raise err2
            return fb
        # IF
        cond, err = arg()
        if err:
            raise err
        closed = sep()
        if isinstance(cond, str) and cond.upper() not in ("TRUE", "FALSE"):  # "" too (audit Q8-D-8)
            raise ExcelError("#VALUE!")
        truthy = bool(_num(cond)) if not isinstance(cond, str) else cond.upper() == "TRUE"
        if closed:
            raise Unsupported("IF arity")
        if truthy:
            v, err = arg()
            if self._next().type == Token.SEP:
                self._skip_arg()
                self._next()
        else:
            self._skip_arg()
            if sep():
                return False
            v, err = arg()
            self._next()
        if err:
            raise err
        return v

    def _binop(self, op: str, a: Any, b: Any) -> Any:
        if isinstance(a, RangeVal) or isinstance(b, RangeVal):
            raise Unsupported("array arithmetic")
        for v in (a, b):  # errors propagate through every operator, including & and comparisons
            if isinstance(v, ExcelError):
                raise v
        if op == "&":
            return ("" if a is None else _fmt(a)) + ("" if b is None else _fmt(b))
        if op in ("=", "<>", "<", ">", "<=", ">="):
            if isinstance(a, bool) != isinstance(b, bool) and None not in (a, b):
                raise Unsupported("comparison of logical with non-logical value")
            if a is None:  # a blank compares as "" against text and as 0 against numbers
                a = "" if isinstance(b, str) else 0.0
            if b is None:
                b = "" if isinstance(a, str) else 0.0
            x2: Any
            y2: Any
            if isinstance(a, str) != isinstance(b, str):  # Excel orders every number before every text
                x2, y2 = (0, 1) if isinstance(b, str) else (1, 0)
            elif isinstance(a, str) and isinstance(b, str):
                if op not in ("=", "<>") and not (_PLAIN.fullmatch(a) and _PLAIN.fullmatch(b)):
                    raise Unsupported("text ordering beyond letters/digits/space (Excel collation)")  # B3-10
                x2, y2 = a.lower(), b.lower()
            else:
                x2, y2 = _num(a), _num(b)
            return {"=": x2 == y2, "<>": x2 != y2, "<": x2 < y2, ">": x2 > y2, "<=": x2 <= y2, ">=": x2 >= y2}[op]
        x, y = _num(a), _num(b)
        if op in ("+", "-", "*"):
            r = x + y if op == "+" else x - y if op == "-" else x * y
            if math.isinf(r) or math.isnan(r):
                raise ExcelError("#NUM!")  # Excel never yields inf
            return r
        if op == "/":
            if y == 0:
                raise ExcelError("#DIV/0!")
            q = x / y
            if math.isinf(q) or math.isnan(q):
                raise ExcelError("#NUM!")  # 1E308/1E-10: Excel shows #NUM!, never inf
            return q
        if op == "^":
            if x == 0 and y == 0:
                raise ExcelError("#NUM!")  # Excel: 0^0 is #NUM! (B3-10)
            if x == 0 and y < 0:
                raise ExcelError("#DIV/0!")
            if x < 0 and not float(y).is_integer():
                raise ExcelError("#NUM!")
            try:
                r = x**y
            except OverflowError as e:
                raise ExcelError("#NUM!") from e
            if isinstance(r, complex) or math.isinf(r):
                raise ExcelError("#NUM!")
            return r
        raise Unsupported(op)

    _IS = ("ISBLANK", "ISERROR", "ISERR", "ISNA", "ISNUMBER", "ISTEXT")

    def _call(self, name: str, args: list[Any]) -> Any:
        if name in self._IS:  # information functions: an error argument is a VALUE here, not propagated
            if len(args) != 1:
                raise Unsupported(f"{name} arity")
            a = args[0]
            if isinstance(a, RangeVal):
                if len(a.values) != 1:
                    raise Unsupported(f"{name} of a multi-cell range")
                a = a.values[0]
            if name == "ISBLANK":  # only a truly empty cell; ="" is text, not blank
                return a is None
            if name == "ISERROR":
                return isinstance(a, ExcelError)
            if name == "ISERR":
                return isinstance(a, ExcelError) and a.code != "#N/A"
            if name == "ISNA":
                return isinstance(a, ExcelError) and a.code == "#N/A"
            if name == "ISNUMBER":
                return isinstance(a, (int, float)) and not isinstance(a, bool)
            return isinstance(a, str)  # ISTEXT
        if name in ("COUNT", "COUNTA") and any(isinstance(a, ExcelError) for a in args):
            # Excel: COUNT ignores error-value arguments, COUNTA counts them (B3-10)
            errs = [a for a in args if isinstance(a, ExcelError)]
            rest = [a for a in args if not isinstance(a, ExcelError)]
            base = self._call(name, rest) if rest else 0.0
            return float(base) + (len(errs) if name == "COUNTA" else 0)
        for i, a in enumerate(args):
            if isinstance(a, ExcelError) and not (name == "XLOOKUP" and i == 3):
                raise a
        if name == "N":  # number -> itself, TRUE/FALSE -> 1/0, text and blank -> 0 (errors propagate above)
            if len(args) != 1:
                raise Unsupported("N arity")
            n0 = args[0]
            if isinstance(n0, RangeVal):
                if len(n0.values) != 1:
                    raise Unsupported("N of a multi-cell range")
                n0 = n0.values[0]
            if isinstance(n0, bool):
                return 1.0 if n0 else 0.0
            return float(n0) if isinstance(n0, (int, float)) else 0.0
        if name == "INT":
            if len(args) != 1:
                raise Unsupported("INT arity")
            a0 = args[0]
            if isinstance(a0, RangeVal):
                if len(a0.values) != 1:
                    raise Unsupported("INT of a multi-cell range")
                a0 = a0.values[0]
            return float(math.floor(_num(a0)))
        if name in ("SUM", "AVERAGE", "MIN", "MAX", "SUMPRODUCT", "SUBTOTAL"):
            for v in _flat(args):  # Excel propagates errors found inside ranges
                if isinstance(v, ExcelError):
                    raise v
            for a in args:  # direct scalar args: text/bool are coerced by Excel; not modelled
                if not isinstance(a, RangeVal) and isinstance(a, (str, bool)):
                    raise Unsupported(f"{name} with a direct text/logical argument")
        def nums() -> list[float]:
            return [float(v) for v in _flat(args) if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if name == "SUM":
            for v in _flat(args):
                if isinstance(v, ExcelError):
                    raise v
            return math.fsum(nums())
        if name == "AVERAGE":
            n = nums()
            if not n:
                raise ExcelError("#DIV/0!")
            return math.fsum(n) / len(n)
        if name == "MIN":
            return min(nums(), default=0.0)
        if name == "MAX":
            return max(nums(), default=0.0)
        if name == "COUNT":
            if any(not isinstance(a, RangeVal) and isinstance(a, (str, bool)) for a in args):
                raise Unsupported("COUNT with a direct text/logical argument")
            return float(len(nums()))
        if name == "COUNTA":
            if any(v == "" for v in _flat(args)):  # ="" counts in Excel; a value alone cannot tell
                raise Unsupported("COUNTA over empty-text cells")
            return float(sum(1 for v in _flat(args) if v not in (None, "")))
        if name == "ABS":
            return abs(_num(args[0]))
        if name == "ROUND":
            if len(args) != 2:
                raise Unsupported("ROUND arity")
            from decimal import ROUND_HALF_UP, Decimal, localcontext
            x, d = _num(args[0]), int(_num(args[1]))
            if d > 30:  # beyond double precision: rounding changes nothing
                return x
            if d < -330:
                return 0.0
            # Excel rounds the decimal representation half away from zero (ROUND(1.005,2) = 1.01)
            with localcontext() as ctx:
                ctx.prec = 400  # enough digits for any double at any kept d, so quantize never fails
                return float(Decimal(repr(x)).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP))
        if name in ("SUMIF", "COUNTIF"):
            rng = args[0]
            if not isinstance(rng, RangeVal):
                raise Unsupported(f"{name} range")
            test = _criteria(args[1])
            if name == "COUNTIF":
                return float(sum(1 for v in rng.values if test(v)))
            srng = args[2] if len(args) > 2 else rng
            if not isinstance(srng, RangeVal) or _shape(srng) != _shape(rng):  # Excel resizes it (Q8-D-3)
                raise Unsupported("SUMIF sum_range shape")
            for v, sv in zip(rng.values, srng.values, strict=True):
                if isinstance(sv, ExcelError) and test(v):
                    raise sv
                if isinstance(sv, bool) and test(v):
                    raise Unsupported("SUMIF over logical sum cells")  # SUMIF and SUMIFS must agree (B3-8)
            return math.fsum(
                float(s) for v, s in zip(rng.values, srng.values, strict=True)
                if test(v) and isinstance(s, (int, float))
            )
        if name == "SUMIFS":
            if len(args) < 3 or len(args) % 2 == 0:
                raise Unsupported("SUMIFS arity")
            srng = args[0]
            pairs = [(args[i], _criteria(args[i + 1])) for i in range(1, len(args), 2)]
            if not isinstance(srng, RangeVal) or any(not isinstance(r, RangeVal) for r, _ in pairs):
                raise Unsupported("SUMIFS range shape")
            if any(_shape(r) != _shape(srng) for r, _ in pairs):
                raise ExcelError("#VALUE!")  # different dimensions (audit Q8-D-3)
            hit = [i for i in range(len(srng.values)) if all(t(r.values[i]) for r, t in pairs)]
            for i in hit:
                if isinstance(srng.values[i], ExcelError):
                    raise srng.values[i]
            return math.fsum(float(srng.values[i]) for i in hit
                             if isinstance(srng.values[i], (int, float)) and not isinstance(srng.values[i], bool))
        if name == "SUBTOTAL":
            fn_raw = int(_num(args[0]))
            if not (1 <= fn_raw <= 11 or 101 <= fn_raw <= 111):
                raise ExcelError("#VALUE!")  # audit Q8-D-7
            for rg in args[1:]:  # Excel skips nested SUBTOTAL cells, and 10x forms skip hidden rows (audit Q8-B-2)
                if not isinstance(rg, RangeVal) or not rg.cells:
                    raise Unsupported("SUBTOTAL of a non-range argument")
                for sh, coord in rg.cells:
                    ws = self._sheet(sh, sh)
                    raw = ws[coord].value
                    if isinstance(raw, str) and "SUBTOTAL(" in raw.upper().replace(" ", ""):
                        raise Unsupported("SUBTOTAL over nested SUBTOTAL cells")
                    # 10x forms skip hidden rows; every form skips rows a filter hid (audit Q8-C-3)
                    filtered = bool(ws.auto_filter.ref) or any(  # a Table's filter counts too (audit Q8-D-2)
                        getattr(t, "autoFilter", None) is not None for t in ws.tables.values())
                    if ws.row_dimensions[ws[coord].row].hidden and (fn_raw >= 100 or filtered):
                        raise Unsupported("SUBTOTAL(10x) over hidden rows")
            fn = fn_raw % 100
            sub = {9: "SUM", 1: "AVERAGE", 2: "COUNT", 3: "COUNTA", 4: "MAX", 5: "MIN"}.get(fn)
            if sub is None:
                raise Unsupported(f"SUBTOTAL({fn})")
            return self._call(sub, args[1:])
        if name == "SUMPRODUCT":
            rs = [a for a in args if isinstance(a, RangeVal)]
            if len(rs) != len(args):
                raise Unsupported("SUMPRODUCT shape")
            if len({_shape(r) for r in rs}) != 1:
                raise ExcelError("#VALUE!")  # different dimensions (audit Q8-D-3)
            total = 0.0
            for i in range(len(rs[0].values)):
                p = 1.0
                for r in rs:  # Excel treats text, logicals and blanks inside SUMPRODUCT arrays as 0
                    v = r.values[i]
                    p *= float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
                total += p
            return total
        if name in _LOOKUPS:
            return self._lookup(name, args)
        raise Unsupported(f"function {name}")

    def _lookup(self, name: str, args: list[Any]) -> Any:
        """Exact-match lookups and simple date/product helpers. Approximate matching, wildcards and array results
        are Unsupported (never guessed)."""
        def scalar(a: Any) -> Any:
            if isinstance(a, RangeVal):
                if len(a.values) != 1:
                    raise Unsupported(f"{name} with a multi-cell scalar argument")
                return a.values[0]
            return a

        def exact(mode: Any) -> bool:
            """True for exact match; False for ascending approximate match (VLOOKUP TRUE / MATCH 1)."""
            m = scalar(mode)
            if m is None or isinstance(m, bool) and not m or (isinstance(m, (int, float)) and m == 0):
                return True
            if (isinstance(m, bool) and m) or (isinstance(m, (int, float)) and not isinstance(m, bool) and m == 1):
                return False
            raise Unsupported(f"{name} match mode {m!r}")

        def isnum(v: Any) -> bool:
            return isinstance(v, (int, float)) and not isinstance(v, bool)

        def approx(key: Any, cells: tuple[Any, ...]) -> int:
            """Largest value <= key in an ASCENDING numeric vector (Excel's binary search). Text keys, non-numeric
            or unsorted vectors are Unsupported: Excel's result there depends on its search order (never guessed)."""
            key = scalar(key)
            if isinstance(key, bool):
                raise Unsupported(f"{name} approximate match on a logical value")  # audit Q8-1: never guessed
            if isinstance(key, str) and len(key) > 255:
                raise ExcelError("#VALUE!")  # Excel: lookup_value longer than 255 characters
            vals = list(cells)
            # trailing TRUE blanks (a range running past the table) are skipped; for a numeric key Excel also skips
            # text, so a trailing "" formula result may go too - for a TEXT key "" is a value that sorts first
            while vals and (vals[-1] is None or (vals[-1] == "" and not isinstance(key, str))):
                vals.pop()
            if isnum(key) and vals and all(isnum(v) for v in vals):
                ks: list[Any] = [float(v) for v in vals]
                k: Any = float(key)
            elif isinstance(key, str) and vals and all(isinstance(v, str) and v for v in vals) \
                    and all(_PLAIN.fullmatch(v) for v in [key, *vals]):
                # plain ASCII letters/digits/spaces only: there Excel's collation is case-insensitive code order
                ks, k = [v.casefold() for v in vals], key.casefold()
            else:
                raise Unsupported(f"{name} approximate match on mixed/blank data")
            if any(a > b for a, b in zip(ks, ks[1:], strict=False)):
                raise Unsupported(f"{name} approximate match on an unsorted range")
            hit = -1
            for i, v in enumerate(ks):
                if v <= k:
                    hit = i
            if hit < 0:
                raise ExcelError("#N/A")
            return hit

        def nearest(key: Any, cells: tuple[Any, ...], mode: int) -> int:
            """XLOOKUP match_mode -1 (exact or next smaller) / 1 (exact or next larger), any order; first on ties."""
            key = scalar(key)
            if not isnum(key) or not all(isnum(v) or v is None for v in cells):
                raise Unsupported("XLOOKUP next smaller/larger on text")
            best = -1
            for i, v in enumerate(cells):
                if v is None:
                    continue
                ok = float(v) <= float(key) if mode == -1 else float(v) >= float(key)
                better = best < 0 or (float(v) > float(cells[best]) if mode == -1 else float(v) < float(cells[best]))
                if ok and better:
                    best = i
            if best < 0:
                raise ExcelError("#N/A")
            return best

        def find(key: Any, cells: tuple[Any, ...], limit_255: bool = True) -> int:
            key = scalar(key)
            if limit_255 and isinstance(key, str) and len(key) > 255:
                raise ExcelError("#VALUE!")  # VLOOKUP/MATCH/LOOKUP: lookup_value over 255 chars (XLOOKUP has no limit)
            if isinstance(key, str) and any(ch in key for ch in "*?~"):
                raise Unsupported(f"{name} wildcard")
            for i, v in enumerate(cells):
                if isinstance(key, bool) or isinstance(v, bool):  # TRUE/FALSE match only TRUE/FALSE (audit Q8-1)
                    if isinstance(key, bool) and isinstance(v, bool) and key == v:
                        return i
                    continue
                if isinstance(key, str) and isinstance(v, str) and key.lower() == v.lower():
                    return i
                if isinstance(key, (int, float)) and not isinstance(key, bool) and isinstance(v, (int, float)) \
                        and not isinstance(v, bool) and float(key) == float(v):
                    return i
            raise ExcelError("#N/A")

        if name == "PRODUCT":
            if any(not isinstance(a, RangeVal) and isinstance(a, (str, bool)) for a in args):
                raise Unsupported("PRODUCT with a direct text/logical argument")
            for v in _flat(args):
                if isinstance(v, ExcelError):
                    raise v
            ns = [float(v) for v in _flat(args) if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if not ns:
                return 0.0
            p = 1.0
            for x in ns:
                p *= x
            return p
        if name == "DAYS":
            if len(args) != 2:
                raise Unsupported("DAYS arity")
            a, b = int(_num(scalar(args[0]))), int(_num(scalar(args[1])))
            if a < 0 or b < 0:
                raise ExcelError("#NUM!")
            return float(a - b)
        if name == "DATEDIF":
            if len(args) != 3 or str(scalar(args[2])).upper() != "D":
                raise Unsupported("DATEDIF unit")
            a, b = int(_num(scalar(args[0]))), int(_num(scalar(args[1])))
            if a > b or a < 0:
                raise ExcelError("#NUM!")
            return float(b - a)
        if name == "VLOOKUP":
            if len(args) not in (3, 4) or not isinstance(args[1], RangeVal):
                raise Unsupported("VLOOKUP shape")
            ex = exact(args[3] if len(args) == 4 else True)
            rows = args[1].rows()
            col = int(_num(scalar(args[2])))
            if col < 1:  # Excel: #VALUE! below 1, #REF! past the table (audit Q8-L2-1)
                raise ExcelError("#VALUE!")
            if col > args[1].width:
                raise ExcelError("#REF!")
            first = tuple(r[0] for r in rows)
            return rows[find(args[0], first) if ex else approx(args[0], first)][col - 1]
        if name == "MATCH":
            if len(args) not in (2, 3) or not isinstance(args[1], RangeVal):
                raise Unsupported("MATCH shape")
            ex = exact(args[2] if len(args) == 3 else 1)
            rows = args[1].rows()
            vec = args[1].values if args[1].width == 1 or len(rows) == 1 else None
            if vec is None:
                raise Unsupported("MATCH over a 2-D range")
            return float((find(args[0], vec) if ex else approx(args[0], vec)) + 1)
        if name == "LOOKUP":
            if len(args) != 3 or not isinstance(args[1], RangeVal) or not isinstance(args[2], RangeVal) or \
                    len(args[1].values) != len(args[2].values):
                raise Unsupported("LOOKUP form")
            return args[2].values[approx(args[0], args[1].values)]
        if name == "INDEX":
            if len(args) not in (2, 3) or not isinstance(args[0], RangeVal):
                raise Unsupported("INDEX shape")
            rows = args[0].rows()
            r = int(_num(scalar(args[1])))
            c = int(_num(scalar(args[2]))) if len(args) == 3 else 1
            if len(args) == 2 and len(rows) == 1:  # a single row: the index is a column
                r, c = 1, r
            elif len(args) == 2 and args[0].width > 1:
                raise Unsupported("INDEX of a 2-D range without a column (array result)")
            if r < 0 or c < 0:
                raise ExcelError("#VALUE!")  # a negative index (audit Q8-E-8)
            if r == 0 or c == 0:
                raise Unsupported("INDEX with row/column 0 (whole-row/column array)")
            if r < 1 or c < 1 or r > len(rows) or c > args[0].width:
                raise ExcelError("#REF!")
            return rows[r - 1][c - 1]
        if name == "XLOOKUP":
            if len(args) < 3 or not isinstance(args[1], RangeVal) or not isinstance(args[2], RangeVal):
                raise Unsupported("XLOOKUP shape")
            if args[0] is _OMITTED:
                raise Unsupported("XLOOKUP with an omitted lookup value")
            mm = scalar(args[4]) if len(args) > 4 and args[4] is not _OMITTED else 0
            if mm not in (0, None, -1, 1) or isinstance(mm, bool):
                raise Unsupported("XLOOKUP match mode")
            if len(args) > 5:
                raise Unsupported("XLOOKUP search mode")
            lk, rt = args[1], args[2]
            lk_col, lk_row = lk.width == 1, len(lk.rows()) == 1
            if not (lk_col or lk_row):  # Excel: lookup_array must be ONE row or column (audit Q8-L3-1)
                raise ExcelError("#VALUE!")
            # the return array runs the same way with the same length (a column needs the same number of ROWS)
            same_way = (lk_col and rt.width == 1 and len(rt.rows()) == len(lk.rows())) or \
                (lk_row and len(rt.rows()) == 1 and rt.width == lk.width)
            if not same_way:
                if rt.width > 1 and len(rt.rows()) > 1:
                    raise Unsupported("XLOOKUP returning a row/column of a 2-D range")
                raise ExcelError("#VALUE!")
            try:
                i = find(args[0], args[1].values, limit_255=False) if mm in (0, None) else \
                    nearest(args[0], args[1].values, int(mm))
                return args[2].values[i]
            except ExcelError as e:
                if e.code != "#N/A":  # if_not_found replaces only "not found", never an argument error
                    raise
                if len(args) > 3 and args[3] is not _OMITTED:  # an omitted if_not_found (,,) is #N/A as in Excel
                    fb = args[3]  # an EMPTY cell stays blank, like a found empty cell (audit Q8-L3-3)
                    if isinstance(fb, _Deferred):
                        raise fb.exc from None
                    if isinstance(fb, ExcelError):
                        raise fb from None
                    return scalar(fb)
                raise
        raise Unsupported(f"function {name}")


_LOOKUPS = ("VLOOKUP", "MATCH", "INDEX", "XLOOKUP", "LOOKUP", "PRODUCT", "DAYS", "DATEDIF")


def _fmt(v: Any) -> str:
    """Text form of a value as Excel's & shows it (numbers to 15 significant digits)."""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        if float(v).is_integer() and abs(v) < 1e15:
            return str(int(v))
        out = f"{float(v):.15g}"
        if "e" in out:
            raise Unsupported("scientific-notation text formatting")
        return out
    return str(v)


def evaluate_cell(wb: Any, sheet: str, coord: str) -> Any:
    """Evaluate one cell of a workbook loaded with data_only=False."""
    return Evaluator(wb).cell_value(sheet, coord)
