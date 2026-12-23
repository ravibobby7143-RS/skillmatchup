def merge(intervals):
    # Validate every pair first, so bad input raises before any work is done.
    pairs = []
    for pair in intervals:
        start, end = pair
        if start > end:
            raise ValueError(str((start, end)))
        pairs.append((start, end))
    # Sort the copies, never the list that was passed in.
    pairs.sort()
    out = []
    for start, end in pairs:
        # Overlapping or touching: start is at or before the current end.
        if out and start <= out[-1][1]:
            # Take the max so a nested interval cannot shrink the merged end.
            if end > out[-1][1]:
                out[-1][1] = end
        else:
            out.append([start, end])
    return out
