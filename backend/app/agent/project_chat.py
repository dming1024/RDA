"""Project-level conversational orchestrator: continuous analysis with context.

Flow per user turn:
  load durable memory + pending proposal + discovered files + artifact catalog
  -> interpret intent (LLM with rule fallback)
  -> answer question / cancel / plan analysis
  -> for analysis: create or reuse a Task, populate ScientificContext with
     current + inherited project context, compute readiness and propose
  -> on explicit confirmation: execute predefined skill script via shared
     execution service, persist artifacts/provenance, update project memory,
     interpret results (LLM with template fallback).
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.agent.context import (
    build_proposal,
    compute_readiness,
    get_context_map,
    list_context,
    required_keys,
    upsert_field,
)
from app.agent.extract import FieldPatch
from app.agent.interpret import deterministic_answer, interpret_result
from app.agent.llm import DisabledProvider, LLMProvider
from app.agent.memory import (
    add_project_message,
    artifact_catalog,
    clear_pending_proposal,
    delete_project_field,
    list_project_artifacts,
    list_project_messages,
    list_project_context,
    memory_snapshot,
    pending_proposal,
    record_run_artifacts_in_memory,
    resolve_artifact_reference,
    update_memory_after_run,
    upsert_project_field,
)
from app.agent.planner import plan_with_llm
from app.agent.rules import (
    ProjectExtraction,
    is_affirmative,
    rule_project_extraction,
)
from app.core.config import Settings
from app.db.models import Project, ProjectMessage, Task
from app.execution.discovery import (
    discover_project_files,
    find_mentioned_file,
    match_inputs_from_files,
)
from app.execution.paths import PathNotAllowedError, ensure_allowed_files, path_is_allowed
from app.execution.runner import ExecutionError
from app.execution.service import ExecutionOutcome, execute_and_record
from app.skills.contract import (
    ParamSpec,
    SkillContract,
    SkillContractError,
    check_param_value,
)
from app.skills.registry import SkillRegistry, discover

VALID_ACTIONS = ("message", "confirm", "cancel")
_CANCEL_WORDS = {"取消", "放弃", "算了", "cancel", "abort", "stop"}
_TERMINAL_STATES = {"completed", "failed", "cancelled", "blocked"}


@dataclass
class ProjectChatResult:
    project_id: str
    state: str
    intent: str
    action: str
    skill: str | None
    task_id: str | None
    assistant: ProjectMessage
    missing_fields: list[str] = field(default_factory=list)
    question: str | None = None
    proposal: dict[str, Any] | None = None
    context: list = field(default_factory=list)
    outcome: ExecutionOutcome | None = None
    execution: dict[str, Any] | None = None
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    degraded: bool = False
    note: str | None = None


def _join_notes(*notes: str | None) -> str | None:
    items = [note for note in notes if note]
    return "; ".join(items) if items else None


def _param_ok(spec: ParamSpec, value: Any) -> bool:
    try:
        check_param_value(spec, value)
    except SkillContractError:
        return False
    return True


def _trusted_artifact_map(db: Session, project_id: str) -> tuple[set[str], dict[str, str]]:
    paths: set[str] = set()
    by_path: dict[str, str] = {}
    for artifact in list_project_artifacts(db, project_id):
        if artifact.kind == "log" or not artifact.path:
            continue
        paths.add(artifact.path)
        by_path[artifact.path] = artifact.id
    return paths, by_path


def _proposal_text(proposal: dict[str, Any], description: str | None = None) -> str:
    suffix = f"（{description}）" if description else ""
    lines = [f"准备执行技能 {proposal['skill']}{suffix}。", "输入："]
    if proposal["inputs"]:
        lines += [f"- {key}: {value}" for key, value in proposal["inputs"].items()]
    else:
        lines.append("- （无）")
    lines.append("参数：")
    if proposal["params"]:
        lines += [f"- {key}: {value}" for key, value in proposal["params"].items()]
    else:
        lines.append("- （全部使用默认值）")
    if proposal["defaults_applied"]:
        lines.append("默认项：" + "、".join(proposal["defaults_applied"]))
    lines.append("确认无误请回复“确认/运行”，或点击确认按钮。")
    return "\n".join(lines)


def _proposal_from_context(
    contract: SkillContract,
    ctx_map,
    roots: list[str],
    trusted: set[str],
):
    readiness = compute_readiness(
        contract, ctx_map, roots, trusted_paths=trusted
    )
    proposal = build_proposal(contract, readiness) if readiness.ready else None
    return readiness, proposal


def _run_artifacts_payload(outcome: ExecutionOutcome) -> list[dict[str, Any]]:
    return [
        {
            "artifact": artifact.artifact,
            "kind": artifact.kind,
            "path": str((outcome.workspace / artifact.path).resolve()),
            "size_bytes": artifact.size_bytes,
            "sha256": artifact.sha256,
        }
        for artifact in outcome.result.artifacts
    ]


def _execution_payload(outcome: ExecutionOutcome, task_id: str) -> dict[str, Any]:
    result = outcome.result
    return {
        "task_id": task_id,
        "run_id": outcome.run_id,
        "skill": result.skill,
        "ok": result.ok,
        "exit_code": result.exit_code,
        "params": result.params,
        "inputs": result.inputs,
        "input_hashes": result.input_hashes,
        "summary": outcome.summary,
        "artifacts": _run_artifacts_payload(outcome),
        "workspace": str(outcome.workspace),
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def _preview_table(contract: SkillContract, workspace: Path) -> list[dict[str, Any]]:
    for output in contract.outputs:
        if output.kind != "table":
            continue
        path = Path(workspace) / output.path
        if not path.is_file():
            continue
        try:
            with path.open(newline="", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                rows = []
                for idx, row in enumerate(reader):
                    if idx >= 5:
                        break
                    rows.append({k: v for k, v in row.items() if k is not None})
                return rows
        except OSError:
            continue
    return []


def _resolve_input_patch_value(
    raw: str,
    *,
    project: Project,
    db: Session,
    files: list[dict[str, Any]],
) -> tuple[str | None, str | None]:
    """Return (resolved absolute path or artifact ref, note) without allow-list."""
    value = raw.strip()
    if value.startswith(("artifact:", "latest:")):
        artifact = resolve_artifact_reference(db, project.id, value)
        if artifact is None:
            return None, f"unresolved artifact reference {value!r}"
        path = Path(artifact.path)
        if not path.is_file():
            return None, f"artifact file missing: {value!r}"
        return str(path.resolve()), None
    candidate = Path(value)
    if not candidate.is_absolute():
        found = find_mentioned_file(files, value)
        if found is not None:
            candidate = Path(found["path"])
        elif project.data_root:
            candidate = Path(project.data_root) / value
    if not candidate.is_file():
        return None, f"input path not found: {value!r}"
    return str(candidate.resolve()), None


def _apply_extraction(
    db: Session,
    *,
    project: Project,
    task: Task,
    contract: SkillContract,
    extraction: ProjectExtraction,
    attachment_paths: dict[str, Path],
    roots: list[str],
    files: list[dict[str, Any]],
    notes: list[str],
    trusted: set[str],
) -> None:
    required = set(required_keys(contract))
    ctx_map = get_context_map(db, task.id)

    # 1) structured attachments always win for this turn
    for key, path in attachment_paths.items():
        ctx_map[key] = upsert_field(
            db,
            task_id=task.id,
            key=key,
            value=str(path),
            status="file_verified",
            source="attachment",
            evidence=None,
            is_required=key in required,
        )

    # 2) extracted input patches
    for patch in extraction.inputs:
        if patch.key in attachment_paths:
            continue
        resolved, problem = _resolve_input_patch_value(
            str(patch.value), project=project, db=db, files=files
        )
        if resolved is None:
            notes.append(f"ignored {patch.key}: {problem}")
            continue
        if not path_is_allowed(resolved, roots) and resolved not in trusted:
            notes.append(f"ignored {patch.key} path (outside allowed roots): {patch.value}")
            continue
        existing = ctx_map.get(patch.key)
        if (
            existing is not None
            and existing.status == "user_confirmed"
            and patch.status == "agent_inferred"
        ):
            continue
        ctx_map[patch.key] = upsert_field(
            db,
            task_id=task.id,
            key=patch.key,
            value=resolved,
            status=patch.status,
            source=patch.source,
            evidence=patch.evidence,
            is_required=patch.key in required,
        )

    # 3) extracted param patches
    for patch in extraction.params:
        if patch.key not in contract.params:
            continue
        existing = ctx_map.get(patch.key)
        if (
            existing is not None
            and existing.status == "user_confirmed"
            and patch.status == "agent_inferred"
        ):
            continue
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


def _inherit_project_context(
    db: Session,
    *,
    project: Project,
    task: Task,
    contract: SkillContract,
    roots: list[str],
    files: list[dict[str, Any]],
    artifacts: dict[str, dict[str, Any]],
    memory_ctx: dict[str, Any],
    notes: list[str],
) -> None:
    required = set(required_keys(contract))
    ctx_map = get_context_map(db, task.id)

    # inputs
    for key, spec in contract.inputs.items():
        if key in ctx_map:
            continue
        # a) previously confirmed input for this project
        mem_row = memory_ctx.get(f"input:{key}")
        mem_value = (mem_row.value_json or {}).get("value") if mem_row is not None else None
        inherited = False
        if isinstance(mem_value, str):
            resolved_path: str | None = None
            if mem_value.startswith(("artifact:", "latest:")):
                artifact = resolve_artifact_reference(db, project.id, mem_value)
                if artifact is not None and Path(artifact.path).is_file():
                    resolved_path = str(Path(artifact.path).resolve())
            else:
                candidate = Path(mem_value)
                if candidate.is_file() and path_is_allowed(candidate, roots):
                    resolved_path = str(candidate.resolve())
            if resolved_path is not None:
                upsert_field(
                    db,
                    task_id=task.id,
                    key=key,
                    value=resolved_path,
                    status="user_confirmed",
                    source="project_context",
                    evidence="inherited from project context",
                    is_required=key in required,
                )
                inherited = True
                notes.append(f"inherited input {key} from project context")
        if inherited:
            continue
        # b) latest upstream artifact whose logical name equals the input key
        entry = artifacts.get(key)
        if entry is not None and Path(entry["path"]).is_file():
            upsert_field(
                db,
                task_id=task.id,
                key=key,
                value=str(Path(entry["path"]).resolve()),
                status="file_verified",
                source="artifact",
                evidence=f"latest:{key}",
                is_required=key in required,
            )
            notes.append(f"using latest artifact {key} from previous task")
            continue
        # c) deterministic discovery from the project data directory
        if files:
            candidate_files = files
            if not spec.required and key == "gene_sets":
                candidate_files = [f for f in files if f["suffix"] == ".gmt"]
            matched = match_inputs_from_files(
                contract, candidate_files, key=key
            )
            if key in matched:
                found = find_mentioned_file(files, matched[key])
                upsert_field(
                    db,
                    task_id=task.id,
                    key=key,
                    value=matched[key],
                    status="user_confirmed",
                    source="discovery",
                    evidence=found["rel_path"] if found else matched[key],
                    is_required=key in required,
                )
                notes.append(
                    f"auto-discovered input {key}: "
                    f"{(found['rel_path'] if found else matched[key])}"
                )

    # params from project memory (only valid against this contract)
    ctx_map = get_context_map(db, task.id)
    for key, spec in contract.params.items():
        if key in ctx_map:
            continue
        mem_row = memory_ctx.get(f"param:{key}")
        if mem_row is None:
            continue
        value = (mem_row.value_json or {}).get("value")
        if value is None or not _param_ok(spec, value):
            continue
        upsert_field(
            db,
            task_id=task.id,
            key=key,
            value=value,
            status="user_confirmed",
            source="project_context",
            evidence="inherited from project context",
            is_required=key in required,
        )


def _cancel_pending(db: Session, project_id: str, pending: dict[str, Any] | None) -> None:
    if pending is not None:
        task = db.get(Task, pending["task_id"])
        if task is not None and task.state not in _TERMINAL_STATES:
            task.state = "cancelled"
    clear_pending_proposal(db, project_id)
    db.flush()


def _execute_task(
    db: Session,
    *,
    project: Project,
    task: Task,
    contract: SkillContract,
    settings: Settings,
    llm: LLMProvider | None,
    user_msg: ProjectMessage,
    user_content: str | None,
    intent: str,
    extraction_degraded: bool,
    note: str | None,
) -> ProjectChatResult:
    roots = settings.allowed_root_list()
    trusted, artifact_by_path = _trusted_artifact_map(db, project.id)
    ctx_map = get_context_map(db, task.id)
    readiness = compute_readiness(
        contract, ctx_map, roots, trusted_paths=trusted
    )
    if not readiness.ready:
        task.state = "interview"
        from app.agent.interview import next_question

        question = next_question(contract, readiness)
        assistant = add_project_message(
            db,
            project_id=project.id,
            task_id=task.id,
            role="agent",
            message_type="question",
            content=question,
            payload={"missing_fields": readiness.missing},
        )
        db.commit()
        return ProjectChatResult(
            project_id=project.id,
            state=task.state,
            intent=intent,
            action="confirm",
            skill=contract.name,
            task_id=task.id,
            assistant=assistant,
            missing_fields=readiness.missing,
            question=question,
            proposal=None,
            context=list_project_context(db, project.id),
            degraded=extraction_degraded,
            note=note,
        )

    raw_inputs: dict[str, str] = {}
    allowed_inputs: dict[str, Path] = {}
    artifact_inputs: dict[str, Path] = {}
    for key, raw_path in readiness.inputs.items():
        resolved = Path(raw_path)
        if raw_path in trusted:
            artifact_inputs[key] = resolved
            artifact_id = artifact_by_path.get(raw_path)
            raw_inputs[key] = (
                f"artifact:{artifact_id}" if artifact_id else raw_path
            )
        else:
            allowed_inputs[key] = resolved
            raw_inputs[key] = raw_path
    # Enforce allow-list for non-artifact inputs.
    ensure_allowed_files({k: str(v) for k, v in allowed_inputs.items()}, roots)
    inputs_resolved: dict[str, Path] = {**artifact_inputs, **allowed_inputs}

    task.state = "executing"
    clear_pending_proposal(db, project.id)
    db.flush()
    try:
        outcome = execute_and_record(
            db,
            task,
            contract,
            inputs_resolved,
            readiness.params,
            settings.data_dir,
            confirmed_by="user_turn",
            trigger_message_id=user_msg.id,
        )
    except (SkillContractError, ExecutionError) as exc:
        task.state = "failed"
        assistant = add_project_message(
            db,
            project_id=project.id,
            task_id=task.id,
            role="agent",
            message_type="error",
            content=f"执行失败：{exc}",
            payload={"task_id": task.id, "skill": contract.name},
        )
        db.commit()
        return ProjectChatResult(
            project_id=project.id,
            state=task.state,
            intent=intent,
            action="confirm",
            skill=contract.name,
            task_id=task.id,
            assistant=assistant,
            context=list_project_context(db, project.id),
            degraded=extraction_degraded,
            note=_join_notes(note, str(exc)),
        )

    execution = _execution_payload(outcome, task.id)
    artifacts = _run_artifacts_payload(outcome)
    if not outcome.result.ok:
        task.state = "failed"
        stderr_tail = (outcome.result.stderr or "").strip()[-500:]
        content = (
            f"执行失败（exit_code={outcome.result.exit_code}）。"
            + (f"错误信息：{stderr_tail}" if stderr_tail else "请检查输入或参数后重试。")
        )
        assistant = add_project_message(
            db,
            project_id=project.id,
            task_id=task.id,
            role="agent",
            message_type="error",
            content=content,
            payload={"task_id": task.id, "skill": contract.name},
        )
        db.commit()
        return ProjectChatResult(
            project_id=project.id,
            state=task.state,
            intent=intent,
            action="confirm",
            skill=contract.name,
            task_id=task.id,
            assistant=assistant,
            context=list_project_context(db, project.id),
            outcome=outcome,
            execution=execution,
            artifacts=artifacts,
            degraded=extraction_degraded,
            note=note,
        )

    task.state = "completed"
    recorded = record_run_artifacts_in_memory(
        db,
        project_id=project.id,
        task_id=task.id,
        skill=contract.name,
        artifacts=outcome.result.artifacts,
        workspace=outcome.workspace,
    )
    update_memory_after_run(
        db,
        project_id=project.id,
        task_id=task.id,
        skill=contract.name,
        inputs={k: str(v) for k, v in readiness.inputs.items()},
        raw_inputs=raw_inputs,
        params=outcome.result.params,
        summary=outcome.summary,
        artifacts=recorded,
    )
    preview = _preview_table(contract, outcome.workspace)
    artifact_names = [a.artifact for a in outcome.result.artifacts]
    text, interpret_degraded, interpret_note = interpret_result(
        skill=contract.name,
        summary=outcome.summary,
        artifact_names=artifact_names,
        preview=preview,
        provider=None if isinstance(llm, DisabledProvider) else llm,
        user_message=user_content,
        skill_instructions=contract.instructions or None,
    )
    assistant = add_project_message(
        db,
        project_id=project.id,
        task_id=task.id,
        role="agent",
        message_type="result",
        content=text,
        payload={
            "task_id": task.id,
            "skill": contract.name,
            "summary": outcome.summary,
            "artifacts": artifacts,
            "degraded": interpret_degraded,
        },
    )
    db.commit()
    return ProjectChatResult(
        project_id=project.id,
        state=task.state,
        intent=intent,
        action="confirm",
        skill=contract.name,
        task_id=task.id,
        assistant=assistant,
        context=list_project_context(db, project.id),
        outcome=outcome,
        execution=execution,
        artifacts=artifacts,
        degraded=extraction_degraded or interpret_degraded,
        note=_join_notes(note, interpret_note),
    )


def _handle_question(
    db: Session,
    project: Project,
    *,
    extraction: ProjectExtraction,
    content: str | None,
    memory: dict[str, Any],
    pending: dict[str, Any] | None,
) -> ProjectChatResult:
    answer = extraction.answer
    note = extraction.note
    degraded = extraction.degraded
    if not answer:
        answer = deterministic_answer(content, memory, project_name=project.name)
    assistant = add_project_message(
        db,
        project_id=project.id,
        task_id=pending["task_id"] if pending else None,
        role="agent",
        message_type="text",
        content=answer,
        payload={
            "intent": "question",
            "skill": extraction.skill,
            "llm": not degraded,
        },
    )
    db.commit()
    state = pending["state"] if pending else "idle"
    return ProjectChatResult(
        project_id=project.id,
        state=state,
        intent="question",
        action="message",
        skill=extraction.skill,
        task_id=pending["task_id"] if pending else memory.get("last_task_id"),
        assistant=assistant,
        context=list_project_context(db, project.id),
        degraded=degraded,
        note=note,
    )


def handle_project_chat(
    db: Session,
    project: Project,
    *,
    content: str | None,
    action: str,
    attachments: dict[str, str],
    explicit_skill: str | None,
    settings: Settings,
    llm: LLMProvider | None,
) -> ProjectChatResult:
    if action not in VALID_ACTIONS:
        raise ValueError(f"invalid action {action!r}")

    registry = discover(settings.skills_dir)
    roots = settings.allowed_root_list()
    files = discover_project_files(db, project, roots)
    artifacts = artifact_catalog(db, project.id)
    memory = memory_snapshot(db, project.id)
    pending = pending_proposal(db, project.id)
    memory_ctx = {
        row.field_key: row for row in list_project_context(db, project.id)
    }
    recent = [
        {"role": msg.role, "content": msg.content[:1000]}
        for msg in list_project_messages(db, project.id, limit=12)
    ]

    stripped = (content or "").strip().lower()
    is_cancel = action == "cancel" or (
        action == "message" and not attachments and stripped in _CANCEL_WORDS
    )
    user_content = content if content is not None else (
        "(confirm)" if action == "confirm" else "(cancel)" if action == "cancel" else ""
    )
    user_msg = add_project_message(
        db,
        project_id=project.id,
        task_id=pending["task_id"] if pending else None,
        role="user",
        message_type="text",
        content=user_content,
    )

    if is_cancel:
        _cancel_pending(db, project.id, pending)
        assistant = add_project_message(
            db,
            project_id=project.id,
            role="agent",
            message_type="text",
            content="已取消待确认的分析方案。",
            payload={"intent": "cancel"},
        )
        db.commit()
        return ProjectChatResult(
            project_id=project.id,
            state="cancelled" if pending else "idle",
            intent="cancel",
            action="cancel",
            skill=pending["skill"] if pending else None,
            task_id=pending["task_id"] if pending else None,
            assistant=assistant,
            context=list_project_context(db, project.id),
            degraded=False,
        )

    wants_confirm = action == "confirm" or (
        action == "message"
        and not attachments
        and pending is not None
        and is_affirmative(content)
    )

    if wants_confirm:
        if pending is None:
            assistant = add_project_message(
                db,
                project_id=project.id,
                role="agent",
                message_type="text",
                content="当前没有待确认的分析方案。请先描述你想做的分析。",
                payload={"intent": "confirm"},
            )
            db.commit()
            return ProjectChatResult(
                project_id=project.id,
                state="idle",
                intent="confirm",
                action=action,
                skill=None,
                task_id=None,
                assistant=assistant,
                context=list_project_context(db, project.id),
            )
        task = db.get(Task, pending["task_id"])
        if task is None:
            clear_pending_proposal(db, project.id)
            assistant = add_project_message(
                db,
                project_id=project.id,
                role="agent",
                message_type="error",
                content="待确认的任务不存在，已清除待确认状态。",
            )
            db.commit()
            return ProjectChatResult(
                project_id=project.id,
                state="idle",
                intent="confirm",
                action=action,
                skill=None,
                task_id=None,
                assistant=assistant,
                context=list_project_context(db, project.id),
            )
        contract = registry.get(pending["skill"])
        trusted, _ = _trusted_artifact_map(db, project.id)
        ctx_map = get_context_map(db, task.id)
        readiness = compute_readiness(
            contract, ctx_map, roots, trusted_paths=trusted
        )
        # Allow "yes" to confirm the first inferred required field.
        if (
            not readiness.ready
            and action == "message"
            and not readiness.missing_inputs
            and not readiness.missing_params
            and readiness.inferred_required
        ):
            key = readiness.inferred_required[0]
            row = ctx_map[key]
            value = (row.value_json or {}).get("value")
            required = set(required_keys(contract))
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
            ctx_map = get_context_map(db, task.id)
            readiness = compute_readiness(
                contract, ctx_map, roots, trusted_paths=trusted
            )
        if not readiness.ready:
            task.state = "interview"
            from app.agent.interview import next_question

            question = next_question(contract, readiness)
            assistant = add_project_message(
                db,
                project_id=project.id,
                task_id=task.id,
                role="agent",
                message_type="question",
                content=question,
                payload={"missing_fields": readiness.missing},
            )
            db.commit()
            return ProjectChatResult(
                project_id=project.id,
                state=task.state,
                intent="confirm",
                action=action,
                skill=contract.name,
                task_id=task.id,
                assistant=assistant,
                missing_fields=readiness.missing,
                question=question,
                context=list_project_context(db, project.id),
                degraded=False,
            )
        return _execute_task(
            db,
            project=project,
            task=task,
            contract=contract,
            settings=settings,
            llm=llm,
            user_msg=user_msg,
            user_content=content,
            intent="confirm",
            extraction_degraded=False,
            note=None,
        )

    # --- planning / extraction ------------------------------------------
    provider = None if isinstance(llm, DisabledProvider) else llm
    if provider is None:
        extraction = rule_project_extraction(
            content,
            registry=registry,
            pending=pending,
            last_skill=memory.get("last_skill"),
            files=files,
            explicit_skill=explicit_skill,
        )
        extraction.degraded = True
        extraction.note = _join_notes(
            "LLM disabled; used rule-based planning", extraction.note
        )
    else:
        extraction = plan_with_llm(
            content,
            action=action,
            attachments=attachments,
            pending=pending,
            registry=registry,
            memory=memory,
            files=files,
            artifacts=artifacts,
            recent_messages=recent,
            provider=provider,
            last_skill=memory.get("last_skill"),
            explicit_skill=explicit_skill,
        )

    if extraction.intent == "cancel":
        _cancel_pending(db, project.id, pending)
        assistant = add_project_message(
            db,
            project_id=project.id,
            role="agent",
            message_type="text",
            content="已取消待确认的分析方案。",
            payload={"intent": "cancel"},
        )
        db.commit()
        return ProjectChatResult(
            project_id=project.id,
            state="cancelled" if pending else "idle",
            intent="cancel",
            action=action,
            skill=pending["skill"] if pending else None,
            task_id=pending["task_id"] if pending else None,
            assistant=assistant,
            context=list_project_context(db, project.id),
            degraded=extraction.degraded,
            note=extraction.note,
        )

    if extraction.intent == "question":
        return _handle_question(
            db,
            project,
            extraction=extraction,
            content=content,
            memory=memory,
            pending=pending,
        )

    if extraction.skill is None or extraction.skill not in registry:
        descriptions = "、".join(
            f"{name}: {registry.get(name).description.split('.')[0]}"
            for name in registry.names()
        )
        used_inputs = [
            f"{k.split(':', 1)[1]}={v}"
            for k, v in memory.items()
            if k.startswith("input:") and isinstance(v, str)
        ]
        file_names = [f["name"] for f in files]
        hint = (
            "我还不确定要执行哪个分析技能。"
            + (f"我看到项目中的数据文件：{'、'.join(file_names[:6])}。" if file_names else "")
            + (f"当前已知参数/输入：{'、'.join(used_inputs[:4])}。" if used_inputs else "")
            + f"可用技能：{descriptions}。"
            "请描述你的目标（例如“先做数据质控探索”、“比较 treated 和 control 做差异分析”、"
            "“用 GSEA 做基因集富集分析”或“做样本聚类并画热图”）。"
        )
        assistant = add_project_message(
            db,
            project_id=project.id,
            task_id=pending["task_id"] if pending else None,
            role="agent",
            message_type="question",
            content=hint,
            payload={"intent": extraction.intent},
        )
        db.commit()
        return ProjectChatResult(
            project_id=project.id,
            state=pending["state"] if pending else "idle",
            intent=extraction.intent,
            action=action,
            skill=None,
            task_id=pending["task_id"] if pending else None,
            assistant=assistant,
            question=hint,
            context=list_project_context(db, project.id),
            degraded=extraction.degraded,
            note=extraction.note,
        )

    contract = registry.get(extraction.skill)
    notes: list[str] = [extraction.note or ""]

    # Validate attachments before touching state.
    unknown_att = set(attachments) - set(contract.inputs)
    if unknown_att:
        raise ValueError(f"unknown attachment key(s): {sorted(unknown_att)}")
    try:
        attachment_paths = ensure_allowed_files(attachments, roots)
    except PathNotAllowedError:
        raise
    for key, path in attachment_paths.items():
        if not path.is_file():
            raise ValueError(f"attachment {key!r} not found: {path}")

    # Reuse pending task only when continuing with the same skill.
    reuse = (
        pending is not None
        and pending.get("skill") == contract.name
        and extraction.intent in ("modify_analysis", "run_analysis")
    )
    if reuse:
        task = db.get(Task, pending["task_id"])
        if task is None:
            reuse = False
    if not reuse:
        if pending is not None:
            old_task = db.get(Task, pending["task_id"])
            if old_task is not None and old_task.state not in _TERMINAL_STATES:
                old_task.state = "cancelled"
            clear_pending_proposal(db, project.id)
        title = (content or contract.description or contract.name).strip()[:80]
        task = Task(
            project_id=project.id,
            title=title or contract.name,
            analysis_type=contract.name,
            state="understanding",
        )
        db.add(task)
        db.flush()
        db.refresh(task)
    else:
        task.state = "understanding"
        task.analysis_type = contract.name
        db.flush()

    trusted, _ = _trusted_artifact_map(db, project.id)
    _apply_extraction(
        db,
        project=project,
        task=task,
        contract=contract,
        extraction=extraction,
        attachment_paths=attachment_paths,
        roots=roots,
        files=files,
        notes=notes,
        trusted=trusted,
    )
    if not reuse:
        _inherit_project_context(
            db,
            project=project,
            task=task,
            contract=contract,
            roots=roots,
            files=files,
            artifacts=artifacts,
            memory_ctx=memory_ctx,
            notes=notes,
        )

    trusted, _ = _trusted_artifact_map(db, project.id)
    ctx_map = get_context_map(db, task.id)
    readiness, proposal = _proposal_from_context(contract, ctx_map, roots, trusted)
    note = _join_notes(*notes)

    if readiness.ready and proposal is not None:
        task.state = "awaiting_execution_approval"
        upsert_project_field(
            db,
            project_id=project.id,
            key="pending_task_id",
            value=task.id,
            status="user_confirmed",
            source="agent",
        )
        upsert_project_field(
            db,
            project_id=project.id,
            key="pending_skill",
            value=contract.name,
            status="user_confirmed",
            source="agent",
        )
        assistant = add_project_message(
            db,
            project_id=project.id,
            task_id=task.id,
            role="agent",
            message_type="approval_request",
            content=_proposal_text(proposal, contract.description),
            payload={"proposal": proposal},
        )
        db.commit()
        return ProjectChatResult(
            project_id=project.id,
            state=task.state,
            intent=extraction.intent,
            action=action,
            skill=contract.name,
            task_id=task.id,
            assistant=assistant,
            proposal=proposal,
            context=list_project_context(db, project.id),
            degraded=extraction.degraded,
            note=note,
        )

    task.state = "interview"
    upsert_project_field(
        db,
        project_id=project.id,
        key="pending_task_id",
        value=task.id,
        status="user_confirmed",
        source="agent",
    )
    upsert_project_field(
        db,
        project_id=project.id,
        key="pending_skill",
        value=contract.name,
        status="user_confirmed",
        source="agent",
    )
    from app.agent.interview import next_question

    question = next_question(contract, readiness)
    assistant = add_project_message(
        db,
        project_id=project.id,
        task_id=task.id,
        role="agent",
        message_type="question",
        content=question,
        payload={"missing_fields": readiness.missing},
    )
    db.commit()
    return ProjectChatResult(
        project_id=project.id,
        state=task.state,
        intent=extraction.intent,
        action=action,
        skill=contract.name,
        task_id=task.id,
        assistant=assistant,
        missing_fields=readiness.missing,
        question=question,
        context=list_project_context(db, project.id),
        degraded=extraction.degraded,
        note=note,
    )
