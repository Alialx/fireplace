"""Saves the Integration Graph and detected changes in PostgreSQL."""

import hashlib
import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

from fireplace_agent.contracts import ApiChange, GraphEdge, GraphNode, RepositoryMap


def _id(connection: Connection[Any], query: str, values: Sequence[Any]) -> UUID:
    row = connection.execute(query.encode(), values).fetchone()
    assert row is not None
    result: UUID = row[0]
    return result


def save_repository(connection: Connection[Any], full_name: str, installation_id: int) -> UUID:
    return _id(
        connection,
        "insert into repositories (full_name, github_installation_id, default_branch)"
        " values (%s, %s, 'main')"
        " on conflict (full_name) do update set full_name = excluded.full_name returning id",
        [full_name, installation_id],
    )


def _save_node(connection: Connection[Any], repository_id: UUID, node: GraphNode) -> UUID:
    return _id(
        connection,
        "insert into graph_nodes (repository_id, kind, key) values (%s, %s, %s)"
        " on conflict (repository_id, kind, key) do update set key = excluded.key returning id",
        [repository_id, node.kind, node.key],
    )


def _save_edge(
    connection: Connection[Any],
    repository_id: UUID,
    ids: dict[GraphNode, UUID],
    edge: GraphEdge,
    commit_sha: str,
) -> None:
    location = edge.location
    connection.execute(
        "insert into graph_edges (repository_id, source_id, target_id, kind, confidence,"
        " commit_sha, source_path, source_line) values (%s, %s, %s, %s, %s, %s, %s, %s)",
        [
            repository_id,
            ids[edge.source],
            ids[edge.target],
            edge.kind,
            edge.confidence,
            commit_sha,
            location.path if location else None,
            location.line if location else None,
        ],
    )


def _edges_of_other_apis(
    connection: Connection[Any], repository_id: UUID, provider: str
) -> set[UUID]:
    """Current edges that touch an endpoint of another provider, or a field of one."""
    rows = connection.execute(
        "with others as (select n.id, n.key from graph_edges e"
        "  join graph_nodes p on p.id = e.source_id and p.kind = 'provider' and p.key <> %s"
        "  join graph_nodes n on n.id = e.target_id and n.kind = 'endpoint'"
        "  where e.repository_id = %s and e.valid_to is null)"
        " select e.id from graph_edges e join graph_nodes x on x.id in (e.source_id, e.target_id)"
        " join others o on x.id = o.id or (x.kind = 'field' and starts_with(x.key, o.key || '#'))"
        " where e.repository_id = %s and e.valid_to is null",
        [provider, repository_id, repository_id],
    )
    return {row[0] for row in rows}


def save_map(
    connection: Connection[Any],
    repository_id: UUID,
    result: RepositoryMap,
    commit_sha: str,
    provider: str,
) -> None:
    """Add new relationships and close ones that are gone, keeping their history.

    A map covers one provider, so it says nothing about the repository's other APIs.
    """
    others = _edges_of_other_apis(connection, repository_id, provider)
    ids = {node: _save_node(connection, repository_id, node) for node in result.nodes}
    current = {
        (row[1], row[2], row[3]): row[0]
        for row in connection.execute(
            "select id, source_id, target_id, kind from graph_edges"
            " where repository_id = %s and valid_to is null and kind = any(%s)",
            [repository_id, ["uses", "contains", "calls", "depends_on", "validates"]],
        )
    }
    seen = set()
    for edge in result.edges:
        key = (ids[edge.source], ids[edge.target], edge.kind)
        seen.add(key)
        if key not in current:
            _save_edge(connection, repository_id, ids, edge, commit_sha)
    gone = [
        edge_id for key, edge_id in current.items() if key not in seen and edge_id not in others
    ]
    connection.execute("update graph_edges set valid_to = now() where id = any(%s)", [gone])


def save_spec(
    connection: Connection[Any],
    repository_id: UUID,
    provider: str,
    url: str,
    document: dict[str, Any],
) -> UUID:
    """Store a specification version, or return the stored one if it hasn't changed."""
    spec_id = _id(
        connection,
        "insert into api_specs (repository_id, provider, url, last_checked_at)"
        " values (%s, %s, %s, now()) on conflict (repository_id, url)"
        " do update set last_checked_at = now() returning id",
        [repository_id, provider, url],
    )
    return save_version(connection, spec_id, document)


def save_version(connection: Connection[Any], spec_id: UUID, document: dict[str, Any]) -> UUID:
    """Store a version of a specification, or return the stored one with the same content."""
    text = json.dumps(document, sort_keys=True, default=str)
    digest = hashlib.sha256(text.encode()).hexdigest()
    row = connection.execute(
        "select id from api_spec_versions where spec_id = %s and content_sha256 = %s",
        [spec_id, digest],
    ).fetchone()
    if row:
        existing: UUID = row[0]
        return existing
    return _id(
        connection,
        "insert into api_spec_versions (spec_id, content_sha256, document)"
        " values (%s, %s, %s) returning id",
        [spec_id, digest, Jsonb(json.loads(text))],
    )


