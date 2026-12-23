"""Compute upcoming run times for a five-field cron expression. next_runs(expr, start, n) returns the next n run times strictly after start as YYYY-MM-DD HH:MM strings, ascending. Standard library only."""

import re
from datetime import date, datetime, timedelta

_FIELD_SPECS = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day-of-month", 1, 31),
    ("month", 1, 12),
    ("day-of-week", 0, 7),
)

_PART_RE = re.compile(r"(\*|[0-9]+-[0-9]+|[0-9]+)(?:/([0-9]+))?")
_START_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2}) ([0-9]{2}):([0-9]{2})")

_CYCLE_DAYS = 146097


def _parse_field(text, lo, hi, name):
    values = set()
    for part in text.split(","):
        match = _PART_RE.fullmatch(part)
        if match is None:
            raise ValueError("invalid " + name + " field: " + repr(text))
        base, step_text = match.group(1), match.group(2)
        step = 1
        if step_text is not None:
            if base != "*" and "-" not in base:
                raise ValueError("step not allowed after a single value in " + name)
            step = int(step_text)
            if step < 1:
                raise ValueError("step must be at least 1 in " + name)
        if base == "*":
            first, last = lo, hi
        elif "-" in base:
            first_text, last_text = base.split("-")
            first, last = int(first_text), int(last_text)
            if first > last:
                raise ValueError("range start after end in " + name)
        else:
            first = last = int(base)
        if first < lo or last > hi:
            raise ValueError(name + " value out of range in " + repr(text))
        values.update(range(first, last + 1, step))
    return values


def _parse_expr(expr):
    if not isinstance(expr, str):
        raise ValueError("expr must be a string")
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("expr must have exactly five fields")
    sets = []
    restricted = []
    for text, (name, lo, hi) in zip(fields, _FIELD_SPECS):
        sets.append(_parse_field(text, lo, hi, name))
        restricted.append(not text.startswith("*"))
    minutes, hours, doms, months, dows = sets
    dow_set = {value % 7 for value in dows}
    return minutes, hours, doms, months, dow_set, restricted[2], restricted[4]


def _day_matches(day, doms, months, dow_set, dom_restricted, dow_restricted):
    if day.month not in months:
        return False
    dom_ok = day.day in doms
    dow_ok = (day.isoweekday() % 7) in dow_set
    if dom_restricted and dow_restricted:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def next_runs(expr, start, n):
    minutes, hours, doms, months, dow_set, dom_restricted, dow_restricted = _parse_expr(expr)
    if not isinstance(start, str):
        raise ValueError("start must be a string")
    match = _START_RE.fullmatch(start)
    if match is None:
        raise ValueError("start must look like YYYY-MM-DD HH:MM")
    start_dt = datetime(*(int(group) for group in match.groups()))
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("n must be a non-negative integer")

    minute_list = sorted(minutes)
    hour_list = sorted(hours)
    results = []
    seen_match = False
    scanned = 0
    day = start_dt.date()
    while True:
        if seen_match and len(results) >= n:
            return results
        if not seen_match and scanned > _CYCLE_DAYS:
            raise ValueError("expression can never match")
        if _day_matches(day, doms, months, dow_set, dom_restricted, dow_restricted):
            seen_match = True
            for hour in hour_list:
                for minute in minute_list:
                    candidate = datetime(day.year, day.month, day.day, hour, minute)
                    if candidate > start_dt:
                        results.append(
                            f"{candidate.year:04d}-{candidate.month:02d}-{candidate.day:02d} "
                            f"{candidate.hour:02d}:{candidate.minute:02d}"
                        )
                        if len(results) == n:
                            return results
        if day == date.max:
            if seen_match and len(results) >= n:
                return results
            raise ValueError("fewer than n run times before year 9999")
        day += timedelta(days=1)
        scanned += 1
