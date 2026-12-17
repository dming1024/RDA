import csv
import json
from pathlib import Path

from app.core.config import Settings, get_settings
from app.main import app

N_GENES = 60
SAMPLES = ["S1", "S2", "S3", "S4", "S5", "S6"]
TREATED = {"S4", "S5", "S6"}


def _write_fixtures(root: Path) -> tuple[Path, Path]:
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


def _use_settings(tmp_path: Path, *, allowed: Path | None = None) -> Settings:
    settings = Settings(
        env="test",
        allowed_data_roots=str(allowed if allowed is not None else tmp_path),
        data_dir=str(tmp_path / "data"),
        skills_dir="skills",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    return settings


def _make_task(client) -> tuple[dict, dict]:
    project = client.post("/api/v1/projects", json={"name": "p"}).json()
    task = client.post(
        "/api/v1/tasks", json={"project_id": project["id"], "title": "de"}
    ).json()
    return project, task


def test_list_skills(client, tmp_path):
    _use_settings(tmp_path)
    resp = client.get("/api/v1/skills")
    assert resp.status_code == 200, resp.text
    names = {s["name"] for s in resp.json()}
    assert "differential_expression" in names
    de = next(s for s in resp.json() if s["name"] == "differential_expression")
    contrast = next(p for p in de["params"] if p["name"] == "contrast")
    assert contrast["required"] is True


def test_execute_skill_success(client, tmp_path):
    _use_settings(tmp_path)
    _, task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)

    resp = client.post(
        f"/api/v1/tasks/{task['id']}/execute",
        json={
            "skill": "differential_expression",
            "inputs": {"counts": str(counts), "group": str(group)},
            "params": {
                "contrast": "treated_vs_control",
                "method": "edger",
                "min_count": 1,
            },
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True and body["exit_code"] == 0
    assert body["summary"]["method"] == "edger"
    assert body["summary"]["n_up"] >= 1 and body["summary"]["n_down"] >= 1
    assert {a["artifact"] for a in body["artifacts"]} == {
        "de_result", "de_summary", "volcano"
    }
    for art in body["artifacts"]:
        assert Path(art["path"]).is_file()

    # Results live in the project-level workspace, grouped by skill.
    project_ws = tmp_path / "data" / "workspaces" / task["project_id"]
    ws = Path(body["workspace"])
    assert ws == project_ws
    assert ws.is_relative_to(tmp_path / "data" / "workspaces")
    assert (ws / "outputs" / "differential_expression" / "DE_result.csv").is_file()
    assert all(
        Path(a["path"]).is_relative_to(project_ws / "outputs" / "differential_expression")
        for a in body["artifacts"]
    )
    # Technical run archive is kept separate (no task-id directories).
    assert (ws / "_runs" / body["run_id"] / "outputs" / "DE_result.csv").is_file()
    assert not (ws / task["id"]).exists()

    arts = client.get(f"/api/v1/tasks/{task['id']}/artifacts")
    assert arts.status_code == 200
    rows = arts.json()
    assert len(rows) == 3
    assert all(r["sha256"] and r["size_bytes"] > 0 for r in rows)
    assert all(r["inference_type"] == "confirmatory" for r in rows)


def test_execute_persists_provenance(client, tmp_path):
    _use_settings(tmp_path)
    _, task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)
    client.post(
        f"/api/v1/tasks/{task['id']}/execute",
        json={
            "skill": "differential_expression",
            "inputs": {"counts": str(counts), "group": str(group)},
            "params": {"contrast": "treated_vs_control", "method": "edger", "min_count": 1},
        },
    )
    from sqlalchemy import select

    from app.db.base import get_db
    from app.db.models import ProvenanceRecord

    # Reach the test session via the route dependency override.
    db = next(app.dependency_overrides[get_db]())
    try:
        recs = list(db.execute(select(ProvenanceRecord).where(
            ProvenanceRecord.task_id == task["id"])).scalars())
    finally:
        db.close()
    assert len(recs) == 1
    assert recs[0].record_type == "skill_run"
    assert recs[0].payload_json["skill"] == "differential_expression"


def test_execute_unknown_skill_404(client, tmp_path):
    _use_settings(tmp_path)
    _, task = _make_task(client)
    resp = client.post(
        f"/api/v1/tasks/{task['id']}/execute",
        json={"skill": "nope", "inputs": {}, "params": {}},
    )
    assert resp.status_code == 404


def test_execute_missing_task_404(client, tmp_path):
    _use_settings(tmp_path)
    resp = client.post(
        "/api/v1/tasks/does-not-exist/execute",
        json={"skill": "differential_expression", "inputs": {}, "params": {}},
    )
    assert resp.status_code == 404


def test_execute_rejects_outside_allowed_roots(client, tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    _use_settings(tmp_path, allowed=allowed)
    _, task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)  # under tmp_path, not allowed/
    resp = client.post(
        f"/api/v1/tasks/{task['id']}/execute",
        json={
            "skill": "differential_expression",
            "inputs": {"counts": str(counts), "group": str(group)},
            "params": {"contrast": "treated_vs_control"},
        },
    )
    assert resp.status_code == 403
    assert "allowed" in resp.json()["detail"]


def test_execute_invalid_params_422(client, tmp_path):
    _use_settings(tmp_path)
    _, task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)
    resp = client.post(
        f"/api/v1/tasks/{task['id']}/execute",
        json={
            "skill": "differential_expression",
            "inputs": {"counts": str(counts), "group": str(group)},
            "params": {},  # missing required contrast
        },
    )
    assert resp.status_code == 422


def test_repeated_runs_share_project_outputs_without_overwriting(client, tmp_path):
    _use_settings(tmp_path)
    project, task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)

    def _run(method: str):
        return client.post(
            f"/api/v1/tasks/{task['id']}/execute",
            json={
                "skill": "differential_expression",
                "inputs": {"counts": str(counts), "group": str(group)},
                "params": {"contrast": "treated_vs_control", "method": method, "min_count": 1},
            },
        ).json()

    first = _run("edger")
    first_path = next(a["path"] for a in first["artifacts"] if a["artifact"] == "de_summary")
    first_bytes = Path(first_path).read_bytes()

    second = _run("limma")
    second_path = next(a["path"] for a in second["artifacts"] if a["artifact"] == "de_summary")
    assert Path(second_path).read_bytes() != first_bytes
    # Different content never overwrites the earlier artifact; it is versioned.
    assert second_path != first_path
    assert Path(first_path).read_bytes() == first_bytes
    project_ws = tmp_path / "data" / "workspaces" / project["id"]
    assert Path(first_path).is_relative_to(project_ws / "outputs" / "differential_expression")
    assert Path(second_path).is_relative_to(project_ws / "outputs" / "differential_expression")
    # Both technical runs are archived under _runs without task directories.
    assert (project_ws / "_runs" / first["run_id"]).is_dir()
    assert (project_ws / "_runs" / second["run_id"]).is_dir()
    assert not (project_ws / task["id"]).exists()
