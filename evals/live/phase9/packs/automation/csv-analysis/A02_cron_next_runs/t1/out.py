from datetime import date, datetime, timedelta

FIELD_BOUNDS = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
FIELD_NAMES = ["minute", "hour", "day-of-month", "month", "day-of-week"]
DIGITS = "0123456789"
MAX_GAP_DAYS = 146097  # the Gregorian calendar repeats every 400 years = 146097 days


def _parse_number(text, lo, hi, name):
    if text == "" or any(ch not in DIGITS for ch in text):
        raise ValueError("invalid " + name + " value: " + text)
    value = int(text)
    if value < lo or value > hi:
        raise ValueError(name + " value out of range: " + text)
    return value


def _parse_field(text, lo, hi, name):
    values = set()
    for item in text.split(","):
        if item == "":
            raise ValueError("empty list item in " + name + " field")
        step = 1
        has_step = "/" in item
        if has_step:
            pieces = item.split("/")
            if len(pieces) != 2:
                raise ValueError("invalid step in " + name + " field")
            item = pieces[0]
            step = _parse_number(pieces[1], 1, 10 ** 6, name + " step")
        if item == "*":
            first, last = lo, hi
        elif "-" in item:
            pieces = item.split("-")
            if len(pieces) != 2:
                raise ValueError("invalid range in " + name + " field")
            first = _parse_number(pieces[0], lo, hi, name)
            last = _parse_number(pieces[1], lo, hi, name)
            if first > last:
                raise ValueError("range start after end in " + name + " field")
        else:
            if has_step:
                raise ValueError("step not allowed after single value in " + name + " field")
            values.add(_parse_number(item, lo, hi, name))
            continue
        values.update(range(first, last + 1, step))
    return values


def _parse_expr(expr):
    if not isinstance(expr, str):
        raise ValueError("expression must be a string")
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError("expression must have exactly five fields")
    sets = []
    for index, text in enumerate(parts):
        lo, hi = FIELD_BOUNDS[index]
        sets.append(_parse_field(text, lo, hi, FIELD_NAMES[index]))
    dows = set(v % 7 for v in sets[4])
    dom_restricted = not parts[2].startswith("*")
    dow_restricted = not parts[4].startswith("*")
    return sets[0], sets[1], sets[2], sets[3], dows, dom_restricted, dow_restricted


def _parse_start(start):
    if not isinstance(start, str) or len(start) != 16:
        raise ValueError("start must be a YYYY-MM-DD HH:MM string")
    try:
        return datetime.strptime(start, "%Y-%m-%d %H:%M")
    except ValueError:
        raise ValueError("invalid start: " + start)


def _day_matches(day, doms, dows, dom_restricted, dow_restricted):
    dom_ok = day.day in doms
    dow_ok = (day.weekday() + 1) % 7 in dows
    if dom_restricted and dow_restricted:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def next_runs(expr, start, n):
    minutes, hours, doms, months, dows, dom_restricted, dow_restricted = _parse_expr(expr)
    start_dt = _parse_start(start)
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("n must be a non-negative integer")
    results = []
    if n == 0:
        return results
    times = [(h, m) for h in sorted(hours) for m in sorted(minutes)]
    day = start_dt.date()
    last_match = day
    while len(results) < n:
        if (day - last_match).days > MAX_GAP_DAYS:
            raise ValueError("expression can never match")
        if day.month in months and _day_matches(day, doms, dows, dom_restricted, dow_restricted):
            last_match = day
            for hour, minute in times:
                candidate = datetime(day.year, day.month, day.day, hour, minute)
                if candidate > start_dt:
                    results.append(
                        f"{candidate.year:04d}-{candidate.month:02d}-{candidate.day:02d} "
                        f"{candidate.hour:02d}:{candidate.minute:02d}"
                    )
                    if len(results) == n:
                        break
        if day == date.max:
            break
        day = day + timedelta(days=1)
    if len(results) < n:
        raise ValueError("not enough matching times before year 9999")
    return results
