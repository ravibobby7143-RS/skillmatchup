import heapq


def order(deps):
    graph = {}
    for name, targets in deps.items():
        graph.setdefault(name, set())
        for t in targets:
            graph[name].add(t)
            graph.setdefault(t, set())
    dependents = {n: [] for n in graph}
    remaining = {}
    for n, ds in graph.items():
        remaining[n] = len(ds)
        for d in ds:
            dependents[d].append(n)
    heap = [n for n in graph if remaining[n] == 0]
    heapq.heapify(heap)
    result = []
    while heap:
        n = heapq.heappop(heap)
        result.append(n)
        for m in dependents[n]:
            remaining[m] -= 1
            if remaining[m] == 0:
                heapq.heappush(heap, m)
    if len(result) < len(graph):
        cycle = _find_cycle(graph, remaining)
        raise ValueError("cycle: " + " -> ".join(cycle))
    return result


def _find_cycle(graph, remaining):
    # Every unprocessed name has at least one unprocessed dependency,
    # so walking dependencies must eventually revisit a name.
    left = set(n for n in graph if remaining[n] > 0)
    cur = min(left)
    path = []
    pos = {}
    while cur not in pos:
        pos[cur] = len(path)
        path.append(cur)
        cur = min(d for d in graph[cur] if d in left)
    cycle = path[pos[cur]:]
    return cycle + [cycle[0]]
