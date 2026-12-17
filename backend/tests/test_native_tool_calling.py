import csv
import json
import re
from pathlib import Path

import pytest

from app.agent.llm import (
    LLMError,
    OpenAICompatProvider,
    ToolCall,
    ToolResponse,
)
from app.agent.planner import plan_with_llm
from app.agent.retrieval import build_retriever, select_skills
from app.agent.tooling import (
    ANSWER_QUESTION_TOOL,
    CANCEL_PENDING_TOOL,
    build_tool_definitions,
)
from app.api.v1.schemas import ChatRequest  # noqa: F401  (keep imports stable)
from app.core.config import Settings
from app.skills.registry import discover

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"


class ScriptedProvider:
    def __init__(self, tool_responses=None, json_responses=None):
        self.tool_responses = list(tool_responses or [])
        self.json_responses = list(json_responses or [])
        self.tool_calls = []
        self.json_calls = []

    def complete_with_tools(self, system, user, tools, tool_choice="auto"):
        self.tool_calls.append(
            {"system": system, "user": user, "tools": tools, "tool_choice": tool_choice}
        )
        if not self.tool_responses:
            raise LLMError("no scripted tool response left")
        item = self.tool_responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def complete_json(self, system, user):
        self.json_calls.append({"system": system, "user": user})
        if not self.json_responses:
            raise LLMError("no scripted json response left")
        item = self.json_responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item)


def _plan(provider, content, *, pending=None, attachments=None, explicit_skill=None):
    reg = discover(SKILLS_DIR)
    return plan_with_llm(
        content,
        action="message",
        attachments=attachments or {},
        pending=pending,
        registry=reg,
        memory={},
        files=[],
        artifacts={},
        recent_messages=[],
        provider=provider,
        last_skill=None,
        explicit_skill=explicit_skill,
    )


def test_tool_definitions_generated_from_skill_md():
    reg = discover(SKILLS_DIR)
    tools = build_tool_definitions(reg)
    names = [t["function"]["name"] for t in tools]
    assert set(reg.names()) <= set(names)
    assert ANSWER_QUESTION_TOOL in names
    assert CANCEL_PENDING_TOOL in names
    for name in names:
        assert re.fullmatch(r"[A-Za-z0-9_-]+", name), name

    de = next(t for t in tools if t["function"]["name"] == "differential_expression")
    fn = de["function"]
    assert fn["parameters"]["type"] == "object"
    props = fn["parameters"]["properties"]
    assert props["contrast"]["type"] == "string"
    assert props["method"]["enum"] == ["auto", "deseq2", "edger", "limma"]
    assert props["counts"]["type"] == "string"
    # Fields must stay optional in schema so the model can omit unknown values.
    assert "required" not in fn["parameters"]
    assert "## Skill instructions" in fn["description"]
    assert "结果解读" in fn["description"]

    explicit = build_tool_definitions(reg, explicit_skill="explore_data")
    explicit_names = [t["function"]["name"] for t in explicit]
    assert "explore_data" in explicit_names
    assert "differential_expression" not in explicit_names
    assert ANSWER_QUESTION_TOOL in explicit_names


def test_openai_compat_complete_with_tools_request_and_parse(monkeypatch):
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "differential_expression",
                                            "arguments": json.dumps(
                                                {"contrast": "treated_vs_control"}
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            ).encode("utf-8")

    def fake_urlopen(req, timeout=None):
        captured["body"] = json.loads(req.data)
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    tools = [{"type": "function", "function": {"name": "differential_expression"}}]
    provider = OpenAICompatProvider(base_url="http://llm.local/v1", model="m", timeout=9)
    resp = provider.complete_with_tools("SYS", "USR", tools)

    assert captured["body"]["model"] == "m"
    assert captured["body"]["temperature"] == 0
    assert captured["body"]["tools"] == tools
    assert captured["body"]["tool_choice"] == "auto"
    assert captured["timeout"] == 9
    assert resp.content is None
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "differential_expression"
    assert resp.tool_calls[0].arguments == {"contrast": "treated_vs_control"}
    assert resp.tool_calls[0].call_id == "call_1"


