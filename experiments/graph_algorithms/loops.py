import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from itertools import chain
from operator import attrgetter

from graphs import Name, Node

FINISHED = sys.maxsize


def reachable_by_stack(roots: Iterable[Node]) -> frozenset[Node]:
    seen = set(roots)
    waiting = [*seen]
    while waiting:
        for found in waiting.pop().edges:
            if found not in seen:
                seen.add(found)
                waiting.append(found)

    return frozenset(seen)


def reachable_by_levels(roots: Iterable[Node]) -> frozenset[Node]:
    edges: Callable[[Node], tuple[Node, ...]] = attrgetter("edges")
    seen: set[Node] = set()
    level = set(roots)
    while level:
        seen |= level
        level = set(chain.from_iterable(map(edges, level)))
        level -= seen

    return frozenset(seen)


def breadth_first(roots: Iterable[Node]) -> list[Node]:
    order = [*dict.fromkeys(roots)]
    seen = set(order)
    for node in order:
        for found in node.edges:
            if found not in seen:
                seen.add(found)
                order.append(found)

    return order


def components_with_sets(roots: Iterable[Node]) -> list[list[Node]]:
    index: dict[Node, int] = {}
    low: dict[Node, int] = {}
    on_path: set[Node] = set()
    path: list[Node] = []
    found: list[list[Node]] = []
    for root in roots:
        if root in index:
            continue
        index[root] = low[root] = len(index)
        on_path.add(root)
        path.append(root)
        stack = [(root, iter(root.edges))]
        while stack:
            node, edges = stack[-1]
            for target in edges:
                if target not in index:
                    index[target] = low[target] = len(index)
                    on_path.add(target)
                    path.append(target)
                    stack.append((target, iter(target.edges)))
                    break
                if target in on_path and index[target] < low[node]:
                    low[node] = index[target]
            else:
                stack.pop()
                if stack and low[node] < low[stack[-1][0]]:
                    low[stack[-1][0]] = low[node]
                if low[node] == index[node]:
                    group: list[Node] = []
                    while not group or group[-1] is not node:
                        group.append(path.pop())
                    on_path.difference_update(group)
                    found.append(group)

    return found


def components_with_numbers(roots: Iterable[Node]) -> list[list[Node]]:
    numbers: dict[Node, int] = {}
    low: list[int] = []
    nodes: list[Node] = []
    path: list[int] = []
    found: list[list[Node]] = []
    number_of = numbers.get
    for root in roots:
        if root in numbers:
            continue
        node = lowest = numbers[root] = len(low)
        low.append(node)
        nodes.append(root)
        path.append(node)
        edges = iter(root.edges)
        stack: list[tuple[int, int, int, Iterator[Node]]] = []
        start = 0
        while True:
            for target in edges:
                number = number_of(target)
                if number is None:
                    stack.append((node, lowest, start, edges))
                    node = lowest = numbers[target] = len(low)
                    low.append(node)
                    start = len(path)
                    nodes.append(target)
                    path.append(node)
                    edges = iter(target.edges)
                    break
                if low[number] < lowest:
                    lowest = low[number]
            else:
                if lowest == node:
                    members = path[start:]
                    del path[start:]
                    found.append([nodes[member] for member in members])
                    for member in members:
                        low[member] = FINISHED
                    if not stack:
                        break
                    node, lowest, start, edges = stack.pop()
                else:
                    low[node] = finished = lowest
                    node, lowest, start, edges = stack.pop()
                    if finished < lowest:
                        lowest = finished

    return found


def components_with_bounds(roots: Iterable[Node]) -> list[list[Node]]:
    numbers: dict[Node, int] = {}
    path: list[Node] = []
    bounds: list[int] = []
    found: list[list[Node]] = []
    number_of = numbers.get
    for root in roots:
        if root in numbers:
            continue
        start = numbers[root] = 0
        path.append(root)
        bounds.append(0)
        edges = iter(root.edges)
        stack: list[tuple[int, Iterator[Node]]] = []
        while True:
            for target in edges:
                number = number_of(target)
                if number is None:
                    stack.append((start, edges))
                    start = numbers[target] = len(path)
                    path.append(target)
                    bounds.append(start)
                    edges = iter(target.edges)
                    break
                while bounds[-1] > number:
                    bounds.pop()
            else:
                if bounds[-1] == start:
                    bounds.pop()
                    members = path[start:]
                    del path[start:]
                    found.append(members)
                    numbers.update(dict.fromkeys(members, FINISHED))
                if not stack:
                    break
                start, edges = stack.pop()

    return found


def topological(roots: Iterable[Node]) -> list[Node]:
    seen: set[Node] = set()
    order: list[Node] = []
    for root in roots:
        if root in seen:
            continue
        seen.add(root)
        node = root
        edges = iter(root.edges)
        stack: list[tuple[Node, Iterator[Node]]] = []
        while True:
            for target in edges:
                if target not in seen:
                    seen.add(target)
                    stack.append((node, edges))
                    node = target
                    edges = iter(target.edges)
                    break
            else:
                order.append(node)
                if not stack:
                    break
                node, edges = stack.pop()
    order.reverse()

    return order


