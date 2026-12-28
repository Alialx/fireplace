"""Sentinel: compares API specifications and classifies changes with oasdiff."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from fireplace_agent.contracts import ApiChange, JobRequest

WARNING = 2  # oasdiff levels: 1 information, 2 possibly breaking, 3 breaking


def parse_changes(output: str, provider: str) -> list[ApiChange]:
    changes = []
    for item in json.loads(output or "null") or []:
        if "path" not in item:
            continue
        field = None
        if "property" in item["id"] and (quoted := re.search(r"`([^`]+)`", item["text"])):
            field = quoted.group(1).split("/")[-1]
        changes.append(
            ApiChange(
                provider=provider,
                operation=f"{item['operation']} {item['path']}",
                rule_id=item["id"],
                breaking=item["level"] >= WARNING,
                description=item["text"],
                field=field,
            )
        )
    return changes


def compare(old: Path, new: Path, provider: str, executable: str | None = None) -> list[ApiChange]:
    executable = executable or os.environ.get("OASDIFF_PATH") or shutil.which("oasdiff")
    executable = shutil.which(Path(executable).resolve()) if executable else None
    if not executable:
        raise RuntimeError("oasdiff was not found; install it or set OASDIFF_PATH")
    # External references are off, so a specification can't make us read other files or hosts.
    command = [executable, "changelog", "--allow-external-refs=false", "-f", "json"]
    result = subprocess.run(
        [*command, str(old), str(new)], capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    if result.returncode != 0:
        raise RuntimeError(f"oasdiff failed with exit code {result.returncode}: {result.stderr}")
    return parse_changes(result.stdout, provider)


def handle(request: JobRequest) -> dict[str, Any]:
    payload = request.payload
    changes = compare(Path(payload["old"]), Path(payload["new"]), payload["provider"])
    return {"changes": [change.model_dump(mode="json") for change in changes]}
