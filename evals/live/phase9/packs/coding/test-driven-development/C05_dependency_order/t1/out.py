import heapq


def order(deps):
    nodes = set(deps)
    for needs in deps.values():
        nodes.update(needs)

    pending = {}
    dependents = {name: [] for name in nodes}
    for name in nodes:
        needs = set(deps.get(name, ()))
        pending[name] = len(needs)
        for dep in needs:
            dependents[dep].append(name)

    ready = [name for name in nodes if pending[name] == 0]
    heapq.heapify(ready)

    result = []
    while ready:
        name = heapq.heappop(ready)
        result.append(name)
        for parent in dependents[name]:
            pending[parent] -= 1
            if pending[parent] == 0:
                heapq.heappush(ready, parent)

    if len(result) != len(nodes):
        raise ValueError("cycle: " + " -> ".join(_find_cycle(deps, pending)))
    return result


def _find_cycle(deps, pending):
    remaining = [name for name in pending if pending[name] > 0]
    current = min(remaining)
    path = []
    position = {}
    while current not in position:
        position[current] = len(path)
        path.append(current)
        current = min(
            dep for dep in deps.get(current, ()) if pending.get(dep, 0) > 0
        )
    return path[position[current]:] + [current]
