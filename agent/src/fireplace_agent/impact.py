"""Finds the code affected by an API change by walking the graph from what changed."""

from collections.abc import Sequence

from fireplace_agent.contracts import ApiChange, GraphEdge, GraphNode, Impact

# Used when a field changed but no code was seen reading it, only calling its endpoint.
CALLS_ENDPOINT_ONLY = 0.3


def trace(change: ApiChange, edges: Sequence[GraphEdge]) -> list[Impact]:
    """Affected functions, most certain first. A path is as certain as its weakest edge."""
    endpoint = GraphNode(kind="endpoint", key=change.operation)
    start, certainty = endpoint, 1.0
    if change.field:
        field = GraphNode(kind="field", key=f"{change.operation}#{change.field}")
        if any(edge.target == field and edge.kind == "depends_on" for edge in edges):
            start = field
        else:
            certainty = CALLS_ENDPOINT_ONLY

    best = {start: certainty}
    direct: set[GraphNode] = set()
    pending = [start]
    while pending:
        target = pending.pop()
        for edge in edges:
            if edge.target != target or edge.kind not in ("calls", "depends_on"):
                continue
            confidence = min(best[target], edge.confidence)
            if target == start:
                direct.add(edge.source)
            if confidence > best.get(edge.source, 0):
                best[edge.source] = confidence
                pending.append(edge.source)
    impacts = [
        Impact(node=node, confidence=confidence, direct=node in direct)
        for node, confidence in best.items()
        if node.kind == "function"
    ]
    return sorted(impacts, key=lambda i: (not i.direct, -i.confidence, i.node.key))
