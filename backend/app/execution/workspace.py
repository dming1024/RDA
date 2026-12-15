"""Per-task execution workspace layout and file hashing.

Layout::

    <base>/<project_id>/<task_id>/
        inputs/      copied, read-only source data
        _resolved/   resolved/intermediate inputs (reserved)
        scripts/     generated glue + run spec
        logs/        captured execution logs
        outputs/     declared output artifacts

Raw inputs are always copied in; the skill never mutates the user's original
file. Every copied input is hashed so provenance can bind to the exact bytes.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

_SAFE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _safe_component(value: str, what: str) -> str:
    if not value or not _SAFE.match(value) or value in (".", ".."):
        raise ValueError(f"unsafe {what} component: {value!r}")
    return value


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class TaskWorkspace:
    root: Path
    inputs: Path
    resolved: Path
    scripts: Path
    logs: Path
    outputs: Path

    @classmethod
    def create(
        cls,
        base: str | Path,
        project_id: str,
        task_id: str,
        run_id: str | None = None,
    ) -> "TaskWorkspace":
        project_id = _safe_component(project_id, "project id")
        task_id = _safe_component(task_id, "task id")
        root = Path(base) / project_id / task_id
        if run_id is not None:
            root = root / _safe_component(run_id, "run id")
        ws = cls(
            root=root,
            inputs=root / "inputs",
            resolved=root / "_resolved",
            scripts=root / "scripts",
            logs=root / "logs",
            outputs=root / "outputs",
        )
        for path in (ws.inputs, ws.resolved, ws.scripts, ws.logs, ws.outputs):
            path.mkdir(parents=True, exist_ok=True)
        return ws
