import csv
import gzip
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.models  # noqa: F401
from app.agent.llm import get_llm_provider
from app.agent.rules import detect_skill
from app.core.config import Settings, get_settings
from app.db.base import Base, get_db
from app.execution.discovery import scan_project_files
from app.execution.runner import run_skill
from app.execution.workspace import TaskWorkspace
from app.main import app
from app.skills.contract import load_contract, validate_outputs
from app.skills.registry import discover

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"

SAMPLES = ["GSM1", "GSM2", "GSM3", "GSM4", "GSM5", "GSM6"]
TITLES = ["T1", "T2", "T3", "T4", "T5", "T6"]
STAGES = ["early", "late", "early", "late", "early", "late"]


def _write_series_matrix(
    path: Path, *, gz: bool = True, stages: list[str] | None = None,
    n_probes: int = 4,
) -> Path:
    stages = stages or STAGES
    rows = []
    for p in range(n_probes):
        base = 0.5 + 0.37 * p
        if p % 3 == 0 and stages[0] != stages[1]:
            vals = [base + (0.8 if st == stages[0] else 0.0) + 0.01 * j for j, st in enumerate(stages)]
        else:
            vals = [base + 0.05 * j for j in range(6)]
        rows.append(f'"probe_{p:02d}"\t' + "\t".join(f"{v:.6f}" for v in vals))
    lines = [
        '!Series_title\t"synthetic GEO series matrix"',
        '!Sample_title\t' + "\t".join(f'"{t}"' for t in TITLES),
        '!Sample_geo_accession\t' + "\t".join(f'"{s}"' for s in SAMPLES),
        '!Sample_source_name_ch1\t' + "\t".join(f'"tumor {i}"' for i in range(1, 7)),
        '!Sample_characteristics_ch1\t' + "\t".join('"tissue: tumor"' for _ in SAMPLES),
        '!Sample_characteristics_ch1\t'
        + "\t".join(f'"stage: {st}"' for st in stages),
        '!Sample_characteristics_ch1\t'
        + "\t".join(f'"patient: {i}"' for i in range(1, 7)),
        "!series_matrix_table_begin",
        '"ID_REF"\t' + "\t".join(f'"{s}"' for s in SAMPLES),
        *rows,
        "!series_matrix_table_end",
    ]
    text = "\n".join(lines) + "\n"
    if gz:
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            fh.write(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def registry():
    return discover(SKILLS_DIR)


def test_geo_series_matrix_extract_without_group(tmp_path, registry):
    sm = _write_series_matrix(tmp_path / "GSE999_series_matrix.txt.gz")
    ws = TaskWorkspace.create(tmp_path / "ws", "p", "geo")
    result = run_skill(
        registry.get("geo_series_matrix_extract"),
        inputs={"series_matrix": sm},
        params={},
        workspace=ws,
    )
    assert result.ok, result.stderr
    assert {a.artifact for a in result.artifacts} == {
        "counts", "sample_metadata", "characteristics_fields", "extract_summary"
    }
    assert not (ws.outputs / "group_table.csv").exists()
    summary = json.loads((ws.outputs / "extract_summary.json").read_text())
    assert summary["n_features"] == 4
    assert summary["n_samples"] == 6
    assert summary["n_fields"] == 3
    assert summary["group"]["present"] is False
    fields = {f["field"]: f for f in summary["fields"]}
    assert fields["tissue"]["n_distinct"] == 1
    assert fields["stage"]["n_distinct"] == 2
    assert fields["stage"]["top_values"] == {"early": 3, "late": 3}
    assert summary["expression"]["all_integer"] is False
    assert "not raw counts" in summary["expression"]["hint"]

    with (ws.outputs / "expression_matrix.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 4
    assert list(rows[0].keys())[:2] == ["ID_REF", "GSM1"]
    with (ws.outputs / "sample_metadata.csv").open() as fh:
        meta = list(csv.DictReader(fh))
    assert [r["sample"] for r in meta] == SAMPLES
    assert [r["title"] for r in meta] == TITLES
    assert [r["stage"] for r in meta] == STAGES


def test_geo_series_matrix_extract_group_field(tmp_path, registry):
    sm = _write_series_matrix(tmp_path / "GSE999_series_matrix.txt.gz")
    ws = TaskWorkspace.create(tmp_path / "ws", "p", "geo")
    result = run_skill(
        registry.get("geo_series_matrix_extract"),
        inputs={"series_matrix": sm},
        params={"group_field": "stage"},
        workspace=ws,
    )
    assert result.ok, result.stderr
    assert "group" in {a.artifact for a in result.artifacts}
    with (ws.outputs / "group_table.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["sample"], r["group"]) for r in rows] == list(zip(SAMPLES, STAGES))
    summary = json.loads((ws.outputs / "extract_summary.json").read_text())
    assert summary["group"] == {
        "present": True,
        "source": "characteristics",
        "field": "stage",
        "n_groups": 2,
        "groups": {"early": 3, "late": 3},
    }


def test_geo_series_matrix_extract_annotation_two_columns(tmp_path, registry):
    sm = _write_series_matrix(tmp_path / "GSE999_series_matrix.txt.gz")
    ann = tmp_path / "ACRG_sample_annotation.csv"
    with ann.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["GSM_ID", "ACRG_subtype"])
        for s, g in zip(SAMPLES, ["MSI", "MSS/TP53-", "MSI", "MSS/EMT", "MSS/TP53+", "MSI"]):
            w.writerow([s, g])
    ws = TaskWorkspace.create(tmp_path / "ws", "p", "geo")
    result = run_skill(
        registry.get("geo_series_matrix_extract"),
        inputs={"series_matrix": sm, "annotation": ann},
        params={},
        workspace=ws,
    )
    assert result.ok, result.stderr
    summary = json.loads((ws.outputs / "extract_summary.json").read_text())
    assert summary["group"]["present"] is True
    assert summary["group"]["source"] == "annotation"
    assert summary["group"]["groups"]["MSI"] == 3
    with (ws.outputs / "group_table.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0] == {"sample": "GSM1", "group": "MSI"}


def test_geo_series_matrix_extract_rejects_unknown_group_field(tmp_path, registry):
    sm = _write_series_matrix(tmp_path / "GSE999_series_matrix.txt.gz")
    ws = TaskWorkspace.create(tmp_path / "ws", "p", "geo")
    result = run_skill(
        registry.get("geo_series_matrix_extract"),
        inputs={"series_matrix": sm},
        params={"group_field": "missing_key"},
        workspace=ws,
    )
    assert not result.ok
    assert "not found in characteristics fields" in result.stderr


def test_optional_output_is_not_required_but_validated_when_present(tmp_path):
    skill_dir = tmp_path / "opt_skill"
    (skill_dir / "lib").mkdir(parents=True)
    (skill_dir / "lib" / "analysis.R").write_text("run_x <- function(...) NULL\n")
    (skill_dir / "skill.md").write_text(
        """---
name: opt_skill
version: 0.1.0
language: r
description: demo
entrypoint: {file: lib/analysis.R, call: run_x}
inputs: {required: [], properties: {}}
params: {required: [], properties: {}}
outputs:
  - {artifact: main, kind: report, path: outputs/main.json}
  - {artifact: extra, kind: table, path: outputs/extra.csv, required: false, schema: {columns: [sample, group]}}
---
# demo
""",
        encoding="utf-8",
    )
    contract = load_contract(skill_dir / "skill.md")
    assert [o.required for o in contract.outputs] == [True, False]
    ws = tmp_path / "ws"
    (ws / "outputs").mkdir(parents=True)
    (ws / "outputs" / "main.json").write_text('{"ok": true}')
    infos = validate_outputs(contract, ws)
    assert [i.artifact for i in infos] == ["main"]
    (ws / "outputs" / "extra.csv").write_text("sample,group\nS1,a\n")
    infos = validate_outputs(contract, ws)
    assert [i.artifact for i in infos] == ["main", "extra"]


def test_discovery_reads_gzipped_series_matrix_header_and_role(tmp_path):
    _write_series_matrix(tmp_path / "GSE999_series_matrix.txt.gz")
    files = scan_project_files(
        SimpleNamespace(data_root=str(tmp_path)), [str(tmp_path)]
    )
    assert len(files) == 1
    item = files[0]
    assert item["suffix"] == ".txt.gz"
    assert item["role"] == "series_matrix"
    assert item["columns"][:1] == ["!Series_title"]


def test_detect_skill_routes_geo_series_matrix():
    reg = discover(SKILLS_DIR)
    assert (
        detect_skill("帮我拆分 GSE999_series_matrix.txt.gz", reg)
        == "geo_series_matrix_extract"
    )
    assert detect_skill("解析这个 GEO 数据", reg) == "geo_series_matrix_extract"


@pytest.fixture
def geo_env(tmp_path):
    data_dir = tmp_path / "project_data"
    data_dir.mkdir()
    _write_series_matrix(data_dir / "GSE999_series_matrix.txt.gz")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        db = TestSession()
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
    app.dependency_overrides[get_llm_provider] = None
    app.dependency_overrides.pop(get_llm_provider, None)
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={"name": "geo", "data_root": str(data_dir)},
        ).json()
        yield client, project, data_dir
    app.dependency_overrides.clear()


def test_project_chat_geo_extract_and_artifact_chaining(geo_env):
    client, project, data_dir = geo_env
    pid = project["id"]

    files = client.get(f"/api/v1/projects/{pid}/files").json()
    assert {f["name"]: f["role"] for f in files} == {
        "GSE999_series_matrix.txt.gz": "series_matrix"
    }

    r = client.post(
        f"/api/v1/projects/{pid}/chat",
        json={"content": "帮我拆分 GSE999_series_matrix.txt.gz", "action": "message"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["skill"] == "geo_series_matrix_extract"
    assert body["state"] == "awaiting_execution_approval"
    assert body["proposal"]["inputs"]["series_matrix"] == str(
        (data_dir / "GSE999_series_matrix.txt.gz").resolve()
    )
    assert "group" not in body["proposal"]["inputs"]

    body = client.post(
        f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}
    ).json()
    assert body["state"] == "completed", body
    assert {a["artifact"] for a in body["artifacts"]} == {
        "counts", "sample_metadata", "characteristics_fields", "extract_summary"
    }

    # Second turn selects group_field by wording; input inherited from project context.
    r = client.post(
        f"/api/v1/projects/{pid}/chat",
        json={"content": "用 stage 字段重新拆分", "action": "message"},
    )
    body = r.json()
    assert body["skill"] == "geo_series_matrix_extract"
    assert body["proposal"]["params"]["group_field"] == "stage"
    assert body["proposal"]["inputs"]["series_matrix"] == str(
        (data_dir / "GSE999_series_matrix.txt.gz").resolve()
    )
    body = client.post(
        f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}
    ).json()
    assert body["state"] == "completed", body
    assert "group" in {a["artifact"] for a in body["artifacts"]}

    # Downstream explore_data inherits artifact 'counts' and 'group' by logical name.
    r = client.post(
        f"/api/v1/projects/{pid}/chat",
        json={"content": "先做数据质控探索", "action": "message"},
    )
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["skill"] == "explore_data"
    assert body["proposal"]["inputs"]["counts"].endswith("expression_matrix.csv")
    assert body["proposal"]["inputs"]["group"].endswith("group_table.csv")
    body = client.post(
        f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}
    ).json()
    assert body["state"] == "completed", body
    assert {"sample_qc", "qc_summary", "pca"} <= {
        a["artifact"] for a in body["artifacts"]
    }


def test_geo_extract_auto_prepares_de_followup_with_expression_hint(tmp_path):
    data_dir = tmp_path / "project_data"
    data_dir.mkdir()
    slash_stages = ["MSI", "MSS/EMT", "MSI", "MSS/EMT", "MSI", "MSS/EMT"]
    _write_series_matrix(
        data_dir / "GSE999_series_matrix.txt.gz",
        stages=slash_stages,
        n_probes=20,
    )
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        db = TestSession()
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
        with TestClient(app) as client:
            project = client.post(
                "/api/v1/projects",
                json={"name": "geo-chain", "data_root": str(data_dir)},
            ).json()
            pid = project["id"]

            # 1) split with explicit group_field
            r = client.post(
                f"/api/v1/projects/{pid}/chat",
                json={"content": "用 stage 字段拆分 GSE999_series_matrix.txt.gz"},
            )
            body = r.json()
            assert body["skill"] == "geo_series_matrix_extract", body
            assert body["proposal"]["params"]["group_field"] == "stage"
            body = client.post(
                f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}
            ).json()
            assert body["state"] == "completed", body
            assert "下一步可以直接续接差异分析" in body["assistant"]["content"]
            assert "expression_type=other" in body["assistant"]["content"]
            assert "对比方向" in (body["question"] or "")

            # 2) user only supplies contrast; follow-up DE proposal already has
            #    counts/group artifacts + inferred expression_type.
            r = client.post(
                f"/api/v1/projects/{pid}/chat",
                json={"content": "比较 MSI 和 MSS/EMT 做差异分析"},
            )
            body = r.json()
            assert r.status_code == 200, r.text
            assert body["skill"] == "differential_expression", body
            assert body["state"] == "awaiting_execution_approval", body
            assert body["proposal"]["params"]["contrast"] == "MSI_vs_MSS/EMT"
            assert body["proposal"]["params"]["expression_type"] == "other"
            assert body["proposal"]["inputs"]["counts"].endswith("expression_matrix.csv")
            assert body["proposal"]["inputs"]["group"].endswith("group_table.csv")
            assert "expression_type=other" in (body["note"] or "")

            # 3) explicit confirmation runs limma-trend and marks exploratory
            body = client.post(
                f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}
            ).json()
            assert body["state"] == "completed", body
            summary = body["execution"]["summary"]
            assert summary["expression_type"] == "other"
            assert summary["inference_type"] == "exploratory"
            assert summary["contrast"] == "MSI_vs_MSS/EMT"
    finally:
        app.dependency_overrides.clear()


