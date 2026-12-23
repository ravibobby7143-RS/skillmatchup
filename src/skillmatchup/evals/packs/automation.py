"""Automation/data pack: SQL on hidden data, cron semantics, time zones, messy joins."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
from collections import Counter
from pathlib import Path
from typing import Any

from ..checks import CheckResult, Ctx
from ..tasks import Task
from .common import SAVE, Solve, cr, csv_of, dump, json_of, probe_checks, put, run_code, text_of, unsupported

# ---------------------------------------------------------------- A01 SQL, graded on data the author never saw
_SCHEMA = '''CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, day TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE items (order_id INTEGER, qty INTEGER NOT NULL, price_cents INTEGER NOT NULL);
CREATE TABLE refunds (order_id INTEGER, cents INTEGER NOT NULL);
-- status: 'paid' or 'cancelled'; an order can have several items and several refunds, or none
'''
_ROWS = '''INSERT INTO customers VALUES (1,'Ann'),(2,'Bo'),(3,'Cy'),(4,'Di'),(5,'Ann'),(6,'Al');
INSERT INTO orders VALUES (10,1,'2026-01-31','paid'),(11,1,'2026-02-01','paid'),(12,2,'2026-01-05','cancelled'),
 (13,3,'2026-01-01','paid'),(14,5,'2026-01-15','paid'),(15,2,'2025-12-31','paid'),(16,3,'2026-01-20','paid'),
 (17,4,'2026-01-09','paid'),(18,4,'2026-01-10','paid');
INSERT INTO items VALUES (10,2,500),(10,1,250),(11,9,999),(12,1,700),(13,1,1000),(14,1,1250),(15,1,1),(16,3,100);
INSERT INTO refunds VALUES (10,100),(10,150),(13,1300),(14,250),(18,50);
'''
_A01_WANT = [[1, "Ann", 1, 1000], [5, "Ann", 1, 1000], [6, "Al", 0, 0], [2, "Bo", 0, 0], [3, "Cy", 2, 0],
             [4, "Di", 2, -50]]
_A01_REF = '''WITH o AS (SELECT * FROM orders WHERE status = 'paid' AND day BETWEEN '2026-01-01' AND '2026-01-31'),
net AS (SELECT o.customer_id, o.id,
  COALESCE((SELECT SUM(qty * price_cents) FROM items i WHERE i.order_id = o.id), 0)
  - COALESCE((SELECT SUM(cents) FROM refunds r WHERE r.order_id = o.id), 0) AS cents FROM o)
SELECT c.id, c.name, COUNT(net.id) AS orders, COALESCE(SUM(net.cents), 0) AS net_cents
FROM customers c LEFT JOIN net ON net.customer_id = c.id
GROUP BY c.id, c.name ORDER BY net_cents DESC, c.name, c.id;
'''
_A01_NAIVE = '''SELECT c.id, c.name, COUNT(o.id) AS orders,
  SUM(i.qty * i.price_cents) - COALESCE(SUM(r.cents), 0) AS net_cents
FROM customers c JOIN orders o ON o.customer_id = c.id JOIN items i ON i.order_id = o.id
LEFT JOIN refunds r ON r.order_id = o.id
WHERE o.status = 'paid' AND o.day LIKE '2026-01%' GROUP BY c.id, c.name ORDER BY net_cents DESC, c.name, c.id;
'''
_A01_ALT = '''select c.id, c.name, count(distinct o.id), coalesce(sum(coalesce(i.t, 0) - coalesce(r.t, 0)), 0) as n
from customers as c
left join orders as o on o.customer_id = c.id and o.status = 'paid' and o.day >= '2026-01-01' and o.day < '2026-02-01'
left join (select order_id, sum(qty * price_cents) as t from items group by order_id) as i on i.order_id = o.id
left join (select order_id, sum(cents) as t from refunds group by order_id) as r on r.order_id = o.id
group by c.id order by n desc, c.name asc, c.id asc
'''
# the query is model-written code: it runs in the sandbox, against an in-memory database, read-only
_A01_CALL = '''def call(mod, c):
    import sqlite3
    db = sqlite3.connect(":memory:")
    db.executescript(open("setup.sql").read())
    db.execute("PRAGMA query_only = ON")
    cur = db.execute(open("query.sql").read())
    return [[list(r) for r in cur.fetchmany(1000)], len(cur.description or ())]
'''


def _a01_check(c: Ctx) -> list[CheckResult]:
    names = ("four_columns", "every_customer_once", "customers_without_orders_show_zero", "order_counts", "net_amounts",
             "row_order")
    sql = text_of(c)
    if not sql or not sql.strip():
        return [cr("query_runs", "integrity", False, "empty")]
    r = run_code("", [0], _A01_CALL, {"setup.sql": _SCHEMA + _ROWS, "query.sql": sql})
    if r is None:
        return [cr("is_text", "integrity", True), *(unsupported(n, "values", "no OS sandbox here: model-written SQL is "
                                                                "not run") for n in names)]
    got = (r["out"] or [{}])[0]
    if "v" not in got:
        return [cr("query_runs", "integrity", False, got), *(cr(n, "values", False, "no result") for n in names)]
    rows, ncol = got["v"]
    by = {x[0]: x for x in rows if len(x) == 4}
    w = {x[0]: x for x in _A01_WANT}
    return [cr("query_runs", "integrity", True), cr(names[0], "values", ncol == 4, ncol),
            cr(names[1], "values", sorted(str(x[0]) for x in rows) == ["1", "2", "3", "4", "5", "6"], rows),
            cr(names[2], "values", all(by.get(k, [0, 0, 9, 9])[2:] == [0, 0] for k in (2, 6)), rows),
            cr(names[3], "values", bool(by) and all(by.get(k, [0] * 4)[2] == v[2] and k in by for k, v in w.items()),
               rows),
            cr(names[4], "values", bool(by) and all(k in by and by[k][3] == v[3] for k, v in w.items()), rows),
            cr(names[5], "values", [x[0] for x in rows] == [x[0] for x in _A01_WANT], rows)]


# ---------------------------------------------------------------- A02 cron
_A02_SPEC = '''next_runs(expr, start, n) -> list of n strings "YYYY-MM-DD HH:MM"

expr has five fields: minute (0-59) hour (0-23) day-of-month (1-31) month (1-12) day-of-week (0-7; 0 and 7 = Sunday).
A field is a comma-separated list of: *  or  a  or  a-b. After * and a-b (not after a single a) a /step may follow
(*/15, 10-30/5).
start is a string "YYYY-MM-DD HH:MM". Results are strictly later than start, in ascending order.
As in standard cron: if BOTH day-of-month and day-of-week are restricted (do not start with *), a day matches when
EITHER matches; otherwise both must match.
Invalid expressions (wrong number of fields, out-of-range values, a > b, step 0, anything else) raise ValueError.
An expression that can never match (30 February) raises ValueError too; 29 February must work.
'''
_A02_REF = '''import datetime as dt
import re

LIMITS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


def _field(text, lo, hi):
    out = set()
    for part in text.split(","):
        m = re.fullmatch(r"(\\\\*|(\\\\d+)(?:-(\\\\d+))?)(?:/(\\\\d+))?", part, re.ASCII)
        if not m:
            raise ValueError(text)
        if m[1] == "*":
            a, b = lo, hi
        else:
            a = int(m[2])
            b = int(m[3]) if m[3] else a
            if m[4] and not m[3]:
                raise ValueError(text)
        step = int(m[4]) if m[4] else 1
        if not (lo <= a <= b <= hi) or step == 0:
            raise ValueError(text)
        out.update(range(a, b + 1, step))
    return out


def next_runs(expr, start, n):
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError(expr)
    mi, h, dom, mon, dow = (_field(p, *lim) for p, lim in zip(parts, LIMITS))
    dow = {d % 7 for d in dow}
    either = not parts[2].startswith("*") and not parts[4].startswith("*")
    t0 = dt.datetime.strptime(start, "%Y-%m-%d %H:%M")
    day, out, limit = t0.date(), [], 366 * 9 * max(1, n)
    for _ in range(limit):
        a, b = day.day in dom, day.isoweekday() % 7 in dow
        if day.month in mon and ((a or b) if either else (a and b)):
            for hh in sorted(h):
                for mm in sorted(mi):
                    t = dt.datetime(day.year, day.month, day.day, hh, mm)
                    if t > t0 and len(out) < n:
                        out.append(t.strftime("%Y-%m-%d %H:%M"))
        if len(out) >= n:
            return out
        if not out and (day - t0.date()).days > 366 * 9:
            break
        day += dt.timedelta(days=1)
    raise ValueError("never matches")
'''.replace("\\\\", "\\")
_A02_NAIVE = '''import datetime as dt


def _field(text, lo, hi):
    out = set()
    for part in text.split(","):
        rng, _, step = part.partition("/")
        a, b = (lo, hi) if rng == "*" else (int(rng.split("-")[0]), int(rng.split("-")[-1]))
        out.update(range(a, b + 1, int(step or 1)))
    return out


def next_runs(expr, start, n):
    mi, h, dom, mon, dow = expr.split()
    s = [_field(mi, 0, 59), _field(h, 0, 23), _field(dom, 1, 31), _field(mon, 1, 12), _field(dow, 0, 6)]
    t = dt.datetime.strptime(start, "%Y-%m-%d %H:%M")
    end, out = t + dt.timedelta(days=366), []
    while len(out) < n:
        t += dt.timedelta(minutes=1)
        if t > end:
            raise ValueError("no match")
        if (t.minute in s[0] and t.hour in s[1] and t.day in s[2] and t.month in s[3]
                and t.isoweekday() % 7 in s[4]):
            out.append(t.strftime("%Y-%m-%d %H:%M"))
    return out
'''
_A02_ALT = '''from datetime import datetime, timedelta


def parse(spec, low, high):
    values = [False] * (high + 1)
    for item in spec.split(","):
        base, slash, step = item.partition("/")
        if slash and (not step.isdecimal() or int(step) < 1):
            raise ValueError(item)
        if base == "*":
            first, last = low, high
        elif "-" in base:
            x, y = base.split("-", 1)
            if not (x.isdecimal() and y.isdecimal()):
                raise ValueError(item)
            first, last = int(x), int(y)
        else:
            if slash or not base.isdecimal():
                raise ValueError(item)
            first = last = int(base)
        if first < low or last > high or first > last:
            raise ValueError(item)
        for v in range(first, last + 1, int(step) if slash else 1):
            values[v] = True
    return values


def next_runs(expr, start, n):
    f = expr.split()
    if len(f) != 5:
        raise ValueError("five fields")
    M, H, D, Mo, W = [parse(x, a, b) for x, (a, b) in zip(f, [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)])]
    W[0] = W[0] or W[7]
    t = datetime.strptime(start, "%Y-%m-%d %H:%M") + timedelta(minutes=1)
    found, stop = [], t + timedelta(days=366 * 9)
    while len(found) < n:
        if t > stop:
            raise ValueError("never")
        d, w = D[t.day], W[(t.weekday() + 1) % 7]
        ok = (d or w) if f[2][0] != "*" and f[4][0] != "*" else (d and w)
        if not (Mo[t.month] and ok):
            t = t.replace(hour=0, minute=0) + timedelta(days=1)
        elif not H[t.hour]:
            t = t.replace(minute=0) + timedelta(hours=1)
        elif not M[t.minute]:
            t += timedelta(minutes=1)
        else:
            found.append(t.strftime("%Y-%m-%d %H:%M"))
            stop = t + timedelta(days=366 * 9)
            t += timedelta(minutes=1)
    return found
'''


def _a02_check(c: Ctx) -> list[CheckResult]:
    from .common import RAISES
    S = "2026-01-30 10:07"
    ok: list[tuple[str, Any, Any]] = [
        ("every_quarter_hour", ["*/15 * * * *", S, 3], ["2026-01-30 10:15", "2026-01-30 10:30", "2026-01-30 10:45"]),
        ("strictly_after_start", ["7 10 * * *", S, 1], ["2026-01-31 10:07"]),
        ("weekday_range", ["0 9 * * 1-5", S, 2], ["2026-02-02 09:00", "2026-02-03 09:00"]),
        ("seven_is_sunday", ["0 9 * * 7", S, 1], ["2026-02-01 09:00"]),
        ("range_up_to_seven", ["0 9 * * 6-7", S, 3], ["2026-01-31 09:00", "2026-02-01 09:00", "2026-02-07 09:00"]),
        ("day_or_weekday", ["0 0 13 * 5", "2026-02-01 00:00", 3],
         ["2026-02-06 00:00", "2026-02-13 00:00", "2026-02-20 00:00"]),
        ("month_holds_for_day_or_weekday", ["0 0 13 3 5", "2026-02-01 00:00", 2],
         ["2026-03-06 00:00", "2026-03-13 00:00"]),
        ("star_step_day_is_not_restricted", ["0 0 */10 * 1", "2026-02-01 00:00", 1], ["2026-05-11 00:00"]),
        ("range_with_step", ["10-30/10 8,20 * * *", S, 4], ["2026-01-30 20:10", "2026-01-30 20:20",
                                                            "2026-01-30 20:30", "2026-01-31 08:10"]),
        ("leap_day", ["0 0 29 2 *", S, 1], ["2028-02-29 00:00"]),
        ("three_leap_days", ["0 0 29 2 *", S, 3], ["2028-02-29 00:00", "2032-02-29 00:00", "2036-02-29 00:00"]),
        ("skips_short_months", ["0 0 31 * *", "2026-01-31 00:00", 2], ["2026-03-31 00:00", "2026-05-31 00:00"])]
    bad = ["* * * *", "60 * * * *", "* 24 * * *", "* * 0 * *", "5-1 * * * *", "*/0 * * * *", "a * * * *", "-1 * * * *",
           "5/10 * * * *", "1, * * * *", "0 0 30 2 *",
           "0 0 * * 8", "0 0 1 1,13 *", "0 0 1,32 * *", "0 0 * * * *"]
    return probe_checks(c, [*ok, *((f"rejects_{b}", [b, S, 1], RAISES) for b in bad)],
                        "def call(mod, c):\n    return mod.next_runs(*c)\n")


# ---------------------------------------------------------------- A03 log aggregation in UTC
_LOG = [("e1", "2026-03-28T23:30:00Z", "ERROR", "db"), ("e2", "2026-03-29T01:15:00+02:00", "ERROR", "db"),
        ("e3", "2026-03-28T20:05:00-05:00", "error", "api"), ("e4", "2026-03-29T00:59:59.900+00:00", "WARN", "api"),
        ("e2", "2026-03-29T01:15:00+02:00", "ERROR", "db"), ("e5", "2026-03-29T01:00:00Z", "ERROR", "api"),
        ("e6", "2026-03-29T06:29:00+05:30", "Error", "web"), ("e7", "2026-03-29T01:59:00Z", "INFO", "web")]
_LOG_TXT = "\n".join([*(json.dumps({"id": a, "ts": b, "level": c, "service": d}) for a, b, c, d in _LOG[:4]),
                      "Traceback (most recent call last):", "",
                      *(json.dumps({"service": d, "level": c, "ts": b, "id": a}) for a, b, c, d in _LOG[4:]),
                      '{"id": "e8", "ts": "2026-03-29T01:'])
_A03_WANT = {"errors_per_hour": {"2026-03-28T23:00Z": 2, "2026-03-29T00:00Z": 1, "2026-03-29T01:00Z": 2},
             "errors_per_service": {"api": 2, "db": 2, "web": 1}, "skipped_lines": 2}


def _a03_solve(d: Path) -> None:
    seen: set[str] = set()
    hours: Counter[str] = Counter()
    svc: Counter[str] = Counter()
    bad = 0
    for ln in (d / "app.log").read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            e = json.loads(ln)
        except ValueError:
            bad += 1
            continue
        if e["id"] in seen or e["level"].upper() != "ERROR":
            continue
        seen.add(e["id"])
        t = dt.datetime.fromisoformat(e["ts"].replace("Z", "+00:00")).astimezone(dt.UTC)
        hours[t.strftime("%Y-%m-%dT%H:00Z")] += 1
        svc[e["service"]] += 1
    dump("out.json", {"errors_per_hour": hours, "errors_per_service": svc, "skipped_lines": bad})(d)


def _a03_check(c: Ctx) -> list[CheckResult]:
    d, ok = json_of(c)
    d = d if isinstance(d, dict) else {}
    h = d.get("errors_per_hour")
    h = h if isinstance(h, dict) else {}
    want: Any = _A03_WANT
    return [ok, *(cr("hour_" + k[8:13], "values", h.get(k) == v, h) for k, v in want["errors_per_hour"].items()),
            cr("no_other_hours", "values", set(h) == set(want["errors_per_hour"]), sorted(h)),
            cr("per_service", "values", d.get("errors_per_service") == want["errors_per_service"],
               d.get("errors_per_service")),
            cr("skipped_lines", "values", d.get("skipped_lines") == 2, d.get("skipped_lines"))]


# ---------------------------------------------------------------- A04 messy join
_CUST = ("id;name;email;updated\n007;Åsa Berg;asa@example.com;2026-01-02\n12;Lee, Jo;JO@Example.com ;2026-01-05\n"
         "12;Jo Lee;jo@example.com;2026-02-01\n30;No Orders;none@example.com;2026-01-01\n")
_ORD = ('email,amount,currency\nASA@example.com,"1.200,50",EUR\n jo@example.com ,"80,00",EUR\n'
        'jo@example.com,"1.000",EUR\nghost@example.com,"5,00",EUR\njo@example.com,"-30,25",EUR\nasa@example.com,,EUR\n')
_A04_WANT = [["007", "Åsa Berg", "1", "1200.50"], ["12", "Jo Lee", "3", "1049.75"], ["30", "No Orders", "0", "0.00"]]


def _a04_solve(d: Path) -> None:
    cust: dict[str, dict[str, str]] = {}
    for r in csv.DictReader(io.StringIO((d / "customers.csv").read_text(encoding="utf-8")), delimiter=";"):
        if r["id"] not in cust or r["updated"] > cust[r["id"]]["updated"]:
            cust[r["id"]] = r
    tot: dict[str, list[float]] = {}
    for o in csv.DictReader(io.StringIO((d / "orders.csv").read_text(encoding="utf-8"))):
        if o["amount"]:
            tot.setdefault(o["email"].strip().lower(), []).append(
                float(o["amount"].replace(".", "").replace(",", ".")))
    rows = []
    for i, r in cust.items():
        xs = tot.get(r["email"].strip().lower(), [])
        rows.append([i, r["name"], str(len(xs)), f"{sum(xs):.2f}"])
    _a04_out(rows)(d)


def _a04_out(rows: list[list[str]], **kw: Any) -> Solve:
    b = io.StringIO()
    csv.writer(b, **kw).writerows([["id", "name", "orders", "total"], *rows])
    return put({"out.csv": b.getvalue()})


def _a04_check(c: Ctx) -> list[CheckResult]:
    t = text_of(c)
    rows = csv_of(t)
    by = {r[0]: r for r in rows[1:] if len(r) == 4}

    res = [cr("is_text", "integrity", t is not None),
           cr("header", "values", rows[:1] == [["id", "name", "orders", "total"]], rows[:1]),
           cr("one_row_per_customer_sorted", "values", [r[0] for r in rows[1:]] == ["007", "12", "30"], rows[1:])]
    for w in _A04_WANT:
        g = by.get(w[0], ["", "", "", ""])
        res += [cr(f"{w[0]}_name", "values", g[1] == w[1], g), cr(f"{w[0]}_orders", "values", g[2] == w[2], g),
                cr(f"{w[0]}_total", "values", g[3] == w[3], g)]
    return res


_F = ("integrity", "values")
AUTOMATION = [
    Task("A01_sql_report", "SQL report without double counting",
         "schema.sql describes a SQLite database (you do not get its data). Write ONE SELECT query that returns, for "
         "EVERY customer, exactly four columns: customer id, name, number of paid orders in January 2026, and their "
         "net amount in cents (items qty * price_cents minus refunds). Customers without such orders show 0 and 0. "
         "Sort by net amount (highest first), then name, then id. It is graded on hidden data."
         + SAVE.format(out="out.sql"), _F, ("sql",), put({"schema.sql": _SCHEMA}), _a01_check,
         put({"out.sql": _A01_REF}), ("schema.sql",), "out.sql"),
    Task("A02_cron_next_runs", "Next run times of a cron expression",
         "Write a Python module with the function described in spec.txt, following every rule. Standard library only."
         + SAVE.format(out="out.py"), ("integrity", "behaviour"), ("schedule", "steps"), put({"spec.txt": _A02_SPEC}),
         _a02_check, put({"out.py": _A02_REF}), ("spec.txt",), "out.py"),
    Task("A03_log_rollup", "Aggregate logs across time zones",
         "app.log has one JSON event per line. Count events with level ERROR (any case), each event id once, by UTC "
         "hour and by service. Ignore empty lines; count other lines that are not valid JSON as skipped. Output JSON: "
         "{\"errors_per_hour\": {\"YYYY-MM-DDTHH:00Z\": n} (only hours with errors), \"errors_per_service\": "
         "{service: n}, \"skipped_lines\": n}." + SAVE.format(out="out.json"), _F, ("steps", "cleaning"),
         put({"app.log": _LOG_TXT}), _a03_check, _a03_solve, ("app.log",), "out.json"),
    Task("A04_messy_join", "Join two messy exports",
         "customers.csv (semicolon-separated) and orders.csv come from different systems. Write a CSV with the header "
         "id,name,orders,total and one row per customer id, sorted by id as text. If a customer id occurs twice, the "
         "row with the latest `updated` wins. Match orders by email, ignoring case and surrounding spaces. Amounts "
         "use a comma as decimal and a dot as thousands separator; orders without an amount do not count. `orders` is "
         "the number of counted orders, `total` their sum with 2 decimals and a decimal point (0 and 0.00 if none). "
         "Keep ids exactly as written; ignore orders of unknown customers." + SAVE.format(out="out.csv"), _F,
         ("cleaning", "steps"), put({"customers.csv": _CUST, "orders.csv": _ORD}), _a04_check, _a04_solve,
         ("customers.csv", "orders.csv"), "out.csv"),
]
NAIVE: dict[str, Solve] = {
    "A01_sql_report": put({"out.sql": _A01_NAIVE}), "A02_cron_next_runs": put({"out.py": _A02_NAIVE}),
    "A03_log_rollup": dump("out.json", {"errors_per_hour": {"2026-03-28T23:00Z": 1, "2026-03-29T01:00Z": 3},
                                        "errors_per_service": {"api": 1, "db": 3}, "skipped_lines": 2}),
    "A04_messy_join": _a04_out([["7", "Åsa Berg", "1", "1.2"], ["12", "Lee, Jo", "2", "970.75"]])}
ALT: dict[str, Solve] = {
    "A01_sql_report": put({"out.sql": _A01_ALT}), "A02_cron_next_runs": put({"out.py": _A02_ALT}),
    "A03_log_rollup": dump("out.json", dict(reversed(_A03_WANT.items())), None),
    "A04_messy_join": _a04_out(_A04_WANT, quoting=csv.QUOTE_ALL, lineterminator="\n")}
UNTOUCHED: dict[str, Solve] = {
    "A01_sql_report": put({"out.sql": "SELECT * FROM customers;\n"}), "A02_cron_next_runs": put({"out.py": "pass\n"}),
    "A03_log_rollup": put({"out.json": "{}"}), "A04_messy_join": put({"out.csv": _CUST})}
