"""Creates the database tables and search index: `uv run python -m fireplace.setup`.

Safe to run again: anything that already exists is left alone.
"""

from pathlib import Path

import psycopg

from fireplace.config import Settings
from fireplace.memory.pinecone_store import create_index
from fireplace.services import Services

MIGRATIONS = Path(__file__).parents[2] / "migrations"
LOCK_ID = 7_304_551


def migrate(database_url: str) -> list[str]:
    """Apply new migrations in one transaction and return their names."""
    applied = []
    with psycopg.connect(database_url, connect_timeout=10) as connection:
        connection.execute("select pg_advisory_xact_lock(%s)", [LOCK_ID])
        connection.execute(
            "create table if not exists schema_migrations"
            " (name text primary key, applied_at timestamptz not null default now())"
        )
        connection.execute("alter table schema_migrations enable row level security")
        done = {row[0] for row in connection.execute("select name from schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            connection.execute(path.read_text(encoding="utf-8"))
            connection.execute("insert into schema_migrations (name) values (%s)", [path.name])
            applied.append(path.name)
    return applied


def main() -> None:
    settings = Settings()
    if settings.database_url is None:
        raise SystemExit("FIREPLACE_DATABASE_URL is not set")
    applied = migrate(settings.database_url.get_secret_value())
    print("database:", ", ".join(applied) if applied else "already up to date")

    if Services(settings).index_exists():
        print("pinecone: index already exists")
        return
    if settings.pinecone_api_key is None:
        raise SystemExit("creating the index needs PINECONE_API_KEY, this one time")
    created = create_index(settings.pinecone_api_key.get_secret_value(), settings.pinecone_index)
    print("pinecone:", "index created" if created else "index already exists")


if __name__ == "__main__":
    main()
