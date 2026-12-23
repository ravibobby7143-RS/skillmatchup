import re
from datetime import datetime, timedelta

FIELD_SPECS = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day-of-month", 1, 31),
    ("month", 1, 12),
    ("day-of-week", 0, 7),
)

RE_STAR_STEP = re.compile(r"\*/([0-9]+)")
RE_RANGE = re.compile(r"([0-9]+)-([0-9]+)(?:/([0-9]+))?")
RE_VALUE = re.compile(r"[0-9]+")
RE_START = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")
TIME_FORMAT = "%Y-%m-%d %H:%M"

MAX_SCAN_DAYS = 146097 + 1


def _number(text, name, lo, hi):
    value = int(text)
    if value < lo or value > hi:
        raise ValueError("%s value %d out of range %d-%d" % (name, value, lo, hi))
    return value


def _step(text, name):
    value = int(text)
    if value < 1:
        raise ValueError("%s step must be at least 1" % name)
    return value


def _parse_field(text, name, lo, hi):
    values = set()
    for item in text.split(","):
        if item == "*":
            values.update(range(lo, hi + 1))
            continue
        m = RE_STAR_STEP.fullmatch(item)
        if m:
            values.update(range(lo, hi + 1, _step(m.group(1), name)))
            continue
        m = RE_RANGE.fullmatch(item)
        if m:
            a = _number(m.group(1), name, lo, hi)
            b = _number(m.group(2), name, lo, hi)
            if a > b:
                raise ValueError("%s range %d-%d is reversed" % (name, a, b))
            step = _step(m.group(3), name) if m.group(3) is not None else 1
            values.update(range(a, b + 1, step))
            continue
        if RE_VALUE.fullmatch(item):
            values.add(_number(item, name, lo, hi))
            continue
        raise ValueError("invalid %s field: %r" % (name, text))
    return values


def _parse_expr(expr):
    if not isinstance(expr, str):
        raise ValueError("expression must be a string")
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError("expression must have 5 fields, got %d" % len(parts))
    minutes, hours, doms, months, dows = (
        _parse_field(text, name, lo, hi)
        for text, (name, lo, hi) in zip(parts, FIELD_SPECS)
    )
    dows = set(0 if d == 7 else d for d in dows)
    dom_restricted = not parts[2].startswith("*")
    dow_restricted = not parts[4].startswith("*")
    return minutes, hours, doms, months, dows, dom_restricted, dow_restricted


def _day_matches(day, doms, months, dows, dom_restricted, dow_restricted):
    if day.month not in months:
        return False
    dom_ok = day.day in doms
    cron_dow = (day.weekday() + 1) % 7
    dow_ok = cron_dow in dows
    if dom_restricted and dow_restricted:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def _occurrences(start, minutes, hours, doms, months, dows, dom_restricted, dow_restricted):
    times = [(h, m) for h in sorted(hours) for m in sorted(minutes)]
    start_day = start.date()
    start_hm = (start.hour, start.minute)
    day = start_day
    found = False
    scanned = 0
    while True:
        if _day_matches(day, doms, months, dows, dom_restricted, dow_restricted):
            found = True
            for h, m in times:
                if day == start_day and (h, m) <= start_hm:
                    continue
                yield datetime(day.year, day.month, day.day, h, m)
        elif not found:
            scanned += 1
            if scanned > MAX_SCAN_DAYS:
                raise ValueError("expression can never match")
        try:
            day = day + timedelta(days=1)
        except OverflowError:
            return


def next_runs(expr, start, n):
    spec = _parse_expr(expr)
    if not isinstance(start, str) or not RE_START.fullmatch(start):
        raise ValueError("start must be formatted as YYYY-MM-DD HH:MM")
    try:
        start_dt = datetime.strptime(start, TIME_FORMAT)
    except ValueError:
        raise ValueError("invalid start time: %r" % start) from None
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("n must be a non-negative integer")
    gen = _occurrences(start_dt, *spec)
    first = next(gen, None)
    if first is None or n == 0:
        return []
    results = [first]
    while len(results) < n:
        nxt = next(gen, None)
        if nxt is None:
            break
        results.append(nxt)
    return [t.strftime(TIME_FORMAT) for t in results]
