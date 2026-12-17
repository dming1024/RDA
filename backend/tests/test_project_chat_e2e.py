import csv
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.models  # noqa: F401
from app.agent.llm import LLMError, get_llm_provider
from app.agent.memory import (
    get_project_value,
    list_project_context,
    upsert_project_field,
)
from app.core.config import Settings, get_settings
from app.db.base import Base, get_db
from app.db.models import Project, ProjectContextRevision
from app.main import app

N_GENES = 60
SAMPLES = ["S1", "S2", "S3", "S4", "S5", "S6"]
TREATED = {"S4", "S5", "S6"}


def _write_fixtures(root: Path) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    genes = [f"g{i:02d}" for i in range(1, N_GENES + 1)]
    base = {g: 40 + (i * 17) % 50 for i, g in enumerate(genes)}
    counts = root / "counts.csv"
    with counts.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["gene", *SAMPLES])
        for g in genes:
            row = []
            for s in SAMPLES:
                v = base[g]
                if s in TREATED and g == "g01":
                    v *= 8
                elif s in TREATED and g == "g02":
                    v = max(1, v // 8)
                row.append(int(v))
            w.writerow([g, *row])
    group = root / "group.csv"
    with group.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group"])
        for s in SAMPLES:
            w.writerow([s, "treated" if s in TREATED else "control"])
    return counts, group


class FakeProvider:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete_json(self, system, user):
        self.calls.append({"system": system, "user": user})
        if not self.responses:
            raise LLMError("no scripted response left")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item)


