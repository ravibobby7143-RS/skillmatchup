def merge(intervals):
    """Merge overlapping, touching, or nested [start, end] integer intervals.

    Accepts a list of [start, end] pairs in any order (possibly empty).
    Returns a NEW list of new [start, end] lists sorted by start. The input
    is not modified. Raises ValueError if any pair has start > end.
    """
    for start, end in intervals:
        if start > end:
            raise ValueError("invalid interval: start {!r} > end {!r}".format(start, end))

    ordered = sorted(intervals, key=lambda iv: iv[0])

    out = []
    for start, end in ordered:
        if out and start <= out[-1][1]:
            if end > out[-1][1]:
                out[-1][1] = end
        else:
            out.append([start, end])
    return out
