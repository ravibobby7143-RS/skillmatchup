def merge(intervals):
    # Return a NEW list sorted by start, with overlapping, touching and nested intervals merged.
    # The input is not modified; a pair with start > end raises ValueError.
    pairs = []
    for iv in intervals:
        start, end = iv
        if start > end:
            raise ValueError("start greater than end in interval")
        pairs.append([start, end])
    pairs.sort()
    out = []
    for start, end in pairs:
        if out and start <= out[-1][1]:
            if end > out[-1][1]:
                out[-1][1] = end
        else:
            out.append([start, end])
    return out