def test_presplit_noncount_matrix_infers_expression_type_for_slash_contrast(tmp_path):
    data_dir = tmp_path / "project_data"
    data_dir.mkdir()
    # pre-split files like the ones produced by an earlier extraction
    with (data_dir / "expression_matrix.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ID_REF", *SAMPLES])
        for i in range(20):
            row = []
            for j, st in enumerate(["MSI", "MSS/EMT", "MSI", "MSS/EMT", "MSI", "MSS/EMT"]):
                v = 1.0 + 0.03 * i + 0.05 * j + (0.4 if st == "MSI" and i % 2 == 0 else 0.0)
                row.append(f"{v:.4f}")
            w.writerow([f"probe_{i:02d}", *row])
    with (data_dir / "group_table.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group"])
        for s, g in zip(SAMPLES, ["MSI", "MSS/EMT", "MSI", "MSS/EMT", "MSI", "MSS/EMT"]):
            w.writerow([s, g])

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        db = TestSession()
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
        with TestClient(app) as client:
            project = client.post(
                "/api/v1/projects",
                json={"name": "presplit", "data_root": str(data_dir)},
            ).json()
            pid = project["id"]
            r = client.post(
                f"/api/v1/projects/{pid}/chat",
                json={
                    "content": "继续这个分析项目，分组信息为：MSI vs MSS/EMT，做差异分析",
                },
            )
            body = r.json()
            assert r.status_code == 200, r.text
            assert body["skill"] == "differential_expression"
            assert body["state"] == "awaiting_execution_approval", body
            assert body["proposal"]["params"]["contrast"] == "MSI_vs_MSS/EMT"
            assert body["proposal"]["params"]["expression_type"] == "other"
            body = client.post(
                f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}
            ).json()
            assert body["state"] == "completed", body
            summary = body["execution"]["summary"]
            assert summary["expression_type"] == "other"
            assert summary["inference_type"] == "exploratory"
            assert summary["contrast"] == "MSI_vs_MSS/EMT"
    finally:
        app.dependency_overrides.clear()
