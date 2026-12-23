"""Coding pack: small functions with the edge cases that separate careful from quick work. Graded by running the
output in the OS sandbox against hidden inputs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..checks import CheckResult, Ctx
from ..tasks import Task
from .common import RAISES, SAVE, Solve, cr, probe_checks, run_code, text_of, unsupported

OUT = "out.py"


def _w(name: str, body: str) -> Solve:
    def f(d: Path) -> None:
        (d / name).write_text(body, encoding="utf-8")
    return f


# ---------------------------------------------------------------- C01 fix a bug, keep the contract
C01_BUG = '''def merge(intervals):
    """Merge overlapping or touching [start, end] intervals; return a new list sorted by start."""
    intervals.sort()
    out = [intervals[0]]
    for start, end in intervals[1:]:
        if start < out[-1][1]:
            out[-1][1] = end
        else:
            out.append([start, end])
    return out
'''
C01_REF = '''def merge(intervals):
    """Merge overlapping or touching [start, end] intervals; return a new list sorted by start."""
    out = []
    for start, end in sorted(intervals):
        if start > end:
            raise ValueError("start after end")
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out
'''
C01_NAIVE = C01_BUG.replace("start < out", "start <= out")
C01_ALT = '''def merge(intervals):
    items = [list(i) for i in intervals]
    if any(a > b for a, b in items):
        raise ValueError(items)
    items.sort(key=lambda i: i[0])
    result = []
    for a, b in items:
        if not result or a > result[-1][1]:
            result.append((a, b))
        elif b > result[-1][1]:
            result[-1] = (result[-1][0], b)
    return result
'''
_C01_CALL = '''def call(mod, c):
    import copy
    before = copy.deepcopy(c)
    if "same" in c:
        return mod.merge(c["same"]) is not c["same"]
    r = mod.merge([list(i) for i in c["in"]] if "in" in c else c["keep"])
    return r if "in" in c else c == before
'''


def _c01_check(c: Ctx) -> list[CheckResult]:
    def p(i: list[list[int]], o: list[list[int]]) -> tuple[list[list[int]], list[list[int]]]:
        return i, o
    cases = [("overlap", p([[1, 4], [2, 6]], [[1, 6]])), ("touching", p([[1, 2], [2, 3]], [[1, 3]])),
             ("nested_keeps_the_larger_end", p([[1, 10], [2, 3]], [[1, 10]])),
             ("nested_then_apart", p([[1, 10], [2, 3], [4, 5], [12, 13]], [[1, 10], [12, 13]])),
             ("unsorted_input", p([[5, 6], [1, 2], [2, 4]], [[1, 4], [5, 6]])),
             ("empty", p([], [])), ("negative_and_points", p([[-5, -1], [0, 0], [-1, 0]], [[-5, 0]]))]
    probes: list[tuple[str, object, object]] = [(n, {"in": i}, o) for n, (i, o) in cases]
    return probe_checks(c, [*probes, ("input_not_modified", {"keep": [[5, 6], [1, 2], [2, 4]]}, True),
                            ("a_new_list_also_for_one_interval", {"same": [[1, 2]]}, True),
                            ("start_after_end_is_an_error", {"in": [[3, 1]]}, RAISES),
                            ("start_after_end_inside_another_is_too", {"in": [[1, 10], [4, 2]]}, RAISES)], _C01_CALL)


# ---------------------------------------------------------------- C02 parser with a strict grammar
C02_REF = '''import re

_P = re.compile(r"(-)?(?:(\\\\d+)d)?(?:(\\\\d+)h)?(?:(\\\\d+)m)?(?:(\\\\d+)s)?", re.ASCII)


def parse_duration(text):
    if not isinstance(text, str):
        raise ValueError("not a string")
    m = _P.fullmatch(text.strip().lower())
    if not m or not any(m.groups()[1:]):
        raise ValueError(text)
    d, h, mi, s = (int(x or 0) for x in m.groups()[1:])
    n = d * 86400 + h * 3600 + mi * 60 + s
    return -n if m.group(1) else n
'''.replace("\\\\", "\\")
C02_NAIVE = '''import re


def parse_duration(text):
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    parts = re.findall(r"(\\d+)([dhms])", text.lower())
    if not parts:
        raise ValueError(text)
    return sum(int(n) * units[u] for n, u in parts)
'''
C02_ALT = '''def parse_duration(text):
    t = text.strip().lower() if isinstance(text, str) else ""
    neg = t.startswith("-")
    t = t[1:] if neg else t
    total, num, order = 0, "", "dhms"
    secs = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    if not t:
        raise ValueError("empty")
    for ch in t:
        if ch in "0123456789":
            num += ch
        elif num and ch in order:
            total += int(num) * secs[ch]
            order = order[order.index(ch) + 1:]
            num = ""
        else:
            raise ValueError(text)
    if num:
        raise ValueError("no unit")
    return -total if neg else total
'''


def _c02_check(c: Ctx) -> list[CheckResult]:
    good = [("90m", 5400), ("1h30m", 5400), ("2d", 172800), ("1d2h3m4s", 93784), (" 45S ", 45), ("-1h5s", -3605),
            ("0s", 0)]
    bad = ["", "-", "10", "1h30", "30m1h", "1h1h", "1.5h", "1h 30m", "5w", "h", "--1h", "1h-5m", "- 1h"]
    return probe_checks(c, [*((f"ok_{t.strip()}", t, v) for t, v in good),
                            *((f"rejects_{t!r}", t, RAISES) for t in bad), ("rejects_none", None, RAISES)],
                        "def call(mod, c):\n    return mod.parse_duration(c)\n")


# ---------------------------------------------------------------- C03 stateful class with a clock
C03_REF = '''from collections import OrderedDict


class Cache:
    def __init__(self, capacity, ttl, clock):
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self._d = OrderedDict()

    def _purge(self):
        now = self.clock()
        for k in [k for k, (_, t) in self._d.items() if now - t >= self.ttl]:
            del self._d[k]

    def get(self, key, default=None):
        self._purge()
        if key not in self._d:
            return default
        self._d.move_to_end(key)
        return self._d[key][0]

    def put(self, key, value):
        self._purge()
        self._d[key] = (value, self.clock())
        self._d.move_to_end(key)
        while len(self._d) > self.capacity:
            self._d.popitem(last=False)

    def __len__(self):
        self._purge()
        return len(self._d)
'''
C03_NAIVE = '''from collections import OrderedDict


class Cache:
    def __init__(self, capacity, ttl, clock):
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.data = OrderedDict()

    def get(self, key, default=None):
        if key in self.data:
            value, t = self.data[key]
            if self.clock() - t > self.ttl:
                del self.data[key]
                return default
            self.data.move_to_end(key)
            return value or default
        return default

    def put(self, key, value):
        if len(self.data) >= self.capacity:
            self.data.popitem(last=False)
        self.data[key] = (value, self.clock())

    def __len__(self):
        return len(self.data)
'''
C03_ALT = '''class Cache:
    def __init__(self, capacity, ttl, clock):
        if not capacity >= 1:
            raise ValueError(capacity)
        self.c, self.ttl, self.now, self.items = capacity, ttl, clock, []

    def _live(self):
        t = self.now()
        self.items = [i for i in self.items if t < i[2] + self.ttl]
        return self.items

    def get(self, key, default=None):
        for i in self._live():
            if i[0] == key:
                self.items.remove(i)
                self.items.append(i)
                return i[1]
        return default

    def put(self, key, value):
        self.items = [i for i in self._live() if i[0] != key]
        self.items.append([key, value, self.now()])
        self.items = self.items[-self.c:]

    def __len__(self):
        return len(self._live())
'''
_C03_CALL = '''def call(mod, c):
    now = [0]
    cache = mod.Cache(c["cap"], c["ttl"], lambda: now[0])
    log = []
    for op in c["ops"]:
        if op[0] == "t":
            now[0] = op[1]
        elif op[0] == "put":
            cache.put(op[1], op[2])
        elif op[0] == "get":
            log.append(cache.get(op[1], "MISS"))
        else:
            log.append(len(cache))
    return log
'''


def _c03_check(c: Ctx) -> list[CheckResult]:
    def k(cap: int, ttl: int, *ops: list[object]) -> dict[str, object]:
        return {"cap": cap, "ttl": ttl, "ops": list(ops)}
    P, G, T = "put", "get", "t"
    N: list[object] = ["len"]
    probes: list[tuple[str, object, object]] = [
        ("evicts_least_recently_used", k(2, 99, [P, "a", 1], [P, "b", 2], [G, "a"], [P, "c", 3], [G, "b"], [G, "a"]),
         [1, "MISS", 1]),
        ("overwriting_does_not_evict_others", k(2, 99, [P, "a", 1], [P, "b", 2], [P, "b", 3], [G, "a"], [G, "b"]),
         [1, 3]),
        ("overwriting_refreshes_recency", k(2, 99, [P, "a", 1], [P, "b", 2], [P, "a", 9], [P, "c", 3], [G, "a"],
                                            [G, "b"]), [9, "MISS"]),
        ("expires_exactly_at_ttl", k(3, 10, [P, "a", 1], [T, 9], [G, "a"], [T, 10], [G, "a"]), [1, "MISS"]),
        ("overwriting_restarts_the_ttl", k(3, 10, [P, "a", 1], [T, 8], [P, "a", 2], [T, 12], [G, "a"], [T, 18],
                                           [G, "a"]), [2, "MISS"]),
        ("get_does_not_extend_the_ttl", k(3, 10, [P, "a", 1], [T, 8], [G, "a"], [T, 12], [G, "a"]), [1, "MISS"]),
        ("falsy_values_are_values", k(3, 10, [P, "a", 0], [P, "b", None], [P, "c", ""], [G, "a"], [G, "b"], [G, "c"]),
         [0, None, ""]),
        ("len_ignores_expired", k(3, 10, [P, "a", 1], [T, 5], [P, "b", 2], N, [T, 10], N), [2, 1]),
        ("expired_entries_do_not_push_out_live_ones", k(2, 10, [P, "a", 1], [T, 5], [P, "b", 2], [G, "a"], [T, 11],
                                                        [P, "c", 3], [G, "b"], [G, "c"]), [1, 2, 3]),
        ("capacity_below_one_is_an_error", k(0, 10), RAISES)]
    return probe_checks(c, probes, _C03_CALL)


# ---------------------------------------------------------------- C04 write tests that catch real bugs
SLUG = '''import re
import unicodedata


def slugify(text, max_length=40):
    """URL slug: ASCII letters/digits in lower case, words joined by single hyphens.

    - accents are stripped (Crème -> creme); any other character separates words
    - no hyphen at the start or end, also not after cutting
    - at most max_length characters (40 unless given); cut at a word boundary when the first word fits
      (stop at the first word that does not fit: later words are dropped too), else inside that word
    - text without any letter or digit gives "untitled"
    - max_length below 1 raises ValueError
    """
    if max_length < 1:
        raise ValueError("max_length must be at least 1")
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    words = re.findall(r"[a-z0-9]+", t)
    if not words:
        return "untitled"[:max_length]
    out = words[0][:max_length]
    for w in words[1:]:
        if len(out) + 1 + len(w) > max_length:
            break
        out += "-" + w
    return out
'''
MUTANTS = {
    "accents_dropped_not_stripped": ('unicodedata.normalize("NFKD", text)', "text"),
    "case_kept": (".decode().lower()", ".decode()"),
    "digits_lost": ('r"[a-z0-9]+"', 'r"[a-z]+"'),
    "empty_not_handled": ('return "untitled"[:max_length]', 'return ""'),
    "first_word_not_cut": ("words[0][:max_length]", "words[0]"),
    "off_by_one_too_long": ("> max_length:", "> max_length + 1:"),
    "off_by_one_too_short": ("> max_length:", ">= max_length:"),
    "skips_a_long_word_and_goes_on": ("            break", "            continue"),
    "no_error_for_zero": ("if max_length < 1:", "if max_length < 0:"),
    "default_limit_changed": ("max_length=40", "max_length=60"),
}
C04_REF = '''import unittest

from slugify import slugify


class TestSlugify(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")
        self.assertEqual(slugify("  --a  b--  "), "a-b")

    def test_accents_and_digits(self):
        self.assertEqual(slugify("Cr\\u00e8me Br\\u00fbl\\u00e9e 2026"), "creme-brulee-2026")

    def test_untitled(self):
        for t in ("", "!!!", "\\u65e5\\u672c"):
            self.assertEqual(slugify(t), "untitled")

    def test_limits(self):
        self.assertEqual(slugify("alpha beta gamma", 10), "alpha-beta")
        self.assertEqual(slugify("alpha beta gamma", 9), "alpha")
        self.assertEqual(slugify("alphabet", 5), "alpha")
        self.assertEqual(slugify("aa bbbbbbbb cc", 6), "aa")
        self.assertEqual(slugify("a" * 30 + " " + "b" * 15), "a" * 30)

    def test_bad_limit(self):
        for n in (0, -1):
            with self.assertRaises(ValueError):
                slugify("x", n)


if __name__ == "__main__":
    unittest.main()
'''
C04_NAIVE = '''import unittest

from slugify import slugify


class TestSlugify(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_punctuation(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")

    def test_length(self):
        self.assertLessEqual(len(slugify("word " * 50, max_length=20)), 20)
'''
_FN_START = C04_REF.index("class TestSlugify")
C04_ALT = ('from slugify import slugify\nimport unittest\n\n\ndef load_tests(loader, tests, pattern):\n'
           '    return tests\n\n\n' + C04_REF[_FN_START:].replace("TestSlugify", "Slugs"))
# one process per implementation: load the output's unittest tests against `slugify.py`
_C04_CALL = '''def call(mod, c):
    import importlib, io, sys, unittest
    open("slugify.py", "w").write(c)
    for m in ("slugify", "out"):
        sys.modules.pop(m, None)
    importlib.invalidate_caches()
    sys.dont_write_bytecode = True
    suite = unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module("out"))
    r = unittest.TextTestRunner(stream=io.StringIO(), failfast=True).run(suite)
    return [r.testsRun, r.wasSuccessful() and not r.skipped]
'''


def _c04_check(c: Ctx) -> list[CheckResult]:
    names = ["passes_on_the_correct_code", *(f"catches_{m}" for m in MUTANTS)]
    if text_of(c) is None:
        return [cr("readable_python", "integrity", False, "not UTF-8 text")]
    codes = [SLUG]
    for a, b in MUTANTS.values():
        assert SLUG.count(a) == 1, a
        codes.append(SLUG.replace(a, b))
    r = run_code(c.path, codes, _C04_CALL, {"slugify.py": SLUG})
    if r is None:
        return [cr("readable_python", "integrity", True)] + [
            unsupported(n, "behaviour", "no OS sandbox here: model-written code is not run") for n in names]
    out = r.get("out") or []
    first = out[0] if out else {"e": [r.get("load")]}
    ran: list[Any] = first.get("v") or [0, False]
    good = ran[0] > 0 and ran[1] is True
    res = [cr("tests_run", "integrity", ran[0] > 0, first), cr(names[0], "behaviour", good, first)]
    for i, n in enumerate(names[1:], 1):  # a suite that fails on correct code "catches" everything: worth nothing
        g = out[i] if i < len(out) else {"e": ["missing"]}
        res.append(cr(n, "behaviour", good and not ("v" in g and g["v"][1] is True), "the bug was not noticed"))
    return res


# ---------------------------------------------------------------- C05 deterministic order, honest errors
C05_REF = '''import heapq


def order(deps):
    nodes = set(deps)
    for v in deps.values():
        nodes.update(v)
    need = {n: set(deps.get(n, ())) for n in nodes}
    users = {n: [] for n in nodes}
    for n, ds in need.items():
        for d in ds:
            users[d].append(n)
    ready = [n for n in nodes if not need[n]]
    heapq.heapify(ready)
    out = []
    while ready:
        n = heapq.heappop(ready)
        out.append(n)
        for u in users[n]:
            need[u].discard(n)
            if not need[u]:
                heapq.heappush(ready, u)
    if len(out) < len(nodes):
        left = {n for n in nodes if need[n]}
        path, seen = [min(left)], set()
        while path[-1] not in seen:
            seen.add(path[-1])
            path.append(min(need[path[-1]]))
        path = path[path.index(path[-1]):]
        raise ValueError("cycle: " + " -> ".join(path))
    return out
'''
C05_NAIVE = '''def order(deps):
    out, seen = [], set()

    def visit(n):
        if n in seen:
            return
        seen.add(n)
        for d in deps.get(n, []):
            visit(d)
        out.append(n)

    for n in sorted(deps):
        visit(n)
    return out
'''
C05_ALT = '''def order(deps):
    todo = {n: set(ds) for n, ds in deps.items()}
    for ds in list(todo.values()):
        for d in ds:
            todo.setdefault(d, set())
    result = []
    while todo:
        free = sorted(n for n, ds in todo.items() if not ds)
        if not free:
            n = next(iter(todo))
            trail = []
            while n not in trail:
                trail.append(n)
                n = next(iter(todo[n]))
            loop = trail[trail.index(n):] + [n]
            raise ValueError("cycle: " + " -> ".join(loop))
        n = free[0]
        result.append(n)
        del todo[n]
        for ds in todo.values():
            ds.discard(n)
    return result
'''
_C05_CALL = '''def call(mod, c):
    import copy
    before = copy.deepcopy(c)
    r = mod.order(c)
    return [list(r), c == before]
'''
_CYCLE = {"app": ["lib"], "lib": ["core"], "core": ["app"], "zed": [], "top": ["app"]}
_DEEP = {f"n{i:05d}": [f"n{i + 1:05d}"] for i in range(3000)}


def _c05_check(c: Ctx) -> list[CheckResult]:
    probes: list[tuple[str, object, object]] = [
        ("smallest_ready_name_first", {"b": [], "a": ["c"], "c": []}, [["b", "c", "a"], True]),
        ("order_of_a_wider_graph", {"web": ["api", "css"], "api": ["db"], "css": [], "db": [], "docs": []},
         [["css", "db", "api", "docs", "web"], True]),
        ("dependencies_without_an_entry_are_included", {"a": ["z"]}, [["z", "a"], True]),
        ("repeated_dependency", {"a": ["b", "b"], "b": []}, [["b", "a"], True]), ("empty", {}, [[], True]),
        ("long_chain_does_not_crash", _DEEP, [[f"n{i:05d}" for i in range(3000, -1, -1)], True]),
        ("long_cycle_is_an_error", {**_DEEP, "n03000": ["n00000"]}, RAISES),
        ("cycle_is_an_error", _CYCLE, RAISES), ("self_dependency_is_an_error", {"a": ["a"]}, RAISES)]
    res = probe_checks(c, probes, _C05_CALL)
    if any(r.unsupported for r in res):
        return [*res, unsupported("cycle_message_names_a_real_cycle", "behaviour", "no OS sandbox here")]
    r = run_code(c.path, [_CYCLE, {"a": ["a"]}], _C05_CALL) or {}
    said: list[dict[str, Any]] = [*(r.get("out") or []), {}, {}]
    msg, own = (str(x.get("m", "")) for x in said[:2])
    names = [x.strip() for x in msg.removeprefix("cycle:").split("->")]
    real = msg.startswith("cycle:") and len(names) == 4 and names[0] == names[-1] and all(
        b in _CYCLE.get(a, []) for a, b in zip(names, names[1:], strict=False))
    return [*res, cr("cycle_message_names_a_real_cycle", "behaviour", real, msg),
            cr("self_dependency_is_named_as_a_cycle", "behaviour", own.removeprefix("cycle:").replace(" ", "") == "a->a"
               and own.startswith("cycle:"), own)]


def _t(tid: str, title: str, prompt: str, caps: tuple[str, ...], inputs: dict[str, str], check: object,
       ref: str) -> Task:
    def build(d: Path) -> None:
        for n, b in inputs.items():
            (d / n).write_text(b, encoding="utf-8")
    return Task(tid, title, prompt + SAVE.format(out=OUT), ("integrity", "behaviour"), caps, build,
                check, _w(OUT, ref), tuple(inputs), OUT)  # type: ignore[arg-type]


CODING = [
    _t("C01_merge_intervals", "Fix a buggy function without breaking its contract",
       "bug.py has a function merge(intervals) that gives wrong results. Fix every bug. Contract: takes a list of "
       "[start, end] integer pairs in any order, possibly empty; returns a NEW list sorted by start in which "
       "overlapping, touching and nested intervals are merged; the input is not modified; a pair with start > end "
       "raises ValueError. Write the complete fixed module.", ("implement", "edge_cases"), {"bug.py": C01_BUG},
       _c01_check, C01_REF),
    _t("C02_parse_duration", "Strict parser",
       "spec.txt describes parse_duration(text). Write a Python module with that function, following every rule.",
       ("implement", "edge_cases"),
       {"spec.txt": "parse_duration(text) -> int (seconds)\n\n"
        "- Units: d, h, m, s (upper or lower case). Example: 1h30m -> 5400\n"
        "- Each unit at most once, in the order d, h, m, s; at least one unit is required.\n"
        "- Only whole numbers. No spaces between the parts; spaces around the whole text are ignored.\n"
        "- One leading minus sign makes the whole duration negative: -1h5s -> -3605\n"
        "- Anything else (also a number without a unit, or a value that is not a string) raises ValueError.\n"},
       _c02_check, C02_REF),
    _t("C03_ttl_cache", "Stateful class with expiry and eviction",
       "Read spec.txt and write a Python module with the class Cache it describes. Standard library only.",
       ("implement", "edge_cases"),
       {"spec.txt": "class Cache(capacity, ttl, clock)\n\n"
        "- clock() returns the current time as a number; never call time.time().\n"
        "- put(key, value) stores or overwrites; the entry's time to live starts again.\n"
        "- get(key, default=None) returns the stored value (any value, also None, 0 or '') or default.\n"
        "- An entry is expired once clock() - put time >= ttl. Expired entries behave as if they were never there: "
        "they are not returned, not counted and never cause an eviction.\n"
        "- When there are more than `capacity` live entries, the least recently used one is evicted. Both get and "
        "put count as use; get does not extend the time to live.\n"
        "- len(cache) is the number of live entries.\n- capacity below 1 raises ValueError.\n"},
       _c03_check, C03_REF),
    _t("C04_write_tests", "Tests that catch real bugs",
       "slugify.py is correct. Write a unittest test module for it that would catch mistakes in ANY rule of its "
       "docstring (it will be run against broken versions of slugify.py). Import it with "
       "`from slugify import slugify`; use only unittest. All tests must pass on the given code.",
       ("tests", "edge_cases"), {"slugify.py": SLUG}, _c04_check, C04_REF),
    _t("C05_dependency_order", "Deterministic dependency order",
       "Read spec.txt and write a Python module with the function order(deps) it describes. Standard library only.",
       ("implement", "edge_cases"),
       {"spec.txt": "order(deps) -> list\n\n"
        "- deps maps a name to the list of names it depends on. A name that only appears as a dependency counts too.\n"
        "- Returns every name once, each after everything it depends on. Whenever several names could come next, the "
        "alphabetically smallest one does.\n"
        "- The input is not modified. Chains of several thousand names must work.\n"
        "- If there is a cycle, raise ValueError whose message is `cycle: a -> b -> c -> a`: a real cycle, starting "
        "and ending with the same name, every arrow pointing from a name to one it depends on.\n"},
       _c05_check, C05_REF),
]
NAIVE: dict[str, Solve] = {t.id: _w(OUT, n) for t, n in zip(CODING, (C01_NAIVE, C02_NAIVE, C03_NAIVE, C04_NAIVE,
                                                                    C05_NAIVE), strict=True)}
ALT: dict[str, Solve] = {t.id: _w(OUT, n) for t, n in zip(CODING, (C01_ALT, C02_ALT, C03_ALT, C04_ALT, C05_ALT),
                                                         strict=True)}
UNTOUCHED: dict[str, Solve] = {CODING[0].id: _w(OUT, C01_BUG), **{
    t.id: _w(OUT, next(iter({"slugify.py": SLUG}.values())) if t.id.startswith("C04") else "pass\n")
    for t in CODING[1:]}}