@pytest.fixture
def env(client, tmp_path):
    project_data = tmp_path / "project_data"
    _write_fixtures(project_data)
    settings = Settings(
        env="test",
        allowed_data_roots=str(tmp_path),
        data_dir=str(tmp_path / "data"),
        skills_dir="skills",
        llm_provider="disabled",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    project = client.post(
        "/api/v1/projects",
        json={"name": "GSE297974", "data_root": str(project_data)},
    ).json()
    yield client, settings, project, project_data
    app.dependency_overrides.pop(get_settings, None)
    app.dependency_overrides.pop(get_llm_provider, None)


def _chat(client, project_id, **payload):
    resp = client.post(f"/api/v1/projects/{project_id}/chat", json=payload)
    return resp


def test_continuous_rule_mode_flow(env):
    client, settings, project, project_data = env
    pid = project["id"]

    files = client.get(f"/api/v1/projects/{pid}/files").json()
    assert {f["name"]: f["role"] for f in files} == {
        "counts.csv": "counts", "group.csv": "group"
    }

    # 1) exploration, auto-discovered from project data_dir
    r = _chat(client, pid, content="先做数据质控探索")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "awaiting_execution_approval"
    assert body["intent"] == "run_analysis"
    assert body["skill"] == "explore_data"
    assert body["proposal"]["inputs"]["counts"] == str((project_data / "counts.csv").resolve())
    assert body["proposal"]["inputs"]["group"] == str((project_data / "group.csv").resolve())
    assert body["degraded"] is True
    assert "auto-discovered" in (body["note"] or "")
    explore_task = body["task_id"]

    r = _chat(client, pid, content="确认")
    body = r.json()
    assert body["state"] == "completed", r.text
    assert {a["artifact"] for a in body["artifacts"]} == {"sample_qc", "qc_summary", "pca"}
    assert "数据探索与质控完成" in body["assistant"]["content"]
    assert body["task_id"] == explore_task

    # 2) DE inherits inputs from durable project context
    r = _chat(client, pid, content="比较 treated 和 control 做差异分析，用 edger")
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["skill"] == "differential_expression"
    assert body["proposal"]["inputs"]["counts"] == str((project_data / "counts.csv").resolve())
    assert body["proposal"]["params"]["contrast"] == "treated_vs_control"
    assert body["proposal"]["params"]["method"] == "edger"
    assert "inherited input counts" in (body["note"] or "")
    assert body["degraded"] is True

    body = _chat(client, pid, action="confirm").json()
    assert body["state"] == "completed", body
    assert {"de_result", "de_summary", "volcano"} <= {a["artifact"] for a in body["artifacts"]}
    de_execution = body["execution"]
    assert de_execution["ok"] is True
    de_task = body["task_id"]
    de_path = next(
        a["path"] for a in body["artifacts"] if a["artifact"] == "de_result"
    )

    # project artifacts list includes de_result
    arts = client.get(f"/api/v1/projects/{pid}/artifacts").json()
    assert any(a["meta_json"]["artifact"] == "de_result" for a in arts)

    # artifact download endpoint serves the file
    de_art = next(a for a in arts if a["meta_json"]["artifact"] == "de_result")
    dl = client.get(f"/api/v1/tasks/{de_art['task_id']}/artifacts/{de_art['id']}/download")
    assert dl.status_code == 200
    assert len(dl.content) > 0

    # 3) next step: enrichment consumes upstream artifact automatically
    r = _chat(client, pid, content="对结果做富集分析，全部基因")
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["skill"] == "enrichment_analysis"
    assert body["proposal"]["inputs"]["de_result"] == de_path
    assert body["proposal"]["params"]["direction"] == "all"
    assert "using latest artifact de_result" in (body["note"] or "")

    body = _chat(client, pid, content="确认").json()
    assert body["state"] == "completed", body
    assert {"enrichment_result", "enrichment_summary", "enrichment_plot"} <= {
        a["artifact"] for a in body["artifacts"]
    }
    assert "富集分析完成" in body["assistant"]["content"]

    # 4) grounded question answering from durable context
    r = _chat(client, pid, content="结果有哪些显著基因？")
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["intent"] == "question"
    assert body["state"] == "idle"
    assert "显著" in body["assistant"]["content"]
    assert "2" in body["assistant"]["content"]
    assert "无产物" not in body["assistant"]["content"]

    # 5) follow-up modification from project memory: rerun DE with limma + new cutoff
    r = _chat(client, pid, content="用 limma 重新跑差异分析，padj 0.1")
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["skill"] == "differential_expression"
    assert body["proposal"]["params"]["method"] == "limma"
    assert body["proposal"]["params"]["padj_cutoff"] == 0.1
    assert body["proposal"]["inputs"]["counts"] == str((project_data / "counts.csv").resolve())
    body = _chat(client, pid, content="确认").json()
    assert body["state"] == "completed", body
    assert body["execution"]["summary"]["method"] == "limma"
    assert body["execution"]["summary"]["padj_cutoff"] == 0.1
    assert body["task_id"] != de_task

    # memory and history are persisted & inspectable
    ctx = client.get(f"/api/v1/projects/{pid}/context").json()
    keys = {item["field_key"] for item in ctx}
    assert "latest_artifact:de_result" in keys
    assert "summary:differential_expression" in keys
    assert "param:contrast" in keys
    summary_row = next(item for item in ctx if item["field_key"] == "summary:differential_expression")
    assert summary_row["value_json"]["value"]["method"] == "limma"

    msgs = client.get(f"/api/v1/projects/{pid}/messages").json()
    assert any(m["role"] == "user" and "质控探索" in m["content"] for m in msgs)
    assert any(m["role"] == "agent" and m["message_type"] == "result" for m in msgs)
    assert len(client.get(f"/api/v1/projects/{pid}/tasks").json()) == 4


def test_llm_planning_interpretation_and_artifacts(env):
    client, settings, project, project_data = env
    pid = project["id"]
    provider = FakeProvider(
        [
            {
                "intent": "run_analysis",
                "skill": "differential_expression",
                "inputs": [],
                "params": [
                    {
                        "key": "contrast",
                        "value": "treated_vs_control",
                        "status": "user_confirmed",
                        "evidence": "用户指定 treated vs control",
                    },
                    {
                        "key": "method",
                        "value": "edger",
                        "status": "user_confirmed",
                        "evidence": "用户指定 edger",
                    },
                ],
                "answer": None,
            },
            {"summary": "LLM 解读：共发现 2 个显著基因（上调 1，下调 1）。"},
            {
                "intent": "question",
                "skill": None,
                "inputs": [],
                "params": [],
                "answer": "根据已有结果，共有 2 个显著基因。",
            },
            {
                "intent": "next_step",
                "skill": "enrichment_analysis",
                "inputs": [
                    {
                        "key": "de_result",
                        "value": "latest:de_result",
                        "status": "user_confirmed",
                        "evidence": "上一步差异分析产物",
                    }
                ],
                "params": [
                    {
                        "key": "direction",
                        "value": "all",
                        "status": "user_confirmed",
                        "evidence": "全部差异基因",
                    }
                ],
                "answer": None,
            },
            {"summary": "LLM 富集解读：本次未发现显著通路。"},
        ]
    )
    app.dependency_overrides[get_llm_provider] = lambda: provider

    r = _chat(client, pid, content="帮我分析一下这批数据")
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["state"] == "awaiting_execution_approval"
    assert body["skill"] == "differential_expression"
    assert body["degraded"] is False
    assert body["proposal"]["params"] == {"contrast": "treated_vs_control", "method": "edger"}
    assert body["proposal"]["inputs"]["counts"] == str((project_data / "counts.csv").resolve())
    # prompt included discovered files + skills catalog
    first_prompt = provider.calls[0]["user"]
    assert "differential_expression" in first_prompt
    assert "counts.csv" in first_prompt

    body = _chat(client, pid, action="confirm").json()
    assert body["state"] == "completed", body
    assert body["assistant"]["content"] == "LLM 解读：共发现 2 个显著基因（上调 1，下调 1）。"
    assert body["degraded"] is False
    # interpretation prompt included structured summary and preview rows
    interpret_prompt = provider.calls[1]["user"]
    assert "n_significant" in interpret_prompt
    assert "preview_rows" in interpret_prompt

    body = _chat(client, pid, content="结果有几显著基因？").json()
    assert body["intent"] == "question"
    assert body["assistant"]["content"] == "根据已有结果，共有 2 个显著基因。"
    assert body["degraded"] is False

    r = _chat(client, pid, content="继续对差异结果做富集")
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["skill"] == "enrichment_analysis"
    assert body["proposal"]["inputs"]["de_result"].endswith("DE_result.csv")
    assert body["proposal"]["params"]["direction"] == "all"
    # planner received durable memory with upstream artifacts/summary
    planning_prompt = provider.calls[2]["user"]
    assert "latest_artifact:de_result" in planning_prompt
    assert "summary:differential_expression" in planning_prompt

    body = _chat(client, pid, action="confirm").json()
    assert body["state"] == "completed", body
    assert body["assistant"]["content"] == "LLM 富集解读：本次未发现显著通路。"


def test_llm_failure_degrades_and_inferred_fields_require_confirmation(env):
    client, settings, project, project_data = env
    pid = project["id"]

    # malformed / failed LLM call -> explicit degradation to rules
    provider = FakeProvider([LLMError("provider down")])
    app.dependency_overrides[get_llm_provider] = lambda: provider
    r = _chat(client, pid, content="先做数据质控探索")
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["skill"] == "explore_data"
    assert body["state"] == "awaiting_execution_approval"
    assert body["degraded"] is True
    assert "LLM planning failed" in (body["note"] or "")
    _chat(client, pid, action="cancel")

    # agent_inferred inputs must be explicitly confirmed before execution
    provider2 = FakeProvider(
        [
            {
                "intent": "run_analysis",
                "skill": "explore_data",
                "inputs": [
                    {"key": "counts", "value": "counts.csv", "status": "agent_inferred"},
                    {"key": "group", "value": "group.csv", "status": "agent_inferred"},
                ],
                "params": [],
                "answer": None,
            },
            {"summary": "探索完成。"},
        ]
    )
    app.dependency_overrides[get_llm_provider] = lambda: provider2
    body = _chat(client, pid, content="看看数据质量").json()
    assert body["state"] == "interview"
    assert set(body["missing_fields"]) == {"counts", "group"}
    assert body["proposal"] is None

    body = _chat(client, pid, content="是").json()
    assert body["state"] == "interview"
    assert body["missing_fields"] == ["group"]

    # Natural confirmation phrasing ("正确") must be accepted too.
    body = _chat(client, pid, content="正确").json()
    assert body["state"] == "completed", body
    assert body["assistant"]["content"] == "探索完成。"


def test_validation_errors_and_cancel(env):
    client, settings, project, project_data = env
    pid = project["id"]

    # unknown attachment key
    r = _chat(
        client, pid, content="先做质控探索",
        attachments={"bogus": str(project_data / "counts.csv")},
    )
    assert r.status_code == 422

    # attachment outside allowed roots
    r = _chat(
        client, pid, content="先做质控探索",
        attachments={"counts": "/etc/hosts"},
    )
    assert r.status_code == 403

    # unknown explicit skill
    r = _chat(client, pid, content="run", skill="nope")
    assert r.status_code == 404

    # propose then cancel
    body = _chat(client, pid, content="先做质控探索").json()
    assert body["state"] == "awaiting_execution_approval"
    body = _chat(client, pid, action="cancel").json()
    assert body["state"] == "cancelled"
    body = _chat(client, pid, action="confirm").json()
    assert body["state"] == "idle"
    assert "没有待确认" in body["assistant"]["content"]


def test_pending_state_survives_restart(tmp_path):
    project_data = tmp_path / "project_data"
    _write_fixtures(project_data)
    db_path = tmp_path / "rda.db"
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    settings = Settings(
        env="test",
        allowed_data_roots=str(tmp_path),
        data_dir=str(tmp_path / "data"),
        skills_dir="skills",
        llm_provider="disabled",
    )
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    try:
        with TestClient(app) as c1:
            project = c1.post(
                "/api/v1/projects",
                json={"name": "persist", "data_root": str(project_data)},
            ).json()
            pid = project["id"]
            body = c1.post(
                f"/api/v1/projects/{pid}/chat", json={"content": "先做质控探索"}
            ).json()
            assert body["state"] == "awaiting_execution_approval"
            task_id = body["task_id"]

        # simulate application restart: new engine/session + new client
        engine2 = create_engine(
            f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
        )
        Session2 = sessionmaker(bind=engine2, expire_on_commit=False)

        def override_get_db2():
            db = Session2()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db2
        with TestClient(app) as c2:
            msgs = c2.get(f"/api/v1/projects/{pid}/messages").json()
            assert len(msgs) == 2
            body = c2.post(
                f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}
            ).json()
            assert body["state"] == "completed", body
            assert body["task_id"] == task_id
            assert {a["artifact"] for a in body["artifacts"]} == {
                "sample_qc", "qc_summary", "pca"
            }
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_settings, None)


