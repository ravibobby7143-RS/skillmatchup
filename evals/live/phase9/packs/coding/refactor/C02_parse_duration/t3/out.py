import re

DURATION_PATTERN = "(-?)(?:([0-9]+)d)?(?:([0-9]+)h)?(?:([0-9]+)m)?(?:([0-9]+)s)?"

SECONDS_PER_UNIT = (86400, 3600, 60, 1)


def parse_duration(text):
    if not isinstance(text, str):
        raise ValueError("invalid duration: " + repr(text))
    cleaned = text.strip().lower()
    match = re.fullmatch(DURATION_PATTERN, cleaned)
    if match is None:
        raise ValueError("invalid duration: " + repr(text))
    sign = match.group(1)
    parts = match.groups()[1:]
    if all(part is None for part in parts):
        raise ValueError("invalid duration: " + repr(text))
    total = 0
    for part, factor in zip(parts, SECONDS_PER_UNIT):
        if part is not None:
            total += int(part) * factor
    if sign:
        return -total
    return total
