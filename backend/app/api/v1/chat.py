"""Conversational endpoint: extract -> interview -> confirm -> execute.

The LLM only proposes field patches; every value is validated against the
skill contract, and ``agent_inferred`` values never become confirmed without an
explicit user turn. Confirmation is in-conversation and is NOT a tamper-proof
approval record.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agent.context import (
    build_proposal,
    compute_readiness,
    get_context_map,
    list_context,
    required_keys,
    upsert_field,
)
from app.agent.extract import ExtractionResult, extract_turn, select_skill
from app.agent.interview import (
    InvalidStateError,
    guard_active,
    guard_confirm,
    is_affirmative,
    is_negative,
    next_question,
)
from app.agent.llm import DisabledProvider, LLMProvider, get_llm_provider
from app.api.v1.schemas import (
    ChatRequest,
    ChatResponse,
    ExecuteResponse,
    ProposalOut,
    RunArtifactOut,
)
from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.db.models import ConversationMessage, Project, Task
from app.execution.paths import PathNotAllowedError, combined_roots, ensure_allowed_files
from app.execution.runner import ExecutionError
from app.execution.service import ExecutionOutcome, execute_and_record
from app.skills.contract import SkillContract, SkillContractError
from app.skills.registry import SkillRegistry, discover

router = APIRouter(prefix="/tasks", tags=["chat"])

VALID_ACTIONS = ("message", "confirm_run")


def _add_message(
    db: Session, task_id: str, role: str, message_type: str, content: str
) -> ConversationMessage:
    message = ConversationMessage(
        task_id=task_id, role=role, message_type=message_type, content=content
    )
    db.add(message)
    db.flush()
    db.refresh(message)
    return message


def _join_notes(*notes: str) -> str | None:
    items = [note for note in notes if note]
    return "; ".join(items) if items else None


def _proposal_text(proposal: dict) -> str:
    lines = [f"准备执行技能 {proposal['skill']}。", "输入："]
    lines += [f"- {key}: {value}" for key, value in proposal["inputs"].items()]
    lines.append("参数：")
    lines += [f"- {key}: {value}" for key, value in proposal["params"].items()]
    if proposal["defaults_applied"]:
        lines.append("默认项：" + "、".join(proposal["defaults_applied"]))
    lines.append("确认无误请回复“确认/运行”，或使用 action=confirm_run。")
    return "\n".join(lines)


def _result_text(outcome: ExecutionOutcome) -> str:
    summary = outcome.summary or {}
    return (
        f"分析完成（{summary.get('method')}，{summary.get('inference_type')}）。"
        f"显著基因 {summary.get('n_significant')} 个"
        f"（上调 {summary.get('n_up')}，下调 {summary.get('n_down')}）。"
        "产物已写入项目工作区 outputs 目录。"
    )


def _exec_response(outcome: ExecutionOutcome, task_id: str) -> ExecuteResponse:
    result = outcome.result
    artifacts = [
        RunArtifactOut(
            artifact=artifact.artifact,
            kind=artifact.kind,
            path=str((outcome.workspace / artifact.path).resolve()),
            size_bytes=artifact.size_bytes,
            sha256=artifact.sha256,
        )
        for artifact in result.artifacts
    ]
    return ExecuteResponse(
        task_id=task_id,
        run_id=outcome.run_id,
        skill=result.skill,
        ok=result.ok,
        exit_code=result.exit_code,
        params=result.params,
        inputs=result.inputs,
        input_hashes=result.input_hashes,
        summary=outcome.summary,
        artifacts=artifacts,
        workspace=str(outcome.workspace),
        stdout=result.stdout,
        stderr=result.stderr,
    )


def _resolve_contract(
    registry: SkillRegistry, task: Task, payload: ChatRequest, llm: LLMProvider | None
) -> tuple[SkillContract | None, str | None]:
    if payload.skill:
        try:
            return registry.get(payload.skill), None
        except SkillContractError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    names = registry.names()
    if task.analysis_type in names:
        return registry.get(task.analysis_type), None
    if len(names) == 1:
        return registry.get(names[0]), None
    chosen = select_skill(names, payload.content, llm)
    if chosen is not None:
        return registry.get(chosen), None
    return None, "请选择技能：" + "、".join(names)


@router.post("/{task_id}/chat", response_model=ChatResponse)
def chat(
    task_id: str,
    payload: ChatRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider | None = Depends(get_llm_provider),
):
    if payload.action not in VALID_ACTIONS:
        raise HTTPException(status_code=422, detail=f"invalid action {payload.action!r}")

    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    try:
        guard_active(task)
    except InvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if task.state == "created":
        task.state = "understanding"

    try:
        registry = discover(settings.skills_dir)
    except SkillContractError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    contract, skill_question = _resolve_contract(registry, task, payload, llm)
    if contract is None:
        _add_message(db, task.id, "user", "text", payload.content or "")
        task.state = "interview"
        assistant = _add_message(db, task.id, "agent", "question", skill_question or "")
        db.commit()
        return ChatResponse(
            task_id=task.id,
            state=task.state,
            action=payload.action,
            assistant=assistant,
            missing_fields=[],
            question=skill_question,
            proposal=None,
            context=list_context(db, task.id),
            execution=None,
            degraded=False,
            note=None,
        )

    project = db.get(Project, task.project_id) if task.project_id else None
    roots = combined_roots(
        project.data_root if project is not None else None,
        settings.allowed_root_list(),
    )
    task.analysis_type = contract.name

    wants_confirm = payload.action == "confirm_run" or (
        task.state == "awaiting_execution_approval"
        and not payload.attachments
        and is_affirmative(payload.content)
    )

    if wants_confirm:
        try:
            guard_confirm(task)
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        user_message = _add_message(
            db, task.id, "user", "text", payload.content or "(confirm_run)"
        )
        readiness = compute_readiness(
            contract, get_context_map(db, task.id), roots
        )
        if not readiness.ready:
            task.state = "interview"
            question = next_question(contract, readiness)
            assistant = _add_message(db, task.id, "agent", "question", question)
            db.commit()
            return ChatResponse(
                task_id=task.id,
                state=task.state,
                action=payload.action,
                assistant=assistant,
                missing_fields=readiness.missing,
                question=question,
                proposal=None,
                context=list_context(db, task.id),
                execution=None,
                degraded=False,
                note=None,
            )

        try:
            inputs = ensure_allowed_files(readiness.inputs, roots)
        except PathNotAllowedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        task.state = "executing"
        db.flush()
        try:
            outcome = execute_and_record(
                db,
                task,
                contract,
                inputs,
                readiness.params,
                settings.data_dir,
                confirmed_by="user_turn",
                trigger_message_id=user_message.id,
            )
        except SkillContractError as exc:
            task.state = "failed"
            _add_message(db, task.id, "agent", "error", f"执行参数校验失败：{exc}")
            db.commit()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ExecutionError as exc:
            task.state = "failed"
            _add_message(db, task.id, "agent", "error", f"执行失败：{exc}")
            db.commit()
            raise HTTPException(status_code=504, detail=str(exc)) from exc

        execution = _exec_response(outcome, task.id)
        if not outcome.result.ok:
            task.state = "failed"
            assistant = _add_message(
                db,
                task.id,
                "agent",
                "error",
                f"执行失败（exit_code={outcome.result.exit_code}）。"
                "请检查输入或参数后重试。",
            )
        else:
            task.state = "completed"
            assistant = _add_message(
                db, task.id, "agent", "result", _result_text(outcome)
            )
        db.commit()
        return ChatResponse(
            task_id=task.id,
            state=task.state,
            action=payload.action,
            assistant=assistant,
            missing_fields=[],
            question=None,
            proposal=None,
            context=list_context(db, task.id),
            execution=execution,
            degraded=False,
            note=None,
        )

    # --- extraction / correction branch -------------------------------------
    unknown = set(payload.attachments) - set(contract.inputs)
    if unknown:
        raise HTTPException(
            status_code=422, detail=f"unknown attachment key(s): {sorted(unknown)}"
        )
    try:
        attachment_paths = ensure_allowed_files(payload.attachments, roots)
    except PathNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    for key, path in attachment_paths.items():
        if not path.is_file():
            raise HTTPException(
                status_code=422, detail=f"attachment {key!r} not found: {path}"
            )

    _add_message(db, task.id, "user", "text", payload.content or "")
    required = set(required_keys(contract))
    for key, path in attachment_paths.items():
        upsert_field(
            db,
            task_id=task.id,
            key=key,
            value=str(path),
            status="file_verified",
            source="attachment",
            evidence=None,
            is_required=key in required,
        )

    ctx_map = get_context_map(db, task.id)
    pre = compute_readiness(contract, ctx_map, roots)
    notes: list[str] = []

    no_llm = llm is None or isinstance(llm, DisabledProvider)
    if (
        is_affirmative(payload.content)
        and not payload.attachments
        and not pre.missing_inputs
        and not pre.missing_params
        and pre.inferred_required
    ):
        key = pre.inferred_required[0]
        row = ctx_map[key]
        value = (row.value_json or {}).get("value")
        upsert_field(
            db,
            task_id=task.id,
            key=key,
            value=value,
            status="user_confirmed",
            source="user_text",
            evidence="user confirmed in interview",
            is_required=key in required,
        )
        result = ExtractionResult(
            skill=None,
            fields=[],
            degraded=no_llm,
            note=f"confirmed inferred field: {key}",
        )
    elif (
        is_negative(payload.content)
        and not payload.attachments
        and not pre.missing_inputs
        and not pre.missing_params
        and pre.inferred_required
    ):
        key = pre.inferred_required[0]
        row = ctx_map[key]
        value = (row.value_json or {}).get("value")
        upsert_field(
            db,
            task_id=task.id,
            key=key,
            value=value,
            status="missing",
            source="user_text",
            evidence="user rejected inferred value",
            is_required=key in required,
        )
        result = ExtractionResult(
            skill=None,
            fields=[],
            degraded=no_llm,
            note=f"rejected inferred field: {key}",
        )
    else:
        result = extract_turn(
            payload.content,
            contract=contract,
            provider=llm,
            allowed_skills=registry.names(),
        )

    notes.append(result.note or "")
    ctx_map = get_context_map(db, task.id)
    for patch in result.fields:
        if patch.key in contract.inputs:
            row = ctx_map.get(patch.key)
            if row is not None and row.status == "file_verified":
                continue  # structured attachments win over free text
            raw = str(patch.value)
            path = Path(raw).resolve()
            if not path.is_file():
                notes.append(f"ignored {patch.key} path (file not found): {raw}")
                continue
            try:
                ensure_allowed_files({patch.key: path}, roots)
            except PathNotAllowedError:
                notes.append(f"ignored {patch.key} path (outside allowed roots): {raw}")
                continue
            ctx_map[patch.key] = upsert_field(
                db,
                task_id=task.id,
                key=patch.key,
                value=str(path),
                status="user_confirmed",
                source=patch.source,
                evidence=patch.evidence,
                is_required=patch.key in required,
            )
        else:
            ctx_map[patch.key] = upsert_field(
                db,
                task_id=task.id,
                key=patch.key,
                value=patch.value,
                status=patch.status,
                source=patch.source,
                evidence=patch.evidence,
                is_required=patch.key in required,
            )

    readiness = compute_readiness(contract, get_context_map(db, task.id), roots)
    note = _join_notes(*notes)

    if readiness.ready:
        proposal = build_proposal(contract, readiness)
        task.state = "awaiting_execution_approval"
        assistant = _add_message(
            db, task.id, "agent", "approval_request", _proposal_text(proposal)
        )
        db.commit()
        return ChatResponse(
            task_id=task.id,
            state=task.state,
            action=payload.action,
            assistant=assistant,
            missing_fields=[],
            question=None,
            proposal=ProposalOut(**proposal),
            context=list_context(db, task.id),
            execution=None,
            degraded=result.degraded,
            note=note,
        )

    task.state = "interview"
    question = next_question(contract, readiness)
    assistant = _add_message(db, task.id, "agent", "question", question)
    db.commit()
    return ChatResponse(
        task_id=task.id,
        state=task.state,
        action=payload.action,
        assistant=assistant,
        missing_fields=readiness.missing,
        question=question,
        proposal=None,
        context=list_context(db, task.id),
        execution=None,
        degraded=result.degraded,
        note=note,
    )
