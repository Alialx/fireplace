import asyncio
import os
import time
import uuid

import pytest

from fireplace.config import Settings
from fireplace.memory import MemoryRecord
from fireplace.memory.pinecone_store import PineconeMemory, from_document, to_document

RECORDS = [
    MemoryRecord(
        "rename",
        "lesson",
        "The field customer.default_source was removed. Read payment "
        "details from invoice_settings.default_payment_method instead.",
    ),
    MemoryRecord("auth", "lesson", "Requests now need a bearer token in the Authorization header."),
    MemoryRecord("paging", "lesson", "List endpoints switched from page numbers to cursors."),
]


def test_records_survive_conversion() -> None:
    record = MemoryRecord("1", "lesson", "text", {"provider": "example", "kind": "other"})
    assert from_document(to_document(record)) == record


@pytest.mark.skipif(not os.getenv("FIREPLACE_LIVE_TESTS"), reason="uses a real Pinecone index")
def test_live_hybrid_search_matches_exact_names_and_meaning() -> None:
    settings = Settings()
    assert settings.pinecone_api_key is not None
    memory = PineconeMemory(settings.pinecone_api_key.get_secret_value(), settings.pinecone_index)
    namespace = f"test-{uuid.uuid4().hex}"

    async def best_match(query: str) -> str | None:
        hits = await memory.search(namespace, query, limit=3)
        return hits[0].record.record_id if len(hits) == len(RECORDS) else None

    async def scenario() -> dict[str, str | None]:
        await memory.upsert(namespace, RECORDS)
        queries = {"customer.default_source": "rename", "how do I sign in to the API?": "auth"}
        deadline = time.monotonic() + 60  # new records can take up to a minute to appear
        while True:
            found = {query: await best_match(query) for query in queries}
            if found == queries or time.monotonic() > deadline:
                return found
            await asyncio.sleep(2)

    try:
        assert asyncio.run(scenario()) == {
            "customer.default_source": "rename",
            "how do I sign in to the API?": "auth",
        }
    finally:
        asyncio.run(memory.delete_namespace(namespace))
