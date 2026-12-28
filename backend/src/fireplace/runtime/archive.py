"""Packs a repository for upload to a workspace."""

import io
import tarfile
from pathlib import Path

SKIPPED = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".tox"}


def _keep(item: tarfile.TarInfo) -> tarfile.TarInfo | None:
    name = Path(item.name).name
    is_secret = name == ".env" or name.endswith(".pem")
    return None if name in SKIPPED or is_secret or item.issym() or item.islnk() else item


def pack(repository: Path) -> bytes:
    """A .tar.gz without installed packages, caches, links, .env files or private keys."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        archive.add(repository, ".", filter=_keep)
    return buffer.getvalue()
