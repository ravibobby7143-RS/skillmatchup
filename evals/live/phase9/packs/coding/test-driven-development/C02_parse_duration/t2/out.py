import re

_DURATION = re.compile(
    r"(?:([0-9]+)d)?(?:([0-9]+)h)?(?:([0-9]+)m)?(?:([0-9]+)s)?",
    re.IGNORECASE,
)

_UNIT_SECONDS = (86400, 3600, 60, 1)


def parse_duration(text):
    if not isinstance(text, str):
        raise ValueError("duration must be a string")
    body = text.strip(" ")
    sign = 1
    if body.startswith("-"):
        sign = -1
        body = body[1:]
    match = _DURATION.fullmatch(body)
    if not body or match is None or not any(match.groups()):
        raise ValueError("invalid duration: %r" % (text,))
    total = 0
    for group, seconds in zip(match.groups(), _UNIT_SECONDS):
        if group is not None:
            total += int(group) * seconds
    return sign * total
