def merge(intervals):
    # Merge overlapping, touching and nested [start, end] integer pairs.
    # Returns a NEW list sorted by start. The input is not modified.
    # Raises ValueError if any pair has start > end.
    copies = []
    for start, end in intervals:
        if start > end:
            raise ValueError("interval start > end: [%r, %r]" % (start, end))
        copies.append([start, end])
    copies.sort(key=lambda p: p[0])
    out = []
    for start, end in copies:
        if out and start <= out[-1][1]:
            if end > out[-1][1]:
                out[-1][1] = end
        else:
            out.append([start, end])
    return out
