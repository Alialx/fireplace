"""Hybrid search in Pinecone: BM25 and dense embeddings over the same text field."""

import asyncio
import time
from collections.abc import Sequence
from itertools import batched
from typing import Any
from urllib.parse import quote

import httpx2
from pinecone import NotFoundError, Pinecone

from fireplace.memory.base import MemoryHit, MemoryRecord

EMBED_MODEL = "llama-text-embed-v2"
MAX_BATCH = 96  # Pinecone's limit for writes that embed text
METADATA_PREFIX = "meta_"
SCHEMA: dict[str, Any] = {
    "fields": {
        "text": {
            "type": "string",
            "full_text_search": {"language": "en"},
            "embed": {"model": EMBED_MODEL},
        }
    }
}
DEPLOYMENT = {"deployment_type": "managed", "cloud": "aws", "region": "us-east-1"}
READY_SECONDS = 120
API_VERSION = "2026-10"
ATTEMPTS = 4  # the official client also retries brief failures


def create_index(api_key: str, name: str) -> bool:
    """Create the index and wait until it is ready. Returns False if it already exists."""
    client = Pinecone(api_key=api_key)
    if client.has_index(name):
        return False
    client.indexes.create(
        name=name,
        schema=SCHEMA,
        deployment=DEPLOYMENT,
        timeout=READY_SECONDS,
    )
    return True


def to_document(record: MemoryRecord) -> dict[str, Any]:
    metadata = {METADATA_PREFIX + key: value for key, value in record.metadata.items()}
    return {"_id": record.record_id, "text": record.text, "kind": record.kind, **metadata}


def search_body(query: str, limit: int) -> dict[str, Any]:
    return {
        "top_k": limit,
        "score_by": [
            {"type": "text", "fields": ["text"], "query": query},
            {"type": "embed", "fields": ["text"], "query": query},
        ],
        "fusion": {"type": "rrf"},
        "include_fields": ["*"],
    }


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

    @staticmethod
    def exists(api_key: str, index_name: str) -> bool:
        return Pinecone(api_key=api_key).has_index(index_name)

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
            **search_body(query, limit),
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


class PineconeConnector:
    """The same index through a Sprites connector, which the official client can't use."""

    def __init__(self, client: httpx2.Client, address: str, index_name: str) -> None:
        self._client = client
        self._address, self._name = address, index_name
        self._url = f"{address}/indexes/{quote(index_name, safe='')}"

    def _send(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx2.Response:
        headers = {"X-Pinecone-Api-Version": API_VERSION}
        for attempt in range(ATTEMPTS):
            response = self._client.request(method, self._url + path, json=body, headers=headers)
            if response.status_code != 429 and response.status_code < 500:
                break
            if attempt < ATTEMPTS - 1:
                time.sleep(2**attempt)
        if response.status_code != 404:
            response.raise_for_status()
        return response

    def exists(self) -> bool:
        return self._send("GET", "").status_code != 404

    def create(self) -> bool:
        """Create the index and wait until it is ready. Returns False if it already exists."""
        if self.exists():
            return False
        response = self._client.post(
            f"{self._address}/indexes",
            json={"name": self._name, "schema": SCHEMA, "deployment": DEPLOYMENT},
            headers={"X-Pinecone-Api-Version": API_VERSION},
        )
        response.raise_for_status()
        deadline = time.monotonic() + READY_SECONDS
        while not self._send("GET", "").json().get("status", {}).get("ready"):
            if time.monotonic() > deadline:
                raise TimeoutError("the index was created but is not ready yet")
            time.sleep(2)
        return True

    async def upsert(self, namespace: str, records: Sequence[MemoryRecord]) -> None:
        path = f"/namespaces/{quote(namespace, safe='')}/documents/upsert"
        for batch in batched(records, MAX_BATCH):
            body = {"documents": [to_document(record) for record in batch]}
            response = await asyncio.to_thread(self._send, "POST", path, body)
            response.raise_for_status()

    async def search(self, namespace: str, query: str, *, limit: int = 10) -> list[MemoryHit]:
        path = f"/namespaces/{quote(namespace, safe='')}/documents/search"
        response = await asyncio.to_thread(self._send, "POST", path, search_body(query, limit))
        response.raise_for_status()
        return [
            MemoryHit(from_document(match), match.get("_score") or 0.0)
            for match in response.json()["matches"]
        ]

    async def delete_namespace(self, namespace: str) -> None:
        raise NotImplementedError("the connector can't delete a namespace; use a Pinecone key")
