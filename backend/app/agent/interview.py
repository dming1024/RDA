"""Interview questions, affirmative detection and state-transition guards."""

from __future__ import annotations

from typing import Any

from app.agent.context import Readiness
from app.skills.contract import ParamSpec, SkillContract

AFFIRMATIVE_WORDS = frozenset(
    {
        "yes", "y", "ok", "okay", "run", "confirm", "go",
        "好", "好的", "确认", "确认正确", "运行", "可以", "行", "是", "是的",
        "对", "对的", "正确", "没错", "没问题", "嗯", "执行", "开始", "确认运行",
    }
)
_PUNCT = " \t\r\n.!?。！？、，,;；:：\"'“”‘’"

TERMINAL_STATES = frozenset({"completed", "failed", "cancelled", "blocked"})


class InvalidStateError(RuntimeError):
    """Raised when a chat action is not legal in the task's current state."""


def is_affirmative(text: str | None) -> bool:
    """True only for a short, standalone affirmative token (punctuation-safe)."""
    if not text:
        return False
    return text.strip().lower().strip(_PUNCT) in AFFIRMATIVE_WORDS


def guard_active(task: Any) -> None:
    if task.state in TERMINAL_STATES:
        raise InvalidStateError(f"task is in terminal state {task.state!r}")


def guard_confirm(task: Any) -> None:
    guard_active(task)
    if task.state != "awaiting_execution_approval":
        raise InvalidStateError(
            "task is not awaiting execution approval "
            f"(state={task.state!r})"
        )


def _param_hint(spec: ParamSpec) -> str:
    parts: list[str] = []
    if spec.description:
        parts.append(spec.description)
    if spec.enum is not None:
        parts.append("可选值: " + "/".join(str(v) for v in spec.enum))
    elif spec.pattern is not None:
        parts.append(f"格式: {spec.pattern}")
    if spec.default is not None:
        parts.append(f"默认: {spec.default}")
    return "，".join(parts) if parts else spec.type


def next_question(contract: SkillContract, readiness: Readiness) -> str:
    """Ask one thing at a time, in the spec's priority order."""
    if readiness.missing_inputs:
        key = readiness.missing_inputs[0]
        description = contract.inputs[key].description
        suffix = f"（{description}）" if description else ""
        return f"请提供输入文件 {key}{suffix} 的绝对路径。"
    if readiness.missing_params:
        key = readiness.missing_params[0]
        return f"请确认参数 {key}（{_param_hint(contract.params[key])}）。"
    if readiness.inferred_required:
        key = readiness.inferred_required[0]
        value = readiness.inferred_values.get(key)
        return f"请确认 {key} = {value!r} 是否正确？"
    if readiness.error:
        return f"参数复核未通过，请重新描述分析参数（{readiness.error}）。"
    return "请补充分析需求。"
