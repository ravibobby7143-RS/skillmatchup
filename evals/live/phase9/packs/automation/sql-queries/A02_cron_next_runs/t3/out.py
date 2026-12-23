from datetime import datetime, timedelta

FIELD_RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
DIGITS = "0123456789"
FULL_CYCLE_DAYS = 146097


def _is_uint(text):
    return len(text) > 0 and all(c in DIGITS for c in text)


def _to_int(text, lo, hi):
    if not _is_uint(text):
        raise ValueError("not a number: " + text)
    value = int(text)
    if value < lo or value > hi:
        raise ValueError("value out of range: " + text)
    return value


def _parse_field(text, lo, hi):
    if text == "":
        raise ValueError("empty field")
    values = set()
    for item in text.split(","):
        if item == "":
            raise ValueError("empty list item")
        step = 1
        if "/" in item:
            item, step_text = item.split("/", 1)
            if not _is_uint(step_text):
                raise ValueError("bad step: " + step_text)
            step = int(step_text)
            if step < 1:
                raise ValueError("step must be positive")
            if item != "*" and "-" not in item:
                raise ValueError("step only allowed after * or a-b")
        if item == "*":
            first, last = lo, hi
        elif "-" in item:
            parts = item.split("-")
            if len(parts) != 2:
                raise ValueError("bad range: " + item)
            first = _to_int(parts[0], lo, hi)
            last = _to_int(parts[1], lo, hi)
            if first > last:
                raise ValueError("range start greater than end: " + item)
        else:
            values.add(_to_int(item, lo, hi))
            continue
        values.update(range(first, last + 1, step))
    return values


def _parse_expr(expr):
    if not isinstance(expr, str):
        raise ValueError("expression must be a string")
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("expression must have exactly 5 fields")
    sets = [_parse_field(text, lo, hi) for text, (lo, hi) in zip(fields, FIELD_RANGES)]
    minutes, hours, doms, months, dows = sets
    dows = set(d % 7 for d in dows)
    dom_restricted = not fields[2].startswith("*")
    dow_restricted = not fields[4].startswith("*")
    return minutes, hours, doms, months, dows, dom_restricted, dow_restricted


def _parse_start(start):
    if not isinstance(start, str):
        raise ValueError("start must be a string")
    pieces = start.split(" ")
    if len(pieces) != 2:
        raise ValueError("start must be YYYY-MM-DD HH:MM")
    date_parts = pieces[0].split("-")
    time_parts = pieces[1].split(":")
    if len(date_parts) != 3 or len(time_parts) != 2:
        raise ValueError("start must be YYYY-MM-DD HH:MM")
    if len(date_parts[0]) != 4 or len(date_parts[1]) != 2 or len(date_parts[2]) != 2:
        raise ValueError("start must be YYYY-MM-DD HH:MM")
    if len(time_parts[0]) != 2 or len(time_parts[1]) != 2:
        raise ValueError("start must be YYYY-MM-DD HH:MM")
    nums = []
    for part in date_parts + time_parts:
        if not _is_uint(part):
            raise ValueError("start must be YYYY-MM-DD HH:MM")
        nums.append(int(part))
    return datetime(nums[0], nums[1], nums[2], nums[3], nums[4])


def _day_matches(day, doms, dows, dom_restricted, dow_restricted):
    dom_ok = day.day in doms
    dow_ok = (day.weekday() + 1) % 7 in dows
    if dom_restricted and dow_restricted:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def _candidates(parsed, start_dt):
    minutes, hours, doms, months, dows, dom_restricted, dow_restricted = parsed
    hours_sorted = sorted(hours)
    minutes_sorted = sorted(minutes)
    day = start_dt.date()
    scanned = 0
    found_any = False
    while True:
        if day.month in months and _day_matches(day, doms, dows, dom_restricted, dow_restricted):
            for hour in hours_sorted:
                for minute in minutes_sorted:
                    cand = datetime(day.year, day.month, day.day, hour, minute)
                    if cand > start_dt:
                        found_any = True
                        yield cand
        if not found_any:
            scanned += 1
            if scanned > FULL_CYCLE_DAYS:
                raise ValueError("expression can never match")
        try:
            day = day + timedelta(days=1)
        except OverflowError:
            raise ValueError("no further runs before year 9999")


def next_runs(expr, start, n):
    parsed = _parse_expr(expr)
    start_dt = _parse_start(start)
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise ValueError("n must be a non-negative integer")
    results = []
    if n == 0:
        return results
    for cand in _candidates(parsed, start_dt):
        results.append("{:04d}-{:02d}-{:02d} {:02d}:{:02d}".format(
            cand.year, cand.month, cand.day, cand.hour, cand.minute))
        if len(results) == n:
            break
    return results
