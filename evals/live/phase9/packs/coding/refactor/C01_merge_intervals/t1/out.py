def merge(intervals):
    # Merge overlapping, touching and nested [start, end] integer intervals.
    # Returns a NEW list sorted by start; the input is not modified.
    pairs = []
    for interval in intervals:
        start, end = interval
        if start > end:
            raise ValueError("interval start is greater than end: " + str([start, end]))
        pairs.append([start, end])
    pairs.sort(key=lambda p: p[0])
    out = []
    for start, end in pairs:
        if out and start <= out[-1][1]:
            # Overlapping or touching: extend, never shrink (covers nesting).
            if end > out[-1][1]:
                out[-1][1] = end
        else:
            out.append([start, end])
    return out
