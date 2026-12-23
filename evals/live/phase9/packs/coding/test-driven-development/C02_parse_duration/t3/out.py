import re


_PATTERN = re.compile('(?:([0-9]+)d)?(?:([0-9]+)h)?(?:([0-9]+)m)?(?:([0-9]+)s)?')
_UNIT_SECONDS = (86400, 3600, 60, 1)


def parse_duration(text):
    if not isinstance(text, str):
        raise ValueError('duration must be a string')
    body = text.strip(' ')
    sign = 1
    if body.startswith('-'):
        sign = -1
        body = body[1:]
    match = _PATTERN.fullmatch(body.lower())
    if match is None or not any(match.groups()):
        raise ValueError('invalid duration: ' + repr(text))
    total = 0
    for value, unit_seconds in zip(match.groups(), _UNIT_SECONDS):
        if value is not None:
            total += int(value) * unit_seconds
    return sign * total
