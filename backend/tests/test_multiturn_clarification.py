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
        for i in range(1, 61):
            gene = f"g{i:02d}"
            base = 40 + (i * 17) % 50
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


def test_rule_mode_vague_request_multiturn_clarification(client, tmp_path):
    data_dir = tmp_path / "data_in"
    _write_fixtures(data_dir)
    skills_dir = Path(__file__).resolve().parents[1] / "skills"
    settings = Settings(
        env="test",
        allowed_data_roots=str(tmp_path),
        data_dir=str(tmp_path / "rda_data"),
        skills_dir=str(skills_dir),
        llm_provider="disabled",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    try:
        project = client.post(
            "/api/v1/projects",
            json={"name": "vague_rule", "data_root": str(data_dir)},
        ).json()
        pid = project["id"]

        # Turn 1: vague request -> agent does not guess; asks what analysis,
        # referencing discovered project files.
        r1 = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "我有一个表达数据，请你帮我分析下吧", "action": "message"},
        ).json()
        assert r1["state"] == "idle"
        assert r1["skill"] is None
        assert "我还不确定要执行哪个分析技能" in r1["assistant"]["content"]
        assert "counts.csv" in r1["assistant"]["content"]

        # Turn 2: goal stated, required contrast missing -> interview question.
        r2 = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "我想做差异表达分析", "action": "message"},
        ).json()
        assert r2["state"] == "interview"
        assert r2["skill"] == "differential_expression"
        assert r2["missing_fields"] == ["contrast"]
        assert "contrast" in r2["question"]

        # Turn 3: user supplies contrast + method -> proposal ready, inputs
        # auto-discovered from project files.
        r3 = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "比较 treated 和 control，用 edger", "action": "message"},
        ).json()
        assert r3["state"] == "awaiting_execution_approval"
        assert r3["proposal"]["params"]["contrast"] == "treated_vs_control"
        assert r3["proposal"]["params"]["method"] == "edger"
        assert set(r3["proposal"]["inputs"]) == {"counts", "group"}

        # Turn 4: explicit confirmation executes
        r4 = client.post(
            f"/api/v1/projects/{pid}/chat", json={"action": "confirm"}
        ).json()
        assert r4["state"] == "completed"
        assert "de_result" in {a["artifact"] for a in r4["artifacts"]}
    finally:
        app.dependency_overrides.pop(get_settings, None)
        app.dependency_overrides.pop(get_llm_provider, None)
