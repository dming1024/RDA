from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent.context import Readiness
from app.agent.interview import (
    InvalidStateError,
    guard_active,
    guard_confirm,
    is_affirmative,
    next_question,
)
from app.skills.registry import discover

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"


@pytest.fixture(scope="module")
def contract():
    return discover(SKILLS_DIR).get("differential_expression")


@pytest.mark.parametrize(
    "text",
    [
        "yes", "YES", " Ok! ", "run", "confirm", "go", "好", "确认。", "运行",
        "可以", " 是！ ", "正确", " 正确！", "对", "对的", "没错", "没问题", "是的",
    ],
)
def test_affirmative_words(text):
    assert is_affirmative(text) is True


@pytest.mark.parametrize("text", [None, "", "no", "not yet", "yes please wait", "改用 limma"])
def test_non_affirmative(text):
    assert is_affirmative(text) is False


def test_question_priority_missing_inputs(contract):
    readiness = Readiness(missing_inputs=["counts"], missing_params=["contrast"])
    question = next_question(contract, readiness)
    assert "counts" in question
    assert "路径" in question


def test_question_missing_param(contract):
    readiness = Readiness(missing_params=["contrast"])
    question = next_question(contract, readiness)
    assert "contrast" in question
    assert "可选值" not in question  # pattern, not enum


def test_question_inferred_confirmation(contract):
    readiness = Readiness(
        inferred_required=["contrast"],
        inferred_values={"contrast": "a_vs_b"},
    )
    question = next_question(contract, readiness)
    assert "contrast" in question and "a_vs_b" in question
    assert "确认" in question


def test_guard_confirm_rejects_wrong_state():
    with pytest.raises(InvalidStateError):
        guard_confirm(SimpleNamespace(state="interview"))


def test_guard_active_rejects_terminal():
    with pytest.raises(InvalidStateError):
        guard_active(SimpleNamespace(state="completed"))


def test_guard_confirm_allows_awaiting():
    guard_confirm(SimpleNamespace(state="awaiting_execution_approval"))