def test_project_memory_versioning():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    db = Session()
    project = Project(name="p")
    db.add(project)
    db.commit()
    db.refresh(project)

    row = upsert_project_field(
        db, project_id=project.id, key="param:contrast",
        value="a_vs_b", status="user_confirmed", source="user_text",
    )
    assert row.version == 1
    row2 = upsert_project_field(
        db, project_id=project.id, key="param:contrast",
        value="a_vs_b", status="user_confirmed", source="user_text",
    )
    assert row2.version == 1
    row3 = upsert_project_field(
        db, project_id=project.id, key="param:contrast",
        value="c_vs_d", status="user_confirmed", source="user_text",
    )
    assert row3.version == 2
    assert get_project_value(db, project.id, "param:contrast") == "c_vs_d"
    revisions = list(db.execute(select(ProjectContextRevision)).scalars())
    assert len(revisions) == 2
    assert revisions[-1].prev_value_json == {"value": "a_vs_b"}
    assert len(list_project_context(db, project.id)) == 1


def test_llm_no_skill_falls_back_to_contrast_rule(env):
    client, settings, project, project_data = env
    pid = project["id"]
    provider = FakeProvider(
        [
            {
                "intent": "question",
                "skill": None,
                "inputs": [],
                "params": [],
                "answer": "请确认对比方向。",
            }
        ]
    )
    app.dependency_overrides[get_llm_provider] = lambda: provider
    r = _chat(client, pid, content="继续这个分析项目，分组信息为：MSI vs MSS/EMT")
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["skill"] == "differential_expression"
    assert body["state"] == "awaiting_execution_approval"
    assert body["proposal"]["params"]["contrast"] == "MSI_vs_MSS/EMT"
    assert "deterministic skill detection" in (body["note"] or "")


