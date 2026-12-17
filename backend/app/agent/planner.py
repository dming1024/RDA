"""LLM-backed intent understanding and parameter extraction for project chat.

Primary path: native OpenAI-compatible tool/function calling. Each skill's
``skill.md`` frontmatter is converted into a function schema automatically
(``app.agent.tooling``), plus built-in ``answer_question`` and
``cancel_pending_analysis`` tools. Arguments returned by the model are validated
against the deterministic skill contract and grounded (explicit vs inferred).

Fallbacks (each explicitly noted, never silent):
1. legacy strict-JSON planning via ``complete_json`` for providers/models that
   do not support tool calling;
2. deterministic rule planning via ``app.agent.rules`` when the LLM is disabled
   or both LLM paths fail.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.agent.extract import FieldPatch
from app.agent.llm import LLMError, LLMProvider
from app.agent.rules import ProjectExtraction, rule_project_extraction, strip_fence
from app.agent.tooling import (
    ANSWER_QUESTION_TOOL,
    CANCEL_PENDING_TOOL,
    DEFAULT_TOOL_TOP_K,
    TOOL_SYSTEM_PROMPT,
    build_tool_definitions,
)
from app.execution.discovery import find_mentioned_file
from app.execution.file_preview import preview_file
from app.skills.contract import SkillContract, SkillContractError, check_param_value
from app.skills.registry import SkillRegistry

_ALLOWED_INTENTS = {
    "run_analysis", "next_step", "modify_analysis", "question", "cancel", "unclear",
}
_ALLOWED_STATUSES = ("user_confirmed", "agent_inferred")
_PLAN_ERRORS = (
    LLMError,
    ValueError,
    TypeError,
    AttributeError,
    json.JSONDecodeError,
    NotImplementedError,
)

SYSTEM_PROMPT = (
    "You are the planning component of a conversational scientific data-analysis "
    "agent. Interpret the user's request using the project memory, recent "
    "conversation, discovered local files, upstream artifacts and available "
    "skills. Reply with STRICT JSON only (no prose, no fences) matching:\n"
    '{"intent": "run_analysis"|"next_step"|"modify_analysis"|"question"|"cancel"|"unclear", '
    '"skill": <string|null>, '
    '"inputs": [{"key": <string>, "value": <string>, "status": "user_confirmed"|"agent_inferred", "evidence": <string>}], '
    '"params": [{"key": <string>, "value": <any>, "status": "user_confirmed"|"agent_inferred", "evidence": <string>}], '
    '"answer": <string|null>}\n'
    "Rules:\n"
    "- Use only skill names and input/param keys present in the skills catalog.\n"
    "- Each skill includes an 'instructions' field from its skill.md; follow its "
    "trigger, clarification and parameter guidance when planning.\n"
    "- For inputs, value must be an absolute path, a filename/relative path from the "
    "discovered files, or an artifact reference 'latest:<artifact_name>' when an "
    "upstream artifact satisfies that input (e.g. de_result from a previous step). "
    "Discovered files can have arbitrary names: use each file's name and column "
    "headers to map it to the right input semantically rather than relying only on "
    "filename keywords.\n"
    "- Mark status 'user_confirmed' only for values the user explicitly stated in "
    "this or earlier turns; use 'agent_inferred' for inferred values.\n"
    "- For questions, put the answer in 'answer' based only on memory/results/file "
    "previews; never invent numbers or results that are not present in the provided "
    "context.\n"
    "- If the user asks to view/inspect/show a file (its columns, rows, sample groups, "
    "contents), use intent 'question' and answer from the file preview in "
    "discovered_files; do NOT propose an analysis skill unless the user also asks to "
    "run an analysis.\n"
    "- If the user is continuing a previous analysis (e.g. enrichment of the previous "
    "DE result, rerun with another method/threshold), prefer next_step/modify_analysis "
    "and reuse memory/artifacts.\n"
    "- Answer in the same language as the user's message."
)


def skill_catalog(
    registry: SkillRegistry, *, include_instructions: bool = True
) -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    for name in registry.names():
        contract = registry.get(name)
        item: dict[str, Any] = {
            "name": contract.name,
            "version": contract.version,
            "description": contract.description,
            "inputs": [
                {
                    "key": key,
                    "required": spec.required,
                    "description": spec.description,
                }
                for key, spec in contract.inputs.items()
            ],
            "params": [
                {
                    "key": key,
                    "type": spec.type,
                    "required": spec.required,
                    "default": spec.default,
                    "enum": list(spec.enum) if spec.enum else None,
                    "description": spec.description,
                }
                for key, spec in contract.params.items()
            ],
            "outputs": [
                {"artifact": out.artifact, "kind": out.kind}
                for out in contract.outputs
            ],
        }
        if include_instructions:
            item["instructions"] = contract.instructions[:6000]
        catalog.append(item)
    return catalog


def _discovered_file_entries(
    files: list[dict[str, Any]],
    content: str | None,
    *,
    max_previews: int = 6,
) -> list[dict[str, Any]]:
    """Build discovered-file entries; attach bounded previews to key files."""
    text = (content or "").lower()
    referenced = [f for f in files if f.get("name", "").lower() in text]
    chosen: list[dict[str, Any]] = list(referenced[:max_previews])
    for f in files:
        if len(chosen) >= max_previews:
            break
        if f not in chosen:
            chosen.append(f)
    chosen_paths = {f.get("path") for f in chosen}
    entries: list[dict[str, Any]] = []
    for f in files:
        entry: dict[str, Any] = {
            "rel_path": f["rel_path"],
            "name": f["name"],
            "role": f["role"],
            "suffix": f["suffix"],
            "columns": f.get("columns", []),
        }
        if f.get("path") in chosen_paths:
            try:
                pv = preview_file(f["path"], max_rows=3, max_cols=8)
                entry["preview"] = {
                    key: pv.get(key)
                    for key in (
                        "kind", "columns", "n_columns", "n_rows",
                        "preview_rows", "column_stats", "note",
                    )
                    if key in pv and pv.get(key) not in (None, [])
                }
            except Exception:
                pass
        entries.append(entry)
    return entries


def build_llm_payload(
    *,
    content: str | None,
    action: str,
    attachments: dict[str, str],
    pending: dict[str, Any] | None,
    registry: SkillRegistry,
    memory: dict[str, Any],
    files: list[dict[str, Any]],
    recent_messages: list[dict[str, str]],
    include_instructions: bool = True,
) -> str:
    return json.dumps(
        {
            "user_message": content or "",
            "action": action,
            "attachments": attachments,
            "pending_proposal": pending,
            "skills": skill_catalog(registry, include_instructions=include_instructions),
            "project_memory": memory,
            "discovered_files": _discovered_file_entries(files, content),
            "recent_messages": recent_messages[-12:],
        },
        ensure_ascii=False,
        default=str,
    )


def _normalise_items(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, dict):
        return [
            {"key": k, "value": v, "status": "user_confirmed"}
            for k, v in raw.items()
        ]
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    return []


def _normalise_input_value(
    value: str, key: str, artifacts: dict[str, dict[str, Any]]
) -> str:
    stripped = value.strip()
    if stripped.startswith(("artifact:", "latest:")):
        return stripped
    if stripped in artifacts and (stripped == key or key == "de_result"):
        return f"latest:{stripped}"
    return stripped


def _token_in_text(token: str, text: str) -> bool:
    token = token.strip().lower()
    if not token:
        return False
    if re.fullmatch(r"[a-z0-9_.+/-]+", token):
        pattern = rf"(?<![a-z0-9_]){re.escape(token)}(?![a-z0-9_])"
        return re.search(pattern, text) is not None
    return token in text


def _value_in_text(value: Any, content: str | None) -> bool:
    text = (content or "").lower()
    if not text:
        return False
    if isinstance(value, bool):
        token = "true" if value else "false"
        return _token_in_text(token, text) or _token_in_text(str(value), text)
    if isinstance(value, (int, float)):
        shown = str(value)
        compact = shown.rstrip("0").rstrip(".") if "." in shown else shown
        return _token_in_text(shown, text) or (
            bool(compact) and _token_in_text(compact, text)
        )
    shown = str(value).strip().lower()
    if not shown:
        return False
    if _token_in_text(shown, text):
        return True
    if "_vs_" in shown:
        parts = [p for p in shown.split("_vs_") if p]
        return bool(parts) and all(_token_in_text(part, text) for part in parts)
    return False


def _ground_param_status(value: Any, content: str | None) -> str:
    return "user_confirmed" if _value_in_text(value, content) else "agent_inferred"


def _ground_input_status(
    key: str,
    raw_value: str,
    content: str | None,
    attachments: dict[str, str],
) -> str:
    if key in attachments:
        return "user_confirmed"
    text = (content or "")
    lowered = text.lower()
    if raw_value in text or Path(raw_value).name in text:
        return "user_confirmed"
    if raw_value.startswith(("latest:", "artifact:")):
        ref = raw_value.split(":", 1)[1].strip().lower()
        if ref and ref in lowered:
            return "user_confirmed"
        if any(
            token in lowered
            for token in (
                "结果", "result", "上一步", "上一个", "上次", "上面",
                "刚才", "之前", "继续", "previous", "last", "latest",
            )
        ):
            return "user_confirmed"
    return "agent_inferred"


def _plan_with_tools(
    content: str | None,
    *,
    action: str,
    attachments: dict[str, str],
    pending: dict[str, Any] | None,
    registry: SkillRegistry,
    memory: dict[str, Any],
    files: list[dict[str, Any]],
    artifacts: dict[str, dict[str, Any]],
    recent_messages: list[dict[str, str]],
    provider: LLMProvider,
    explicit_skill: str | None,
) -> ProjectExtraction:
    explicit = explicit_skill if explicit_skill in registry else None
    tools = build_tool_definitions(
        registry,
        explicit_skill=explicit,
        query=content,
        top_k=DEFAULT_TOOL_TOP_K,
    )
    payload = build_llm_payload(
        content=content,
        action=action,
        attachments=attachments,
        pending=pending,
        registry=registry,
        memory=memory,
        files=files,
        recent_messages=recent_messages,
        include_instructions=False,
    )
    response = provider.complete_with_tools(
        TOOL_SYSTEM_PROMPT, payload, tools, tool_choice="auto"
    )
    calls = list(response.tool_calls or [])
    if not calls:
        text = (response.content or "").strip()
        if text:
            return ProjectExtraction(
                intent="question",
                skill=pending["skill"] if pending else None,
                answer=text,
                degraded=False,
                note="LLM answered without a tool call",
                llm_intent=True,
            )
        raise LLMError("LLM returned no tool call and no content")

    notes: list[str] = []
    if len(calls) > 1:
        notes.append(f"ignored {len(calls) - 1} extra tool call(s)")
    call = calls[0]

    if call.name == ANSWER_QUESTION_TOOL:
        answer = call.arguments.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            answer = (response.content or "").strip() or None
        if not answer:
            raise ValueError("answer_question tool call missing 'answer'")
        return ProjectExtraction(
            intent="question",
            skill=pending["skill"] if pending else None,
            answer=answer.strip(),
            degraded=False,
            note="; ".join(notes) if notes else None,
            llm_intent=True,
        )

    if call.name == CANCEL_PENDING_TOOL:
        return ProjectExtraction(
            intent="cancel",
            skill=pending["skill"] if pending else None,
            degraded=False,
            note="; ".join(notes) if notes else None,
            llm_intent=True,
        )

    if explicit is not None and call.name != explicit:
        notes.append(f"used explicit skill {explicit!r} instead of {call.name!r}")
        skill_name = explicit
    elif call.name in registry:
        skill_name = call.name
    else:
        raise ValueError(f"unknown tool call {call.name!r}")

    contract = registry.get(skill_name)
    args = call.arguments if isinstance(call.arguments, dict) else {}
    known = set(contract.inputs) | set(contract.params)
    for extra in sorted(set(args) - known):
        notes.append(f"dropped unknown argument {extra!r}")

    inputs: list[FieldPatch] = []
    for key in contract.inputs:
        if key not in args:
            continue
        raw = args[key]
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        if not isinstance(raw, str):
            notes.append(f"dropped input {key!r}: value must be a string path")
            continue
        value = _normalise_input_value(raw.strip(), key, artifacts)
        status = _ground_input_status(key, raw.strip(), content, attachments)
        evidence = (
            "explicit in user message"
            if status == "user_confirmed"
            else "inferred from LLM tool call"
        )
        if status == "agent_inferred" and files:
            token = raw.strip()
            found = next(
                (
                    item
                    for item in files
                    if token in (item["path"], item["rel_path"], item["name"])
                ),
                None,
            )
            if found is None:
                found = find_mentioned_file(files, token)
            if found is not None:
                # The user already confirmed the project data directory; an
                # LLM mapping to one of its discovered files is grounded.
                status = "user_confirmed"
                evidence = f"matched discovered project file: {found['rel_path']}"
        inputs.append(FieldPatch(key, value, status, "llm_tool", evidence))

    params: list[FieldPatch] = []
    for key, spec in contract.params.items():
        if key not in args or args[key] is None:
            continue
        value = args[key]
        try:
            check_param_value(spec, value)
        except SkillContractError:
            notes.append(f"dropped param {key!r}: invalid value {value!r}")
            continue
        status = _ground_param_status(value, content)
        evidence = (
            "explicit in user message"
            if status == "user_confirmed"
            else "inferred from LLM tool call"
        )
        params.append(FieldPatch(key, value, status, "llm_tool", evidence))

    intent = (
        "modify_analysis"
        if pending and pending.get("skill") == skill_name
        else "run_analysis"
    )
    return ProjectExtraction(
        intent=intent,
        skill=skill_name,
        inputs=inputs,
        params=params,
        answer=None,
        degraded=False,
        note="; ".join(notes) if notes else None,
        llm_intent=True,
    )


def _plan_with_json(
    content: str | None,
    *,
    action: str,
    attachments: dict[str, str],
    pending: dict[str, Any] | None,
    registry: SkillRegistry,
    memory: dict[str, Any],
    files: list[dict[str, Any]],
    artifacts: dict[str, dict[str, Any]],
    recent_messages: list[dict[str, str]],
    provider: LLMProvider,
    explicit_skill: str | None,
) -> ProjectExtraction:
    payload = build_llm_payload(
        content=content,
        action=action,
        attachments=attachments,
        pending=pending,
        registry=registry,
        memory=memory,
        files=files,
        recent_messages=recent_messages,
    )
    raw = provider.complete_json(SYSTEM_PROMPT, payload)
    data = json.loads(strip_fence(raw))
    if not isinstance(data, dict):
        raise ValueError("planning JSON must be an object")

    notes: list[str] = []
    intent = data.get("intent")
    if intent not in _ALLOWED_INTENTS:
        if intent is not None:
            notes.append(f"dropped unknown intent {intent!r}")
        intent = "unclear"

    skill = data.get("skill")
    if skill is not None and skill not in registry:
        notes.append(f"dropped unknown skill {skill!r}")
        skill = None
    if explicit_skill and explicit_skill in registry:
        skill = explicit_skill

    contract: SkillContract | None = registry.get(skill) if skill is not None else None
    inputs: list[FieldPatch] = []
    params: list[FieldPatch] = []

    if contract is not None:
        for item in _normalise_items(data.get("inputs")):
            key = item.get("key")
            if not isinstance(key, str) or key not in contract.inputs:
                notes.append(f"dropped input {key!r}")
                continue
            value = item.get("value")
            if not isinstance(value, str) or not value.strip():
                notes.append(f"dropped input {key!r}: value must be a non-empty string")
                continue
            value = _normalise_input_value(value, key, artifacts)
            status = item.get("status")
            if status not in _ALLOWED_STATUSES:
                status = "agent_inferred"
            evidence = item.get("evidence")
            inputs.append(
                FieldPatch(
                    key,
                    value,
                    status,
                    "llm",
                    evidence if isinstance(evidence, str) else None,
                )
            )
        for item in _normalise_items(data.get("params")):
            key = item.get("key")
            if not isinstance(key, str) or key not in contract.params:
                notes.append(f"dropped param {key!r}")
                continue
            value = item.get("value")
            try:
                check_param_value(contract.params[key], value)
            except SkillContractError:
                notes.append(f"dropped param {key!r}: invalid value {value!r}")
                continue
            status = item.get("status")
            if status not in _ALLOWED_STATUSES:
                status = "agent_inferred"
            evidence = item.get("evidence")
            params.append(
                FieldPatch(
                    key,
                    value,
                    status,
                    "llm",
                    evidence if isinstance(evidence, str) else None,
                )
            )
    elif data.get("inputs") or data.get("params"):
        notes.append("dropped inputs/params because no valid skill was selected")

    answer = data.get("answer")
    answer = answer if isinstance(answer, str) and answer.strip() else None

    return ProjectExtraction(
        intent=intent,
        skill=skill,
        inputs=inputs,
        params=params,
        answer=answer,
        degraded=False,
        note="; ".join(notes) if notes else None,
        llm_intent=True,
    )


INPUT_MATCH_SYSTEM_PROMPT = (
    "You map discovered local data files to a scientific analysis skill's input slots. "
    "File names may be arbitrary; infer each file's role from its file name, column "
    "headers (e.g. gene-id column plus sample columns for an expression matrix; "
    "sample/group-like columns for a sample metadata table) and the user's message. "
    "Do not rely on a fixed filename vocabulary. "
    'Reply with STRICT JSON only: {"mapping": {<input_key>: <file name or relative path>}}. '
    "Only include inputs confidently mapped to an existing discovered file; omit uncertain ones."
)


def match_inputs_with_llm(
    contract: SkillContract,
    files: list[dict[str, Any]],
    provider: LLMProvider,
    *,
    user_message: str | None = None,
    only_keys: list[str] | None = None,
) -> tuple[dict[str, str], str | None]:
    """Let the LLM map discovered files to skill inputs by meaning, not filename rules."""
    if not files:
        return {}, None
    wanted = set(only_keys) if only_keys is not None else set(contract.inputs)
    payload = json.dumps(
        {
            "skill": contract.name,
            "inputs": [
                {
                    "key": key,
                    "required": spec.required,
                    "description": spec.description,
                }
                for key, spec in contract.inputs.items()
                if key in wanted
            ],
            "discovered_files": [
                {
                    **entry,
                    "path": f["path"],
                }
                for entry, f in zip(
                    _discovered_file_entries(files, user_message),
                    files,
                )
            ],
            "user_message": user_message or "",
        },
        ensure_ascii=False,
        default=str,
    )
    try:
        raw = provider.complete_json(INPUT_MATCH_SYSTEM_PROMPT, payload)
        data = json.loads(strip_fence(raw))
    except (LLMError, ValueError, TypeError, AttributeError, NotImplementedError) as exc:
        return {}, f"LLM input matching failed ({exc})"
    if not isinstance(data, dict):
        return {}, "LLM input matching returned a non-object"
    raw_mapping = data.get("mapping", data)
    if not isinstance(raw_mapping, dict):
        return {}, "LLM input matching returned a non-object mapping"
    matched: dict[str, str] = {}
    notes: list[str] = []
    for key, value in raw_mapping.items():
        if key not in contract.inputs or key not in wanted:
            continue
        if not isinstance(value, str) or not value.strip():
            continue
        token = value.strip()
        found = None
        for item in files:
            if token in (item["path"], item["rel_path"], item["name"]):
                found = item
                break
        if found is None:
            found = find_mentioned_file(files, token)
        if found is None:
            notes.append(f"LLM mapped {key} to unknown file {token!r}")
            continue
        matched[key] = found["path"]
    note = "; ".join(notes) if notes else None
    return matched, note


def plan_with_llm(
    content: str | None,
    *,
    action: str,
    attachments: dict[str, str],
    pending: dict[str, Any] | None,
    registry: SkillRegistry,
    memory: dict[str, Any],
    files: list[dict[str, Any]],
    artifacts: dict[str, dict[str, Any]],
    recent_messages: list[dict[str, str]],
    provider: LLMProvider,
    last_skill: str | None,
    explicit_skill: str | None = None,
) -> ProjectExtraction:
    kwargs = dict(
        action=action,
        attachments=attachments,
        pending=pending,
        registry=registry,
        memory=memory,
        files=files,
        artifacts=artifacts,
        recent_messages=recent_messages,
        provider=provider,
        explicit_skill=explicit_skill,
    )
    tool_exc: Exception | None = None
    supports_tools = callable(getattr(provider, "complete_with_tools", None))
    if supports_tools:
        try:
            return _plan_with_tools(content, **kwargs)
        except _PLAN_ERRORS as exc:
            tool_exc = exc

    try:
        result = _plan_with_json(content, **kwargs)
        if tool_exc is not None:
            prefix = f"native tool calling failed ({tool_exc}); used JSON planning"
            result.note = f"{prefix}; {result.note}" if result.note else prefix
        return result
    except _PLAN_ERRORS as exc:
        fallback = rule_project_extraction(
            content,
            registry=registry,
            pending=pending,
            last_skill=last_skill,
            files=files,
            explicit_skill=explicit_skill,
        )
        fallback.degraded = True
        if tool_exc is not None:
            prefix = (
                f"LLM planning failed (native tools: {tool_exc}; json: {exc}); "
                "used rule-based planning"
            )
        else:
            prefix = f"LLM planning failed ({exc}); used rule-based planning"
        fallback.note = f"{prefix}; {fallback.note}" if fallback.note else prefix
        return fallback
