"""Conversational confirmation of the project's data storage directory."""

from __future__ import annotations

import csv
from pathlib import Path

from app.agent.llm import get_llm_provider
from app.core.config import Settings, get_settings
from app.main import app


def _write_fixtures(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    samples = ["S1", "S2", "S3", "S4", "S5", "S6"]
    treated = {"S4", "S5", "S6"}
    with (root / "counts.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["gene", *samples])
        for i in range(1, 31):
            gene = f"g{i:02d}"
            base = 40 + i
            row = []
            for s in samples:
                v = base
                if s in treated and gene == "g01":
                    v *= 8
                elif s in treated and gene == "g02":
                    v = max(1, v // 8)
                row.append(int(v))
            w.writerow([gene, *row])
    with (root / "group.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group"])
        for s in samples:
            w.writerow([s, "treated" if s in treated else "control"])


def test_data_root_is_confirmed_in_multiturn_chat(client, tmp_path):
    data_dir = tmp_path / "my_data"
    _write_fixtures(data_dir)
    settings = Settings(
        env="test",
        data_dir=str(tmp_path / "rda_data"),
        skills_dir="skills",
        llm_provider="disabled",
    )
    assert settings.allowed_root_list() == []
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    try:
        project = client.post("/api/v1/projects", json={"name": "conv"}).json()
        pid = project["id"]
        assert project["data_root"] is None

        # Turn 1: analysis request without any data path -> asks for directory.
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "帮我做差异分析", "action": "message"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["state"] == "interview"
        assert body["skill"] == "differential_expression"
        assert "data_root" in body["missing_fields"]
        assert "数据存储目录" in body["question"]

        # Turn 2: invalid path -> rejected and re-asked, project root unchanged.
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "/definitely/not/a/real/data/dir", "action": "message"},
        )
        body = r.json()
        assert body["state"] == "interview"
        assert "不存在" in body["question"]
        assert client.get(f"/api/v1/projects/{pid}").json()["data_root"] is None

        # Turn 3: valid path -> confirmed and stored on project, next question.
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": str(data_dir), "action": "message"},
        )
        body = r.json()
        assert body["state"] == "interview"
        assert "已确认数据存储路径" in body["question"]
        assert "contrast" in body["question"]
        assert client.get(f"/api/v1/projects/{pid}").json()["data_root"] == str(
            data_dir.resolve()
        )
        files = client.get(f"/api/v1/projects/{pid}/files").json()
        assert {f["name"] for f in files} == {"counts.csv", "group.csv"}

        # Turn 4: contrast supplied -> inputs auto-discovered -> proposal ready.
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "treated_vs_control", "action": "message"},
        )
        body = r.json()
        assert body["state"] == "awaiting_execution_approval", body
        assert body["proposal"]["inputs"]["counts"] == str(
            (data_dir / "counts.csv").resolve()
        )
        assert body["proposal"]["inputs"]["group"] == str(
            (data_dir / "group.csv").resolve()
        )
        assert body["proposal"]["params"]["contrast"] == "treated_vs_control"

        # Turn 5: explicit confirmation executes.
        done = client.post(f"/api/v1/projects/{pid}/chat", json={"action": "confirm"})
        body = done.json()
        assert body["state"] == "completed", body
        assert "de_result" in {a["artifact"] for a in body["artifacts"]}
    finally:
        app.dependency_overrides.pop(get_settings, None)
        app.dependency_overrides.pop(get_llm_provider, None)


def test_path_only_message_confirms_directory_before_analysis(client, tmp_path):
    data_dir = tmp_path / "only_data"
    _write_fixtures(data_dir)
    settings = Settings(
        env="test",
        data_dir=str(tmp_path / "rda_data"),
        skills_dir="skills",
        llm_provider="disabled",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    try:
        project = client.post("/api/v1/projects", json={"name": "conv2"}).json()
        pid = project["id"]
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": str(data_dir), "action": "message"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["intent"] == "set_data_root"
        assert body["state"] == "idle"
        assert "已确认数据存储路径" in body["assistant"]["content"]
        assert "counts.csv" in body["assistant"]["content"]
        assert client.get(f"/api/v1/projects/{pid}").json()["data_root"] == str(
            data_dir.resolve()
        )
    finally:
        app.dependency_overrides.pop(get_settings, None)
        app.dependency_overrides.pop(get_llm_provider, None)


def test_data_root_path_adjacent_to_chinese_is_recognized(client, tmp_path):
    data_dir = tmp_path / "natural_data"
    _write_fixtures(data_dir)
    settings = Settings(
        env="test",
        data_dir=str(tmp_path / "rda_data"),
        skills_dir="skills",
        llm_provider="disabled",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    try:
        project = client.post("/api/v1/projects", json={"name": "natural"}).json()
        pid = project["id"]
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": f"数据在{data_dir}", "action": "message"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["intent"] == "set_data_root"
        assert "counts.csv" in body["assistant"]["content"]
        assert client.get(f"/api/v1/projects/{pid}").json()["data_root"] == str(
            data_dir.resolve()
        )
    finally:
        app.dependency_overrides.pop(get_settings, None)
        app.dependency_overrides.pop(get_llm_provider, None)
