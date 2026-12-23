def merge(intervals):
    "Merge overlapping, touching and nested [start, end] intervals; return a new list sorted by start. Input is not modified. Raises ValueError if start > end."
    pairs = []
    for pair in intervals:
        start, end = pair[0], pair[1]
        if start > end:
            raise ValueError("invalid interval: start %r > end %r" % (start, end))
        pairs.append((start, end))
    pairs.sort()
    out = []
    for start, end in pairs:
        if out and start <= out[-1][1]:
            if end > out[-1][1]:
                out[-1][1] = end
        else:
            out.append([start, end])
    return out
