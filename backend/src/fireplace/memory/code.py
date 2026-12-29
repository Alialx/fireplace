"""Finds code related to an API change by searching a repository's functions in Pinecone.

This covers what the static map can't: a function whose URL is only known when it runs.
"""

import asyncio
import hashlib
from collections.abc import Collection

from fireplace.memory.base import MemoryRecord, MemoryStore

MAX_TEXT = 4000
ATTEMPTS = 10  # new records take a few seconds to become searchable


def to_records(sources: dict[str, str], commit: str) -> list[MemoryRecord]:
    return [
        MemoryRecord(
            record_id=hashlib.sha256(key.encode()).hexdigest()[:32],
            kind="code",
            text=f"{key}\n{source[:MAX_TEXT]}",
            metadata={"key": key, "commit": commit},
        )
        for key, source in sources.items()
    ]


async def related(
    memory: MemoryStore,
    namespace: str,
    sources: dict[str, str],
    commit: str,
    query: str,
    unresolved: Collection[str],
    *,
    limit: int = 5,
) -> list[str]:
    """Functions among `unresolved` that rank highest for `query`.

    Search always returns something, so a match alone is no evidence. Only functions that make a
    request the map could not place are considered.
    """
    if not sources or not unresolved:
        return []
    await memory.upsert(namespace, to_records(sources, commit))
    for _ in range(ATTEMPTS):
        # Records of deleted or changed code may still be there, so check commit and key.
        hits = [
            hit.record.metadata["key"]
            for hit in await memory.search(namespace, query, limit=limit)
            if hit.record.metadata.get("commit") == commit
            and hit.record.metadata.get("key") in sources
        ]
        if len(hits) >= min(limit, len(sources)):
            return [key for key in hits if key in unresolved]
        await asyncio.sleep(2)
    raise TimeoutError("the code index did not become searchable")