def topological_by_counting(roots: Iterable[Node]) -> list[Node]:
    waiting_for = dict.fromkeys(roots, 0)
    found = [*waiting_for]
    for node in found:
        for target in node.edges:
            if target in waiting_for:
                waiting_for[target] += 1
            else:
                waiting_for[target] = 1
                found.append(target)
    order = [node for node, count in waiting_for.items() if not count]
    for node in order:
        for target in node.edges:
            waiting_for[target] = left = waiting_for[target] - 1
            if not left:
                order.append(target)
    if len(order) < len(found):
        raise ValueError("the graph has a cycle")

    return order


def dominators_by_paths(root: Node) -> dict[Node, Node]:
    numbers = {root: 0}
    order = [root]
    parent = [0]
    sources: list[list[int]] = [[]]
    number_of = numbers.get
    number = 0
    edges = iter(root.edges)
    stack: list[tuple[int, Iterator[Node]]] = []
    while True:
        for target in edges:
            found = number_of(target)
            if found is None:
                stack.append((number, edges))
                parent.append(number)
                sources.append([number])
                number = numbers[target] = len(order)
                order.append(target)
                edges = iter(target.edges)
                break
            sources[found].append(number)
        else:
            if not stack:
                break
            number, edges = stack.pop()
    ancestor = parent[:]
    highest = [0] * len(order)
    semidominator = [0] * len(order)
    for number in range(len(order) - 1, 0, -1):
        best = parent[number]
        for source in sources[number]:
            best_source = source
            if source > number:
                trail = []
                top = source
                while ancestor[top] > number:
                    trail.append(top)
                    top = ancestor[top]
                root_of_top = ancestor[top]
                least = highest[top]
                for below in reversed(trail):
                    if highest[below] < least:
                        least = highest[below]
                    else:
                        highest[below] = least
                    ancestor[below] = root_of_top
                best_source = highest[source]
            if best_source < best:
                best = best_source
        semidominator[number] = highest[number] = best
    dominator = parent
    for number in range(1, len(order)):
        common = dominator[number]
        while common > semidominator[number]:
            common = dominator[common]
        dominator[number] = common

    return {node: order[common] for node, common in zip(order, dominator, strict=True)}


def dominators(root: Node) -> dict[Node, Node]:
    order = topological((root,))
    numbers = {node: number for number, node in enumerate(order)}
    sources: list[list[int]] = [[] for _ in order]
    for number, node in enumerate(order):
        for target in node.edges:
            sources[numbers[target]].append(number)
    dominator = [-1] * len(order)
    dominator[0] = 0
    changed = True
    while changed:
        changed = False
        for number in range(1, len(order)):
            common = -1
            for start in sources[number]:
                source = start
                if dominator[source] >= 0:
                    if common < 0:
                        common = source
                    while common != source:
                        while source > common:
                            source = dominator[source]
                        while common > source:
                            common = dominator[common]
            if dominator[number] != common:
                dominator[number] = common
                changed = True

    return {node: order[dominator[number]] for number, node in enumerate(order)}


def named_reachable(
    edges: Mapping[Name, tuple[Name, ...]], roots: Iterable[Name]
) -> frozenset[Name]:
    seen = set(roots)
    waiting = [*seen]
    while waiting:
        for found in edges[waiting.pop()]:
            if found not in seen:
                seen.add(found)
                waiting.append(found)

    return frozenset(seen)


def named_components(
    graph: Mapping[Name, tuple[Name, ...]], roots: Iterable[Name]
) -> list[list[Name]]:
    numbers: dict[Name, int] = {}
    low: list[int] = []
    nodes: list[Name] = []
    path: list[int] = []
    found: list[list[Name]] = []
    number_of = numbers.get
    for root in roots:
        if root in numbers:
            continue
        node = lowest = numbers[root] = len(low)
        low.append(node)
        nodes.append(root)
        path.append(node)
        edges = iter(graph[root])
        stack: list[tuple[int, int, int, Iterator[Name]]] = []
        start = 0
        while True:
            for target in edges:
                number = number_of(target)
                if number is None:
                    stack.append((node, lowest, start, edges))
                    node = lowest = numbers[target] = len(low)
                    low.append(node)
                    start = len(path)
                    nodes.append(target)
                    path.append(node)
                    edges = iter(graph[target])
                    break
                if low[number] < lowest:
                    lowest = low[number]
            else:
                if lowest == node:
                    members = path[start:]
                    del path[start:]
                    found.append([nodes[member] for member in members])
                    for member in members:
                        low[member] = FINISHED
                    if not stack:
                        break
                    node, lowest, start, edges = stack.pop()
                else:
                    low[node] = finished = lowest
                    node, lowest, start, edges = stack.pop()
                    if finished < lowest:
                        lowest = finished

    return found