def test_openai_compat_rejects_malformed_tool_arguments(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "c",
                                        "type": "function",
                                        "function": {
                                            "name": "differential_expression",
                                            "arguments": "{not-json",
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            ).encode("utf-8")

    monkeypatch.setattr(
        "urllib.request.urlopen", lambda req, timeout=None: FakeResponse()
    )
    provider = OpenAICompatProvider(base_url="http://x/v1", model="m")
    with pytest.raises(LLMError, match="arguments"):
        provider.complete_with_tools("s", "u", [])


def test_native_tool_call_plans_skill_and_grounds_status():
    provider = ScriptedProvider(
        tool_responses=[
            ToolResponse(
                content=None,
                tool_calls=[
                    ToolCall(
                        name="differential_expression",
                        arguments={"contrast": "treated_vs_control", "method": "edger"},
                    )
                ],
            )
        ]
    )
    ext = _plan(provider, "比较 treated 和 control 做差异分析，用 edger")

    assert ext.degraded is False
    assert ext.intent == "run_analysis"
    assert ext.skill == "differential_expression"
    params = {p.key: p for p in ext.params}
    assert params["contrast"].value == "treated_vs_control"
    assert params["contrast"].status == "user_confirmed"
    assert params["method"].value == "edger"
    assert params["method"].status == "user_confirmed"

    # Native payload still carries context, but instructions live in tool schemas.
    call = provider.tool_calls[0]
    assert call["tool_choice"] == "auto"
    assert any(
        t["function"]["name"] == "differential_expression" for t in call["tools"]
    )
    payload = json.loads(call["user"])
    assert all("instructions" not in skill for skill in payload["skills"])
    assert provider.json_calls == []


def test_native_tool_call_marks_inferred_values_for_confirmation():
    provider = ScriptedProvider(
        tool_responses=[
            ToolResponse(
                content=None,
                tool_calls=[
                    ToolCall(
                        name="differential_expression",
                        arguments={"contrast": "treated_vs_control", "method": "edger"},
                    )
                ],
            )
        ]
    )
    ext = _plan(provider, "帮我分析一下这批数据")
    params = {p.key: p for p in ext.params}
    assert params["contrast"].status == "agent_inferred"
    assert params["method"].status == "agent_inferred"


def test_native_tool_answer_and_cancel():
    provider = ScriptedProvider(
        tool_responses=[
            ToolResponse(
                content=None,
                tool_calls=[
                    ToolCall(
                        name=ANSWER_QUESTION_TOOL,
                        arguments={"answer": "共有 2 个显著基因。"},
                    )
                ],
            )
        ]
    )
    ext = _plan(provider, "结果里有几个显著基因？")
    assert ext.intent == "question"
    assert ext.answer == "共有 2 个显著基因。"
    assert ext.degraded is False

    pending = {
        "skill": "differential_expression",
        "task_id": "t1",
        "state": "awaiting_execution_approval",
    }
    provider2 = ScriptedProvider(
        tool_responses=[
            ToolResponse(
                content=None,
                tool_calls=[ToolCall(name=CANCEL_PENDING_TOOL, arguments={})],
            )
        ]
    )
    ext = _plan(provider2, "算了先不做了", pending=pending)
    assert ext.intent == "cancel"
    assert ext.skill == "differential_expression"

    provider3 = ScriptedProvider(tool_responses=[ToolResponse(content="直接回答内容")])
    ext = _plan(provider3, "解释一下")
    assert ext.intent == "question"
    assert ext.answer == "直接回答内容"
    assert "without a tool call" in (ext.note or "")


def test_native_tool_failure_falls_back_to_json_then_rules():
    legacy_plan = {
        "intent": "run_analysis",
        "skill": "explore_data",
        "inputs": [],
        "params": [],
        "answer": None,
    }
    provider = ScriptedProvider(
        tool_responses=[LLMError("tools unsupported")],
        json_responses=[legacy_plan],
    )
    ext = _plan(provider, "先做数据质控探索")
    assert ext.degraded is False
    assert ext.skill == "explore_data"
    assert "native tool calling failed" in (ext.note or "")

    provider2 = ScriptedProvider(
        tool_responses=[LLMError("tools unsupported")],
        json_responses=[LLMError("json also failed")],
    )
    ext2 = _plan(provider2, "先做数据质控探索")
    assert ext2.degraded is True
    assert ext2.skill == "explore_data"
    assert "rule-based planning" in (ext2.note or "")


def test_retrieval_shortlists_relevant_skill_from_descriptions():
    reg = discover(SKILLS_DIR)
    retriever = build_retriever(reg)
    assert retriever.search("比较 treated 和 control 的表达差异", top_k=1)[0].name == (
        "differential_expression"
    )
    assert retriever.search("用 GSEA 做基因集富集分析", top_k=1)[0].name == "gsea_prerank"
    assert retriever.search("做样本聚类并画热图", top_k=1)[0].name == "sample_clustering"
    assert retriever.search("先做数据质控探索 PCA", top_k=1)[0].name == "explore_data"

    shortlist = select_skills("用 GSEA 做基因集富集分析", reg, top_k=2)
    assert len(shortlist) == 2
    assert shortlist[0] == "gsea_prerank"

    tools = build_tool_definitions(
        reg, query="用 GSEA 做基因集富集分析", top_k=1
    )
    names = [t["function"]["name"] for t in tools]
    assert names[0] == "gsea_prerank"
    assert "differential_expression" not in names
    assert ANSWER_QUESTION_TOOL in names


def _write_fixtures(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    samples = ["S1", "S2", "S3", "S4", "S5", "S6"]
    with (root / "counts.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["gene", *samples])
        for i in range(1, 31):
            base = 40 + i
            row = [base * (6 if (s in {"S4", "S5", "S6"} and i == 1) else 1)
                   for s in samples]
            w.writerow([f"g{i:02d}", *row])
    with (root / "group.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group"])
        for s in samples:
            w.writerow([s, "treated" if s in {"S4", "S5", "S6"} else "control"])


def test_http_project_chat_native_tool_calling_e2e(client, tmp_path):
    from app.agent.llm import get_llm_provider
    from app.core.config import get_settings
    from app.main import app

    _write_fixtures(tmp_path / "data_in")
    settings = Settings(
        env="test",
        allowed_data_roots=str(tmp_path),
        data_dir=str(tmp_path / "rda_data"),
        skills_dir=str(SKILLS_DIR),
        llm_provider="disabled",
    )
    provider = ScriptedProvider(
        tool_responses=[
            ToolResponse(
                content=None,
                tool_calls=[
                    ToolCall(
                        name="differential_expression",
                        arguments={"contrast": "treated_vs_control", "method": "edger"},
                    )
                ],
            ),
            ToolResponse(
                content=None,
                tool_calls=[
                    ToolCall(
                        name=ANSWER_QUESTION_TOOL,
                        arguments={"answer": "共有 1 个显著基因。"},
                    )
                ],
            ),
        ],
        json_responses=[{"summary": "原生工具调用解读完成。"}],
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_llm_provider] = lambda: provider
    try:
        project = client.post(
            "/api/v1/projects",
            json={"name": "tool_demo", "data_root": str(tmp_path / "data_in")},
        ).json()
        pid = project["id"]

        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "比较 treated 和 control 用 edger 做差异分析", "action": "message"},
        )
        body = r.json()
        assert r.status_code == 200, r.text
        assert body["state"] == "awaiting_execution_approval", body
        assert body["skill"] == "differential_expression"
        assert body["degraded"] is False
        assert body["proposal"]["params"] == {
            "contrast": "treated_vs_control", "method": "edger"
        }
        assert provider.tool_calls, "native tool API was not used"
        assert provider.json_calls == []  # planning did not use legacy JSON

        done = client.post(f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}).json()
        assert done["state"] == "completed", done
        assert done["assistant"]["content"] == "原生工具调用解读完成。"
        assert len(provider.json_calls) == 1  # only interpretation used complete_json

        q = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "结果里有多少显著基因？", "action": "message"},
        ).json()
        assert q["intent"] == "question", q
        assert q["assistant"]["content"] == "共有 1 个显著基因。"
        assert len(provider.tool_calls) == 2
    finally:
        app.dependency_overrides.pop(get_settings, None)
        app.dependency_overrides.pop(get_llm_provider, None)


def test_planner_value_grounding_uses_token_boundaries():
    from app.agent.planner import _value_in_text

    assert _value_in_text("up", "用 group 表做富集") is False
    assert _value_in_text("up", "只取 up 基因") is True
    assert _value_in_text(10, "min_count=100") is False
    assert _value_in_text(10, "min_count=10") is True
    assert _value_in_text("treated_vs_control", "比较 treated 和 control") is True
    assert _value_in_text("treated_vs_control", "比较 untreated 和 control") is False
