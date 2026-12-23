import heapq


def _find_cycle(remaining, graph):
    start = min(remaining)
    path = [start]
    position = {start: 0}
    node = start
    while True:
        nxt = min(d for d in graph[node] if d in remaining)
        if nxt in position:
            return path[position[nxt]:] + [nxt]
        position[nxt] = len(path)
        path.append(nxt)
        node = nxt


def order(deps):
    graph = {}
    for name, targets in deps.items():
        graph.setdefault(name, set()).update(targets)
        for t in targets:
            graph.setdefault(t, set())
    dependents = {name: [] for name in graph}
    for name, targets in graph.items():
        for t in targets:
            dependents[t].append(name)
    pending = {name: len(targets) for name, targets in graph.items()}
    ready = [name for name, count in pending.items() if count == 0]
    heapq.heapify(ready)
    result = []
    while ready:
        name = heapq.heappop(ready)
        result.append(name)
        for parent in dependents[name]:
            pending[parent] -= 1
            if pending[parent] == 0:
                heapq.heappush(ready, parent)
    if len(result) != len(graph):
        remaining = set(graph) - set(result)
        cycle = _find_cycle(remaining, graph)
        raise ValueError("cycle: " + " -> ".join(cycle))
    return result
