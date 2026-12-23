import re

_DURATION_RE = re.compile(
    r"(?:([0-9]+)[dD])?(?:([0-9]+)[hH])?(?:([0-9]+)[mM])?(?:([0-9]+)[sS])?"
)

_SECONDS = (86400, 3600, 60, 1)
_SPACES = "".join(chr(c) for c in (32, 9, 10, 11, 12, 13))


def parse_duration(text):
    """Parse a duration string such as 1h30m into a whole number of seconds.

    Units: d, h, m, s (upper or lower case), each at most once, in the order
    d, h, m, s; at least one unit is required. No spaces between parts; spaces
    around the whole text are ignored. One leading minus sign makes the whole
    duration negative. Anything else raises ValueError.
    """
    if not isinstance(text, str):
        raise ValueError("duration must be a string")

    s = text.strip(_SPACES)
    negative = False
    if s.startswith("-"):
        negative = True
        s = s[1:]

    match = _DURATION_RE.fullmatch(s)
    if match is None or s == "":
        raise ValueError("invalid duration: %r" % text)

    parts = match.groups()
    if all(p is None for p in parts):
        raise ValueError("invalid duration: %r" % text)

    total = sum(int(p) * factor for p, factor in zip(parts, _SECONDS) if p is not None)
    return -total if negative else total
