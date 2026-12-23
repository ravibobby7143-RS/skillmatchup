import re


_DURATION_RE = re.compile(
    r"(?:([0-9]+)d)?(?:([0-9]+)h)?(?:([0-9]+)m)?(?:([0-9]+)s)?",
    re.IGNORECASE,
)

_SECONDS = (86400, 3600, 60, 1)


def parse_duration(text):
    if not isinstance(text, str):
        raise ValueError("duration must be a string, got " + type(text).__name__)

    body = text.strip(" ")
    sign = 1
    if body.startswith("-"):
        sign = -1
        body = body[1:]

    match = _DURATION_RE.fullmatch(body)
    if match is None or all(group is None for group in match.groups()):
        raise ValueError("invalid duration: " + repr(text))

    total = 0
    for group, factor in zip(match.groups(), _SECONDS):
        if group is not None:
            total += int(group) * factor
    return sign * total
