from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class MemoryRecord:
    record_id: str
    kind: str
    text: str
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class MemoryHit:
    record: MemoryRecord
    score: float


class MemoryStore(Protocol):
    """Hybrid keyword and semantic search. Implementations: Pinecone and pgvector."""

    async def upsert(self, namespace: str, records: Sequence[MemoryRecord]) -> None:
        """Add or replace records in one namespace."""

    async def search(self, namespace: str, query: str, *, limit: int = 10) -> list[MemoryHit]:
        """Return the best matches in one namespace, most relevant first."""
        ...

    async def delete_namespace(self, namespace: str) -> None:
        """Remove everything stored for one namespace."""
