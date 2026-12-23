import heapq


def order(deps):
    graph = {}
    for name, targets in deps.items():
        graph.setdefault(name, set())
        for target in targets:
            graph[name].add(target)
            graph.setdefault(target, set())

    dependents = {name: [] for name in graph}
    remaining = {}
    for name, needs in graph.items():
        remaining[name] = len(needs)
        for need in needs:
            dependents[need].append(name)

    ready = [name for name in graph if remaining[name] == 0]
    heapq.heapify(ready)
    result = []
    while ready:
        name = heapq.heappop(ready)
        result.append(name)
        for dependent in dependents[name]:
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                heapq.heappush(ready, dependent)

    if len(result) != len(graph):
        raise ValueError("cycle: " + " -> ".join(_find_cycle(graph, remaining)))
    return result


def _find_cycle(graph, remaining):
    # Every unplaced name has at least one unplaced dependency, so walking
    # dependency edges from any unplaced name must eventually revisit a name.
    stuck = [name for name in graph if remaining[name] > 0]
    path = []
    position = {}
    current = min(stuck)
    while current not in position:
        position[current] = len(path)
        path.append(current)
        current = min(need for need in graph[current] if remaining[need] > 0)
    return path[position[current]:] + [current]
