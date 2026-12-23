import heapq


def order(deps):
    nodes = set(deps)
    for required in deps.values():
        nodes.update(required)

    needs = {name: set(deps.get(name, ())) for name in nodes}
    dependents = {name: [] for name in nodes}
    for name, required in needs.items():
        for dep in required:
            dependents[dep].append(name)

    remaining = {name: len(required) for name, required in needs.items()}
    ready = [name for name in nodes if remaining[name] == 0]
    heapq.heapify(ready)

    result = []
    while ready:
        name = heapq.heappop(ready)
        result.append(name)
        for dependent in dependents[name]:
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                heapq.heappush(ready, dependent)

    if len(result) != len(nodes):
        raise ValueError(_cycle_message(needs, remaining))
    return result


def _cycle_message(needs, remaining):
    stuck = {name for name, count in remaining.items() if count > 0}
    current = min(stuck)
    path = [current]
    position = {current: 0}
    while True:
        nxt = min(dep for dep in needs[current] if dep in stuck)
        if nxt in position:
            cycle = path[position[nxt]:] + [nxt]
            return "cycle: " + " -> ".join(cycle)
        position[nxt] = len(path)
        path.append(nxt)
        current = nxt
