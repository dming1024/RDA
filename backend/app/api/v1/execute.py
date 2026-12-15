from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import (
    ArtifactOut,
    ExecuteRequest,
    ExecuteResponse,
    RunArtifactOut,
)
from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.db.models import Artifact, Project, Task
from app.execution.paths import PathNotAllowedError, combined_roots, ensure_allowed_files
from app.execution.runner import ExecutionError
from app.execution.service import ExecutionOutcome, execute_and_record
from app.skills.contract import SkillContractError
from app.skills.registry import discover

router = APIRouter(prefix="/tasks", tags=["execute"])


def _to_run_artifacts(outcome: ExecutionOutcome) -> list[RunArtifactOut]:
    return [
        RunArtifactOut(
            artifact=artifact.artifact,
            kind=artifact.kind,
            path=str((outcome.workspace / artifact.path).resolve()),
            size_bytes=artifact.size_bytes,
            sha256=artifact.sha256,
        )
        for artifact in outcome.result.artifacts
    ]


@router.post("/{task_id}/execute", response_model=ExecuteResponse)
def execute_task(
    task_id: str,
    payload: ExecuteRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")

    try:
        registry = discover(settings.skills_dir)
    except SkillContractError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    try:
        contract = registry.get(payload.skill)
    except SkillContractError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    project = db.get(Project, task.project_id) if task.project_id else None
    roots = combined_roots(
        project.data_root if project is not None else None,
        settings.allowed_root_list(),
    )
    try:
        inputs = ensure_allowed_files(payload.inputs, roots)
    except PathNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    try:
        outcome = execute_and_record(
            db, task, contract, inputs, payload.params, settings.data_dir
        )
    except SkillContractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ExecutionError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc

    db.commit()
    result = outcome.result
    return ExecuteResponse(
        task_id=task.id,
        run_id=outcome.run_id,
        skill=result.skill,
        ok=result.ok,
        exit_code=result.exit_code,
        params=result.params,
        inputs=result.inputs,
        input_hashes=result.input_hashes,
        summary=outcome.summary,
        artifacts=_to_run_artifacts(outcome),
        workspace=str(outcome.workspace),
        stdout=result.stdout,
        stderr=result.stderr,
    )


@router.get("/{task_id}/artifacts", response_model=list[ArtifactOut])
def list_artifacts(task_id: str, db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    stmt = (
        select(Artifact)
        .where(Artifact.task_id == task_id)
        .order_by(Artifact.created_at)
    )
    return list(db.execute(stmt).scalars())


@router.get("/{task_id}/artifacts/{artifact_id}/download")
def download_artifact(
    task_id: str,
    artifact_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    artifact = db.get(Artifact, artifact_id)
    if artifact is None or artifact.task_id != task_id:
        raise HTTPException(status_code=404, detail="artifact not found")
    path = Path(artifact.path).resolve()
    workspaces_root = (Path(settings.data_dir) / "workspaces").resolve()
    if workspaces_root not in path.parents:
        raise HTTPException(status_code=403, detail="artifact path is not a workspace output")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="artifact file missing")
    return FileResponse(path, filename=path.name)
