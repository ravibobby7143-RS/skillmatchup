# Cron-style next run times. Standard library only.

from datetime import date, datetime, timedelta

FIELD_BOUNDS = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
FIELD_NAMES = ["minute", "hour", "day-of-month", "month", "day-of-week"]
# The Gregorian calendar repeats every 400 years = 146097 days (a multiple of 7).
CYCLE_DAYS = 146097


def _is_digits(text):
    return len(text) > 0 and all(ch in "0123456789" for ch in text)


def _parse_int(text, lo, hi, name):
    if not _is_digits(text):
        raise ValueError("invalid " + name + " value: " + repr(text))
    value = int(text)
    if value < lo or value > hi:
        raise ValueError(name + " value out of range: " + text)
    return value


def _parse_field(text, lo, hi, name):
    values = set()
    for part in text.split(","):
        if part == "":
            raise ValueError("empty list item in " + name)
        has_step = "/" in part
        step = 1
        if has_step:
            base, step_text = part.split("/", 1)
            if not _is_digits(step_text) or int(step_text) == 0:
                raise ValueError("invalid step in " + name + ": " + repr(part))
            step = int(step_text)
        else:
            base = part
        if base == "*":
            first, last = lo, hi
        elif "-" in base:
            pieces = base.split("-")
            if len(pieces) != 2:
                raise ValueError("invalid range in " + name + ": " + repr(part))
            first = _parse_int(pieces[0], lo, hi, name)
            last = _parse_int(pieces[1], lo, hi, name)
            if first > last:
                raise ValueError("range start greater than end in " + name + ": " + repr(part))
        else:
            if has_step:
                raise ValueError("step not allowed after a single value in " + name)
            first = _parse_int(base, lo, hi, name)
            last = first
        values.update(range(first, last + 1, step))
    return values


def _parse_expr(expr):
    if not isinstance(expr, str):
        raise ValueError("expression must be a string")
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("expression must have exactly five fields, got " + str(len(fields)))
    parsed = []
    for index in range(5):
        lo, hi = FIELD_BOUNDS[index]
        values = _parse_field(fields[index], lo, hi, FIELD_NAMES[index])
        if index == 4:
            # Sunday may be written as 0 or 7.
            values = set(0 if v == 7 else v for v in values)
        parsed.append(values)
    dom_restricted = not fields[2].startswith("*")
    dow_restricted = not fields[4].startswith("*")
    return parsed, dom_restricted, dow_restricted


def _day_matches(day, doms, months, dows, dom_restricted, dow_restricted):
    if day.month not in months:
        return False
    dom_ok = day.day in doms
    dow_ok = (day.isoweekday() % 7) in dows  # Sunday is 0
    if dom_restricted and dow_restricted:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def _parse_start(start):
    if not isinstance(start, str):
        raise ValueError("start must be a string")
    shape_ok = (
        len(start) == 16
        and start[4] == "-"
        and start[7] == "-"
        and start[10] == " "
        and start[13] == ":"
        and all(start[i] in "0123456789" for i in (0, 1, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15))
    )
    if not shape_ok:
        raise ValueError("start must be YYYY-MM-DD HH:MM: " + repr(start))
    return datetime.strptime(start, "%Y-%m-%d %H:%M")


def next_runs(expr, start, n):
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise ValueError("n must be a non-negative integer")
    parsed, dom_restricted, dow_restricted = _parse_expr(expr)
    start_dt = _parse_start(start)
    minutes, hours, doms, months, dows = parsed
    minutes_sorted = sorted(minutes)
    hours_sorted = sorted(hours)

    results = []
    if n == 0:
        return results

    day = start_dt.date()
    days_scanned = 0
    while True:
        if _day_matches(day, doms, months, dows, dom_restricted, dow_restricted):
            for hour in hours_sorted:
                for minute in minutes_sorted:
                    candidate = datetime(day.year, day.month, day.day, hour, minute)
                    if candidate > start_dt:
                        results.append(candidate.strftime("%Y-%m-%d %H:%M"))
                        if len(results) == n:
                            return results
        days_scanned += 1
        if not results and days_scanned >= CYCLE_DAYS:
            # The calendar repeats every CYCLE_DAYS days, so this expression never matches.
            raise ValueError("expression can never match")
        if day == date.max:
            raise ValueError("no more matching times before year 9999")
        day = day + timedelta(days=1)
