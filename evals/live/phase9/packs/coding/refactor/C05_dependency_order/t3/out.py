import heapq


def order(deps):
    graph = {}
    for name, targets in deps.items():
        graph.setdefault(name, set())
        for target in targets:
            graph[name].add(target)
            graph.setdefault(target, set())

    dependents = {name: [] for name in graph}
    for name, targets in graph.items():
        for target in targets:
            dependents[target].append(name)
    remaining = {name: len(targets) for name, targets in graph.items()}
    heap = [name for name, count in remaining.items() if count == 0]
    heapq.heapify(heap)
    result = []
    while heap:
        name = heapq.heappop(heap)
        result.append(name)
        for dependent in dependents[name]:
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                heapq.heappush(heap, dependent)

    if len(result) < len(graph):
        raise ValueError("cycle: " + " -> ".join(_find_cycle(graph, remaining)))
    return result


def _find_cycle(graph, remaining):
    stuck = [name for name, count in remaining.items() if count > 0]
    node = min(stuck)
    path = []
    position = {}
    while node not in position:
        position[node] = len(path)
        path.append(node)
        node = min(t for t in graph[node] if remaining[t] > 0)
    return path[position[node]:] + [node]
