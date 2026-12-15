"""Project-level conversational agent API (continuous analysis with context)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.llm import LLMProvider, get_llm_provider
from app.agent.project_chat import handle_project_chat
from app.api.v1.schemas import (
    ArtifactOut,
    ExecuteResponse,
    ProjectChatRequest,
    ProjectChatResponse,
    ProjectContextOut,
    ProjectFileOut,
    ProjectMessageOut,
    ProposalOut,
    RunArtifactOut,
    TaskOut,
)
from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.db.models import Artifact, Project, ProjectContext, ProjectMessage, Task
from app.execution.discovery import discover_project_files
from app.execution.paths import PathNotAllowedError, combined_roots
from app.skills.contract import SkillContractError
from app.skills.registry import discover

router = APIRouter(prefix="/projects", tags=["project-chat"])


def _get_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")
    return project


@router.post("/{project_id}/chat", response_model=ProjectChatResponse)
def project_chat(
    project_id: str,
    payload: ProjectChatRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider | None = Depends(get_llm_provider),
):
    project = _get_project(db, project_id)
    if payload.action not in ("message", "confirm", "cancel"):
        raise HTTPException(
            status_code=422, detail=f"invalid action {payload.action!r}"
        )
    if payload.skill:
        try:
            registry = discover(settings.skills_dir)
            registry.get(payload.skill)
        except SkillContractError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        result = handle_project_chat(
            db,
            project,
            content=payload.content,
            action=payload.action,
            attachments=payload.attachments,
            explicit_skill=payload.skill,
            settings=settings,
            llm=llm,
        )
    except PathNotAllowedError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SkillContractError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    execution = (
        ExecuteResponse(**result.execution) if result.execution is not None else None
    )
    return ProjectChatResponse(
        project_id=result.project_id,
        state=result.state,
        intent=result.intent,
        action=result.action,
        skill=result.skill,
        task_id=result.task_id,
        assistant=ProjectMessageOut.model_validate(result.assistant),
        missing_fields=result.missing_fields,
        question=result.question,
        proposal=ProposalOut(**result.proposal) if result.proposal else None,
        context=[
            ProjectContextOut.model_validate(item) for item in result.context
        ],
        execution=execution,
        artifacts=[RunArtifactOut(**a) for a in result.artifacts],
        degraded=result.degraded,
        note=result.note,
    )


@router.get("/{project_id}/messages", response_model=list[ProjectMessageOut])
def list_messages(project_id: str, limit: int | None = None, db: Session = Depends(get_db)):
    _get_project(db, project_id)
    stmt = (
        select(ProjectMessage)
        .where(ProjectMessage.project_id == project_id)
        .order_by(ProjectMessage.created_at)
    )
    rows = list(db.execute(stmt).scalars())
    if limit is not None and limit > 0:
        rows = rows[-limit:]
    return rows


@router.get("/{project_id}/context", response_model=list[ProjectContextOut])
def list_context(project_id: str, db: Session = Depends(get_db)):
    _get_project(db, project_id)
    stmt = (
        select(ProjectContext)
        .where(ProjectContext.project_id == project_id)
        .order_by(ProjectContext.field_key)
    )
    return list(db.execute(stmt).scalars())


@router.get("/{project_id}/artifacts", response_model=list[ArtifactOut])
def list_artifacts(project_id: str, db: Session = Depends(get_db)):
    _get_project(db, project_id)
    stmt = (
        select(Artifact)
        .join(Task, Task.id == Artifact.task_id)
        .where(Task.project_id == project_id)
        .order_by(Artifact.created_at)
    )
    return list(db.execute(stmt).scalars())


@router.get("/{project_id}/tasks", response_model=list[TaskOut])
def list_tasks(project_id: str, db: Session = Depends(get_db)):
    _get_project(db, project_id)
    stmt = (
        select(Task)
        .where(Task.project_id == project_id)
        .order_by(Task.created_at)
    )
    return list(db.execute(stmt).scalars())


@router.get("/{project_id}/files", response_model=list[ProjectFileOut])
def list_files(
    project_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    project = _get_project(db, project_id)
    roots = combined_roots(project.data_root, settings.allowed_root_list())
    files = discover_project_files(db, project, roots)
    db.commit()
    return [ProjectFileOut(**item) for item in files]