def test_rejected_inferred_value_is_cleared_and_user_can_supply_new_value(env):
    client, settings, project, project_data = env
    pid = project["id"]
    provider = FakeProvider(
        [
            {
                "intent": "run_analysis",
                "skill": "differential_expression",
                "inputs": [],
                "params": [
                    {
                        "key": "contrast",
                        "value": "treated_vs_control",
                        "status": "agent_inferred",
                    }
                ],
                "answer": None,
            },
            {
                "intent": "modify_analysis",
                "skill": "differential_expression",
                "inputs": [],
                "params": [
                    {
                        "key": "contrast",
                        "value": "treated_vs_control",
                        "status": "user_confirmed",
                    },
                    {"key": "method", "value": "edger", "status": "user_confirmed"},
                ],
                "answer": None,
            },
        ]
    )
    app.dependency_overrides[get_llm_provider] = lambda: provider
    try:
        body = _chat(client, pid, content="帮我分析一下这批数据").json()
        assert body["state"] == "interview", body
        assert "treated_vs_control" in body["question"]

        # Rejecting an inferred value must not loop on the same yes/no question.
        body = _chat(client, pid, content="不正确").json()
        assert body["state"] == "interview", body
        assert body["missing_fields"] == ["contrast"]
        assert "已清除" in body["assistant"]["content"]
        assert "treated_vs_control" not in body["assistant"]["content"]

        # Supplying the corrected value proceeds to the proposal.
        body = _chat(
            client, pid, content="比较 treated 和 control 做差异分析，用 edger"
        ).json()
        assert body["state"] == "awaiting_execution_approval", body
        assert body["proposal"]["params"]["contrast"] == "treated_vs_control"
        assert body["proposal"]["params"]["method"] == "edger"
    finally:
        app.dependency_overrides.pop(get_llm_provider, None)


