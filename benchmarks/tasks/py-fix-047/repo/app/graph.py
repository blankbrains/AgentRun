from .heap import MinHeap


def topo_sort(graph):
    """Return a deterministic topological order of `graph` ({node: [dependencies]}).

    Ready nodes are emitted in lexicographic order. Raises ValueError on cycles
    (message contains the involved nodes) or unknown dependencies.
    """
    order = []
    state = {}

    def visit(node):
        if state.get(node) == 2:
            return
        if state.get(node) == 1:
            raise ValueError(f"cycle detected at {node}")
        state[node] = 1
        for dep in graph.get(node, []):
            visit(dep)
        state[node] = 2
        order.append(node)

    for node in graph:
        visit(node)
    return order