def load_version(connection: Connection[Any], version: UUID) -> dict[str, Any]:
    row = connection.execute(
        "select document from api_spec_versions where id = %s", [version]
    ).fetchone()
    if row is None:
        raise ValueError("the specification version no longer exists")
    document: dict[str, Any] = row[0]
    return document


def save_run(connection: Connection[Any], repository_id: UUID, data: dict[str, Any]) -> None:
    connection.execute(
        "insert into runs (repository_id, data) values (%s, %s)", [repository_id, Jsonb(data)]
    )


def load_run(connection: Connection[Any], repository: str) -> dict[str, Any] | None:
    """The newest run of a repository in which a repair was tried."""
    row = connection.execute(
        "select run.data from runs run join repositories r on r.id = run.repository_id"
        " where r.full_name = %s and jsonb_array_length(run.data->'repairs') > 0"
        " order by run.created_at desc limit 1",
        [repository],
    ).fetchone()
    return row[0] if row else None


def load_monitoring(connection: Connection[Any], names: Sequence[str]) -> list[dict[str, Any]]:
    """The watched APIs of these repositories, and the five newest jobs of each."""
    result: dict[UUID, dict[str, Any]] = {
        row[0]: {"name": row[1], "auto_repair": row[2], "watching": [], "jobs": []}
        for row in connection.execute(
            "select id, full_name, auto_repair from repositories where full_name = any(%s)"
            " order by full_name",
            [list(names)],
        )
    }
    ids = list(result)
    for repository, provider, url, hours, checked, failing in connection.execute(
        "select repository_id, provider, url, extract(epoch from check_interval)::float8 / 3600,"
        " last_checked_at, last_error is not null from api_specs"
        " where repository_id = any(%s) and url like 'https://%%' order by provider, url",
        [ids],
    ):
        result[repository]["watching"].append(
            {
                "provider": provider,
                "url": url,
                "every_hours": hours,
                "last_checked_at": checked,
                "failing": failing,
            }
        )
    for repository, provider, status, outcome, created in connection.execute(
        "select repository_id, provider, status, outcome, created_at from ("
        "  select repository_id, payload->>'provider' as provider, status,"
        "   result->>'status' as outcome, created_at,"
        "   row_number() over (partition by repository_id order by created_at desc) as place"
        "  from jobs where repository_id = any(%s) and role = 'investigate') newest"
        " where place <= 5 order by created_at desc",
        [ids],
    ):
        result[repository]["jobs"].append(
            {"provider": provider, "status": status, "outcome": outcome, "created_at": created}
        )
    return list(result.values())


def may_repair(connection: Connection[Any], repository_id: UUID) -> bool:
    row = connection.execute(
        "select auto_repair from repositories where id = %s", [repository_id]
    ).fetchone()
    return bool(row and row[0])


def find_repair(
    connection: Connection[Any], repository_id: UUID, versions: tuple[UUID, UUID]
) -> int | None:
    """The pull request already opened for this change, at any commit of the repository."""
    row = connection.execute(
        "select i.pull_request_number from investigations i"
        " join investigation_changes ic on ic.investigation_id = i.id"
        " join api_changes c on c.id = ic.change_id"
        " where i.repository_id = %s and i.pull_request_number is not null"
        " and c.old_version_id = %s and c.new_version_id = %s limit 1",
        [repository_id, *versions],
    ).fetchone()
    return row[0] if row else None


def open_investigation(
    connection: Connection[Any],
    repository_id: UUID,
    versions: tuple[UUID, UUID],
    changes: Sequence[ApiChange],
    affected: Sequence[tuple[ApiChange, GraphNode, float]],
    commit_sha: str,
) -> UUID:
    """Record breaking changes and the code they affect. Safe to repeat for one commit."""
    row = connection.execute(
        "select i.id from investigations i"
        " join investigation_changes ic on ic.investigation_id = i.id"
        " join api_changes c on c.id = ic.change_id"
        " where i.repository_id = %s and i.base_commit_sha = %s"
        " and c.old_version_id = %s and c.new_version_id = %s limit 1",
        [repository_id, commit_sha, *versions],
    ).fetchone()
    if row:
        existing: UUID = row[0]
        return existing
    investigation = _id(
        connection,
        "insert into investigations (repository_id, base_commit_sha, status, finished_at)"
        " values (%s, %s, %s, case when %s then null else now() end) returning id",
        [repository_id, commit_sha, "open" if affected else "no_impact", bool(affected)],
    )
    for change in changes:
        change_id = _id(
            connection,
            "insert into api_changes (old_version_id, new_version_id, operation, rule_id,"
            " breaking, description) values (%s, %s, %s, %s, %s, %s) returning id",
            [*versions, change.operation, change.rule_id, change.breaking, change.description],
        )
        connection.execute(
            "insert into investigation_changes values (%s, %s)", [investigation, change_id]
        )
        source = GraphNode(kind="change", key=str(change_id))
        ids = {source: _save_node(connection, repository_id, source)}
        for affected_change, node, confidence in affected:
            if affected_change == change:
                ids[node] = _save_node(connection, repository_id, node)
                edge = GraphEdge(source=source, target=node, kind="affects", confidence=confidence)
                _save_edge(connection, repository_id, ids, edge, commit_sha)
    return investigation
