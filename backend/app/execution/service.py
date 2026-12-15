"""Shared execution service: run a skill and persist artifacts + provenance.

Used by both the explicit ``/execute`` endpoint and the conversational chat
endpoint (confirm-then-execute). The service **flushes** but never commits; the
caller owns the transaction so chat can record messages/state atomically.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.db.enums import INFERENCE_TYPES
from app.db.models import Artifact, ProvenanceRecord, Task
from app.execution.runner import RunResult, run_skill
from app.execution.workspace import TaskWorkspace
from app.skills.contract import SkillContract


@dataclass
class ExecutionOutcome:
    run_id: str
    result: RunResult
    summary: dict | None
    inference_type: str | None
    workspace: Path


def read_summary(contract: SkillContract, workspace: Path) -> dict | None:
    for output in contract.outputs:
        if output.kind == "report" and output.path.endswith(".json"):
            path = Path(workspace) / output.path
            if path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    return None
                return data if isinstance(data, dict) else None
    return None


def execute_and_record(
    db: Session,
    task: Task,
    contract: SkillContract,
    inputs: dict[str, Path],
    params: dict[str, Any],
    data_dir: str | Path,
    *,
    confirmed_by: str | None = None,
    trigger_message_id: str | None = None,
) -> ExecutionOutcome:
    run_id = uuid.uuid4().hex[:12]
    workspace = TaskWorkspace.create(
        Path(data_dir) / "workspaces",
        task.project_id,
        task.id,
        run_id=run_id,
    )

    result = run_skill(
        contract, inputs=inputs, params=params, workspace=workspace
    )

    summary = read_summary(contract, workspace.root)
    inference_type = summary.get("inference_type") if summary else None
    if inference_type not in INFERENCE_TYPES:
        inference_type = None

    for artifact in result.artifacts:
        abs_path = (workspace.root / artifact.path).resolve()
        db.add(
            Artifact(
                task_id=task.id,
                kind=artifact.kind,
                path=str(abs_path),
                sha256=artifact.sha256,
                size_bytes=artifact.size_bytes,
                inference_type=inference_type,
                meta_json={
                    "artifact": artifact.artifact,
                    "skill": contract.name,
                    "run_id": run_id,
                },
            )
        )

    payload: dict[str, Any] = {
        "skill": contract.name,
        "version": contract.version,
        "run_id": run_id,
        "params": result.params,
        "inputs": result.inputs,
        "input_hashes": result.input_hashes,
        "exit_code": result.exit_code,
        "ok": result.ok,
        "workspace": str(workspace.root),
    }
    if confirmed_by is not None:
        payload["confirmed_by"] = confirmed_by
    if trigger_message_id is not None:
        payload["trigger_message_id"] = trigger_message_id
    db.add(
        ProvenanceRecord(
            task_id=task.id, record_type="skill_run", payload_json=payload
        )
    )
    db.flush()

    return ExecutionOutcome(
        run_id=run_id,
        result=result,
        summary=summary,
        inference_type=inference_type,
        workspace=workspace.root,
    )
