import datetime
import re

_RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
_NAMES = ["minute", "hour", "day-of-month", "month", "day-of-week"]
_NUMBER = re.compile("[0-9]+")
_START = re.compile("([0-9]{4})-([0-9]{2})-([0-9]{2}) ([0-9]{2}):([0-9]{2})")
_CYCLE_DAYS = 146097


def _number(text, name):
    if _NUMBER.fullmatch(text) is None:
        raise ValueError("invalid number " + repr(text) + " in " + name)
    return int(text)


def _parse_field(text, idx):
    name = _NAMES[idx]
    low, high = _RANGES[idx]
    values = set()
    for part in text.split(","):
        if part == "":
            raise ValueError("empty item in " + name)
        step = 1
        stepped = False
        if "/" in part:
            pieces = part.split("/")
            if len(pieces) != 2:
                raise ValueError("bad step in " + name)
            part = pieces[0]
            step = _number(pieces[1], name)
            if step == 0:
                raise ValueError("step must be at least 1 in " + name)
            stepped = True
        if part == "*":
            first, last = low, high
        elif "-" in part:
            pieces = part.split("-")
            if len(pieces) != 2:
                raise ValueError("bad range in " + name)
            first = _number(pieces[0], name)
            last = _number(pieces[1], name)
            if first > last:
                raise ValueError("range start after end in " + name)
        else:
            if stepped:
                raise ValueError("step needs * or a range in " + name)
            first = _number(part, name)
            last = first
        if first < low or last > high:
            raise ValueError("value out of range in " + name)
        values.update(range(first, last + 1, step))
    if idx == 4:
        values = set(0 if v == 7 else v for v in values)
    return values


def _parse(expr):
    if not isinstance(expr, str):
        raise ValueError("expression must be a string")
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("expression must have five fields")
    sets = [_parse_field(text, idx) for idx, text in enumerate(fields)]
    dom_restricted = not fields[2].startswith("*")
    dow_restricted = not fields[4].startswith("*")
    return sets, dom_restricted, dow_restricted


def _day_matches(day, months, doms, dows, dom_restricted, dow_restricted):
    if day.month not in months:
        return False
    dom_ok = day.day in doms
    dow_ok = (day.weekday() + 1) % 7 in dows
    if dom_restricted and dow_restricted:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def next_runs(expr, start, n):
    sets, dom_restricted, dow_restricted = _parse(expr)
    minutes, hours, doms, months, dows = sets
    if not isinstance(start, str):
        raise ValueError("start must be a string")
    match = _START.fullmatch(start)
    if match is None:
        raise ValueError("start must look like YYYY-MM-DD HH:MM")
    year, month, day, hour, minute = [int(x) for x in match.groups()]
    start_date = datetime.date(year, month, day)
    if hour > 23 or minute > 59:
        raise ValueError("start time out of range")
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("n must be a non-negative integer")
    results = []
    if n == 0:
        return results
    start_key = (start_date.toordinal(), hour, minute)
    times = [(h, m) for h in sorted(hours) for m in sorted(minutes)]
    ordinal = start_date.toordinal()
    last_ordinal = datetime.date.max.toordinal()
    idle_days = 0
    while True:
        if ordinal > last_ordinal:
            raise ValueError("fewer than n matches before year 9999")
        day = datetime.date.fromordinal(ordinal)
        if _day_matches(day, months, doms, dows, dom_restricted, dow_restricted):
            idle_days = 0
            stamp = "{:04d}-{:02d}-{:02d}".format(day.year, day.month, day.day)
            for h, m in times:
                if (ordinal, h, m) > start_key:
                    results.append(stamp + " " + "{:02d}:{:02d}".format(h, m))
                    if len(results) == n:
                        return results
        else:
            idle_days += 1
            if idle_days >= _CYCLE_DAYS:
                raise ValueError("expression never matches")
        ordinal += 1
