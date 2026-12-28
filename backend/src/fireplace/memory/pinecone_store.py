"""Hybrid search in Pinecone: BM25 and dense embeddings over the same text field."""

import asyncio
from collections.abc import Sequence
from itertools import batched
from typing import Any

from pinecone import NotFoundError, Pinecone

from fireplace.memory.base import MemoryHit, MemoryRecord

EMBED_MODEL = "llama-text-embed-v2"
MAX_BATCH = 96  # Pinecone's limit for writes that embed text
METADATA_PREFIX = "meta_"


def create_index(api_key: str, name: str) -> bool:
    """Create the index and wait until it is ready. Returns False if it already exists."""
    client = Pinecone(api_key=api_key)
    if client.has_index(name):
        return False
    client.indexes.create(
        name=name,
        schema={
            "fields": {
                "text": {
                    "type": "string",
                    "full_text_search": {"language": "en"},
                    "embed": {"model": EMBED_MODEL},
                }
            }
        },
        deployment={"deployment_type": "managed", "cloud": "aws", "region": "us-east-1"},
        timeout=120,
    )
    return True


def to_document(record: MemoryRecord) -> dict[str, Any]:
    metadata = {METADATA_PREFIX + key: value for key, value in record.metadata.items()}
    return {"_id": record.record_id, "text": record.text, "kind": record.kind, **metadata}


def from_document(document: dict[str, Any]) -> MemoryRecord:
    return MemoryRecord(
        record_id=document["_id"],
        kind=document["kind"],
        text=document["text"],
        metadata={
            key.removeprefix(METADATA_PREFIX): value
            for key, value in document.items()
            if key.startswith(METADATA_PREFIX)
        },
    )


class PineconeMemory:
    def __init__(self, api_key: str, index_name: str) -> None:
        self._index = Pinecone(api_key=api_key).index(name=index_name)

    async def upsert(self, namespace: str, records: Sequence[MemoryRecord]) -> None:
        for batch in batched(records, MAX_BATCH):
            await asyncio.to_thread(
                self._index.documents.upsert,
                namespace=namespace,
                documents=[to_document(record) for record in batch],
            )

    async def search(self, namespace: str, query: str, *, limit: int = 10) -> list[MemoryHit]:
        response = await asyncio.to_thread(
            self._index.documents.search,
            namespace=namespace,
            top_k=limit,
            score_by=[
                {"type": "text", "fields": ["text"], "query": query},
                {"type": "embed", "fields": ["text"], "query": query},
            ],
            fusion={"type": "rrf"},
            include_fields=["*"],
        )
        return [
            MemoryHit(from_document(match.to_dict()), match.score or 0.0)
            for match in response.matches
        ]

    async def delete_namespace(self, namespace: str) -> None:
        try:
            await asyncio.to_thread(self._index.namespaces.delete, name=namespace)
        except NotFoundError:
            pass