def test_natural_cancel_reads_as_cancel_not_new_analysis(env):
    client, settings, project, project_data = env
    pid = project["id"]
    body = _chat(client, pid, content="先做质控探索").json()
    assert body["state"] == "awaiting_execution_approval"
    body = _chat(client, pid, content="取消吧").json()
    assert body["state"] == "cancelled"
    assert "已取消" in body["assistant"]["content"]


def test_affirmative_with_extra_edit_confirms_and_applies_edit(env):
    client, settings, project, project_data = env
    pid = project["id"]
    provider = FakeProvider(
        [
            {
                "intent": "run_analysis",
                "skill": "differential_expression",
                "inputs": [],
                "params": [
                    {
                        "key": "contrast",
                        "value": "treated_vs_control",
                        "status": "agent_inferred",
                    }
                ],
                "answer": None,
            },
            {
                "intent": "modify_analysis",
                "skill": "differential_expression",
                "inputs": [],
                "params": [
                    {"key": "method", "value": "limma", "status": "user_confirmed"}
                ],
                "answer": None,
            },
        ]
    )
    app.dependency_overrides[get_llm_provider] = lambda: provider
    try:
        body = _chat(client, pid, content="帮我分析一下这批数据").json()
        assert body["state"] == "interview", body
        body = _chat(client, pid, content="正确，用 limma").json()
        assert body["state"] == "awaiting_execution_approval", body
        assert body["proposal"]["params"]["contrast"] == "treated_vs_control"
        assert body["proposal"]["params"]["method"] == "limma"
    finally:
        app.dependency_overrides.pop(get_llm_provider, None)


def test_rule_mode_continue_project_then_supply_contrast_and_confirm(env):
    client, settings, project, project_data = env
    pid = project["id"]
    body = _chat(client, pid, content="让我们继续这个项目的差异分析吧").json()
    assert body["skill"] == "differential_expression"
    if body["state"] == "interview":
        body = _chat(client, pid, content="treated_vs_control").json()
    assert body["state"] == "awaiting_execution_approval", body
    assert body["proposal"]["params"]["contrast"] == "treated_vs_control"

    body = _chat(client, pid, content="正确").json()
    assert body["state"] == "completed", body
    assert "de_result" in {a["artifact"] for a in body["artifacts"]}
