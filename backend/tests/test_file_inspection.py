import csv
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agent.llm import get_llm_provider
from app.core.config import Settings, get_settings
from app.execution.file_preview import format_file_preview, preview_file
from app.main import app

SAMPLES = ["S1", "S2", "S3", "S4", "S5", "S6"]


def _write_group(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "group_table.csv"
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group"])
        for s in SAMPLES:
            w.writerow([s, "treated" if s in {"S4", "S5", "S6"} else "control"])
    return path


def _write_counts(root: Path) -> Path:
    path = root / "counts.csv"
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["gene", *SAMPLES])
        for i in range(1, 21):
            w.writerow([f"g{i:02d}", *[100 + i + j for j in range(6)]])
    return path


def test_preview_file_reports_structure_and_value_counts(tmp_path):
    group = _write_group(tmp_path)
    preview = preview_file(group, roots=[str(tmp_path)])
    assert preview["kind"] == "delimited"
    assert preview["columns"] == ["sample", "group"]
    assert preview["n_rows"] == 6
    assert preview["preview_rows"][0] == {"sample": "S1", "group": "control"}
    stats = {s["column"]: s for s in preview["column_stats"]}
    assert stats["group"]["value_counts"] == {"control": 3, "treated": 3}
    text = format_file_preview(preview)
    assert "group_table.csv" in text
    assert "数据行数：6" in text
    assert "control(3)" in text


def test_preview_file_rejects_outside_root(tmp_path):
    group = _write_group(tmp_path / "data")
    with pytest.raises(PermissionError):
        preview_file(group, roots=[str(tmp_path / "other")])


def _make_env(client, tmp_path):
    data_root = tmp_path / "data"
    _write_group(data_root)
    _write_counts(data_root)
    settings = Settings(
        env="test",
        allowed_data_roots=str(tmp_path),
        data_dir=str(tmp_path / "app_data"),
        skills_dir="skills",
        llm_provider="disabled",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    project = client.post(
        "/api/v1/projects",
        json={"name": "inspect", "data_root": str(data_root)},
    ).json()
    return settings, project


def test_chat_view_file_answers_with_content_not_skill(client, tmp_path):
    _settings, project = _make_env(client, tmp_path)
    pid = project["id"]
    r = client.post(
        f"/api/v1/projects/{pid}/chat",
        json={"content": "请你查看下group_table.csv这个文件"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["intent"] == "inspect_file", body
    assert body["skill"] is None
    assert body["proposal"] is None
    content = body["assistant"]["content"]
    assert "group_table.csv" in content
    assert "sample | group" in content
    assert "control(3)" in content and "treated(3)" in content
    # No analysis task was created.
    tasks = client.get(f"/api/v1/projects/{pid}/tasks").json()
    assert tasks == []


def test_chat_file_group_question_answers_from_preview(client, tmp_path):
    _settings, project = _make_env(client, tmp_path)
    pid = project["id"]
    r = client.post(
        f"/api/v1/projects/{pid}/chat",
        json={"content": "group_table.csv 里有哪些分组？"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["intent"] == "inspect_file", body
    assert "control(3)" in body["assistant"]["content"]
    assert "treated(3)" in body["assistant"]["content"]


def test_inspection_request_still_analyzes_when_run_verb_present(client, tmp_path):
    _settings, project = _make_env(client, tmp_path)
    pid = project["id"]
    r = client.post(
        f"/api/v1/projects/{pid}/chat",
        json={
            "content": "查看 counts.csv 后比较 treated 和 control 做差异分析，用 limma"
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["intent"] != "inspect_file"
    assert body["skill"] == "differential_expression"
    assert body["state"] == "awaiting_execution_approval", body


class _ExplodingProvider:
    def __init__(self):
        self.called = False

    def complete_json(self, system, user):
        self.called = True
        raise AssertionError("LLM should not be needed for direct file inspection")

    def complete_with_tools(self, *args, **kwargs):
        self.called = True
        raise AssertionError("LLM should not be needed for direct file inspection")


def test_file_inspection_bypasses_llm_misrouting(client, tmp_path):
    settings, project = _make_env(client, tmp_path)
    provider = _ExplodingProvider()
    app.dependency_overrides[get_llm_provider] = lambda: provider
    try:
        pid = project["id"]
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "请查看 group_table.csv"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["intent"] == "inspect_file"
        assert provider.called is False
        assert "control(3)" in body["assistant"]["content"]
    finally:
        app.dependency_overrides.pop(get_llm_provider, None)
        app.dependency_overrides.pop(get_settings, None)
