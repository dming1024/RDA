import csv
import hashlib
import json
from pathlib import Path

from app.execution.adapters import read_table
from app.execution.preflight import (
    prepare_input_adaptation,
    profile_contract_inputs,
)
from app.skills.registry import discover

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"

SAMPLES = ["S1", "S2", "S3", "S4", "S5", "S6"]
TREATED = {"S4", "S5", "S6"}


def _registry():
    return discover(SKILLS_DIR)


def _write_standard(tmp_path: Path, name="counts.csv", genes=20):
    samples = SAMPLES
    path = tmp_path / name
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["gene", *samples])
        for i in range(1, genes + 1):
            w.writerow([f"g{i:02d}", *[100 + i + j for j in range(len(samples))]])
    return path


def _write_transposed(tmp_path: Path, name="counts.csv", genes=20):
    genes_list = [f"g{i:02d}" for i in range(1, genes + 1)]
    path = tmp_path / name
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["", *genes_list])
        for j, sample in enumerate(SAMPLES):
            w.writerow([sample, *[100 + i + j for i in range(1, genes + 1)]])
    return path


def _write_group(tmp_path: Path, name="group.csv", header=("sample", "group")):
    path = tmp_path / name
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(list(header))
        for s in SAMPLES:
            w.writerow([s, "treated" if s in TREATED else "control"])
    return path


def _write_wide_group(tmp_path: Path, name="group.csv"):
    path = tmp_path / name
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["group", *SAMPLES])
        w.writerow(["control", *[1 if s not in TREATED else 0 for s in SAMPLES]])
        w.writerow(["treated", *[1 if s in TREATED else 0 for s in SAMPLES]])
    return path


def test_contract_parses_input_format(tmp_path):
    contract = _registry().get("differential_expression")
    assert contract.inputs["counts"].format == "profile:counts_matrix"
    assert contract.inputs["group"].format == "profile:sample_group_table"


def test_preflight_accepts_conforming_inputs(tmp_path):
    contract = _registry().get("differential_expression")
    counts = _write_standard(tmp_path)
    group = _write_group(tmp_path)
    report = profile_contract_inputs(contract, {"counts": counts, "group": group})
    assert report["status"] == "ok"
    assert report["inputs"]["counts"]["status"] == "ok"
    assert report["inputs"]["group"]["status"] == "ok"


def test_adapts_transposed_counts_and_nonstandard_group(tmp_path):
    contract = _registry().get("differential_expression")
    counts = _write_transposed(tmp_path)
    group = _write_group(tmp_path, header=("Sample ID", "Condition"))
    result = prepare_input_adaptation(
        contract, {"counts": counts, "group": group}, tmp_path / "norm"
    )
    assert result["status"] == "adapted", result
    by_key = {rec["input"]: rec for rec in result["records"]}
    assert {op["op"] for op in by_key["counts"]["ops"]} == {"transpose_table"}
    header, rows = read_table(by_key["counts"]["output"])
    assert header == ["gene", *SAMPLES]
    assert rows[0][0] == "g01"
    header_g, _ = read_table(by_key["group"]["output"])
    assert header_g == ["sample", "group"]
    # Original files are untouched.
    assert read_table(counts)[0][0] == ""
    assert read_table(group)[0] == ["Sample ID", "Condition"]


def test_adapts_wide_indicator_group_table(tmp_path):
    contract = _registry().get("differential_expression")
    counts = _write_standard(tmp_path)
    group = _write_wide_group(tmp_path)
    result = prepare_input_adaptation(
        contract, {"counts": counts, "group": group}, tmp_path / "norm"
    )
    assert result["status"] == "adapted", result
    record = next(r for r in result["records"] if r["input"] == "group")
    assert record["ops"][0]["op"] == "melt_group_indicator"
    header, rows = read_table(record["output"])
    assert header == ["sample", "group"]
    mapping = {row[0]: row[1] for row in rows}
    assert mapping["S1"] == "control"
    assert mapping["S4"] == "treated"


def test_adapts_sample_set_intersection(tmp_path):
    contract = _registry().get("differential_expression")
    counts = tmp_path / "counts.csv"
    with counts.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["gene", *SAMPLES, "S7"])
        for i in range(1, 11):
            w.writerow([f"g{i:02d}", *[100 + i + j for j in range(7)]])
    group = tmp_path / "group.csv"
    with group.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group"])
        for s in SAMPLES[:5]:
            w.writerow([s, "treated" if s in TREATED else "control"])
    result = prepare_input_adaptation(
        contract, {"counts": counts, "group": group}, tmp_path / "norm"
    )
    assert result["status"] == "adapted", result
    by_key = {rec["input"]: rec for rec in result["records"]}
    assert read_table(by_key["counts"]["output"])[0] == ["gene", *SAMPLES[:5]]
    rows = read_table(by_key["group"]["output"])[1]
    assert {row[0] for row in rows} == set(SAMPLES[:5])


def test_adapts_de_result_column_aliases(tmp_path):
    contract = _registry().get("enrichment_analysis")
    de = tmp_path / "DE.csv"
    with de.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Gene", "log2FoldChange", "pval", "FDR"])
        for i in range(1, 11):
            w.writerow([f"g{i:02d}", 1.5 if i < 5 else -1.5, 0.001, 0.01])
    result = prepare_input_adaptation(contract, {"de_result": de}, tmp_path / "norm")
    assert result["status"] == "adapted", result
    record = result["records"][0]
    assert read_table(record["output"])[0][:4] == ["gene", "logFC", "pvalue", "padj"]


def test_blocks_non_numeric_counts_with_diagnostics(tmp_path):
    contract = _registry().get("differential_expression")
    counts = tmp_path / "counts.csv"
    counts.write_text("gene,S1,S2\ng1,not_a_number,2\ng2,3,4\n")
    group = _write_group(tmp_path, header=("sample", "group"))
    # group only has 6 samples while counts has 2 -> also mismatched; either way blocked.
    result = prepare_input_adaptation(
        contract, {"counts": counts, "group": group}, tmp_path / "norm"
    )
    assert result["status"] == "blocked"
    assert "无法自动修复" in result["question"]
    assert "non_numeric" in json.dumps(result["report"], ensure_ascii=False) or (
        "非数值" in result["question"]
    )
    assert result["records"] == []


def test_sample_alignment_handles_case_and_extra_columns(tmp_path):
    contract = _registry().get("differential_expression")
    counts = _write_standard(tmp_path)
    # Group with extra metadata columns and lowercase sample names.
    group = tmp_path / "group.csv"
    with group.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group", "batch"])
        for s in SAMPLES:
            w.writerow([s.lower(), "treated" if s in TREATED else "control", "B1"])
    result = prepare_input_adaptation(
        contract, {"counts": counts, "group": group}, tmp_path / "norm"
    )
    assert result["status"] == "adapted", result
    record = next(r for r in result["records"] if r["input"] == "group")
    header, rows = read_table(record["output"])
    assert header == ["sample", "group"]
    assert {row[0] for row in rows} == set(SAMPLES)


# --- end-to-end chat flow ----------------------------------------------------


def _write_chat_fixtures(root: Path) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    genes = [f"g{i:02d}" for i in range(1, 61)]
    base = {g: 40 + (i * 17) % 50 for i, g in enumerate(genes)}
    counts = root / "counts.csv"
    with counts.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["", *genes])
        for s in SAMPLES:
            row = []
            for g in genes:
                v = base[g]
                if s in TREATED and g == "g01":
                    v *= 8
                elif s in TREATED and g == "g02":
                    v = max(1, v // 8)
                row.append(int(v))
            w.writerow([s, *row])
    group = _write_wide_group(root)
    return counts, group


def test_project_chat_adapts_inputs_then_runs_de(client, tmp_path):
    from fastapi.testclient import TestClient  # noqa: F401
    from app.agent.llm import get_llm_provider
    from app.core.config import Settings, get_settings
    from app.main import app

    project_data = tmp_path / "project_data"
    counts, group = _write_chat_fixtures(project_data)
    counts_sha_before = hashlib.sha256(counts.read_bytes()).hexdigest()
    group_sha_before = hashlib.sha256(group.read_bytes()).hexdigest()
    settings = Settings(
        env="test",
        allowed_data_roots=str(tmp_path),
        data_dir=str(tmp_path / "data"),
        skills_dir="skills",
        llm_provider="disabled",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    try:
        project = client.post(
            "/api/v1/projects",
            json={"name": "adapt", "data_root": str(project_data)},
        ).json()
        pid = project["id"]
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "比较 treated 和 control 做差异分析，用 edger"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["state"] == "awaiting_execution_approval", body
        assert body["skill"] == "differential_expression"
        proposal = body["proposal"]
        adaptation = proposal["adaptation"]
        assert len(adaptation) == 2
        by_input = {rec["input"]: rec for rec in adaptation}
        assert by_input["counts"]["output"].endswith("counts.csv")
        assert Path(by_input["counts"]["output"]).is_file()
        assert Path(by_input["group"]["output"]).is_file()
        assert Path(by_input["group"]["output"]).read_text().splitlines()[0] == "sample,group"
        assert proposal["inputs"]["counts"] == by_input["counts"]["output"]
        # originals untouched
        assert hashlib.sha256(counts.read_bytes()).hexdigest() == counts_sha_before
        assert hashlib.sha256(group.read_bytes()).hexdigest() == group_sha_before
        assert "输入适配" in body["assistant"]["content"]
        # adapt note present
        assert "adapted input counts" in (body["note"] or "")

        r = client.post(f"/api/v1/projects/{pid}/chat", json={"action": "confirm"})
        assert r.status_code == 200, r.text
        done = r.json()
        assert done["state"] == "completed", done
        assert {
            "de_result", "de_summary", "volcano"
        } <= {a["artifact"] for a in done["artifacts"]}
        summary = done["execution"]["summary"]
        assert summary["n_tested"] > 0
    finally:
        app.dependency_overrides.pop(get_settings, None)
        app.dependency_overrides.pop(get_llm_provider, None)


def test_project_chat_blocks_unfixable_inputs(client, tmp_path):
    from app.agent.llm import get_llm_provider
    from app.core.config import Settings, get_settings
    from app.main import app

    project_data = tmp_path / "project_data"
    project_data.mkdir()
    (project_data / "counts.csv").write_text(
        "gene,S1,S2\ng1,oops,2\ng2,3,4\n"
    )
    (project_data / "group.csv").write_text("sample,group\nS1,a\nS2,b\n")
    settings = Settings(
        env="test",
        allowed_data_roots=str(tmp_path),
        data_dir=str(tmp_path / "data"),
        skills_dir="skills",
        llm_provider="disabled",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides.pop(get_llm_provider, None)
    try:
        project = client.post(
            "/api/v1/projects",
            json={"name": "blocked", "data_root": str(project_data)},
        ).json()
        pid = project["id"]
        r = client.post(
            f"/api/v1/projects/{pid}/chat",
            json={"content": "比较 a 和 b 做差异分析"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["state"] == "interview", body
        assert body["proposal"] is None
        assert body["question"] and "无法自动修复" in body["question"]
    finally:
        app.dependency_overrides.pop(get_settings, None)
        app.dependency_overrides.pop(get_llm_provider, None)


class _FakeJSONProvider:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def complete_json(self, system, user):
        self.calls.append({"system": system, "user": user})
        if isinstance(self.response, Exception):
            raise self.response
        return self.response if isinstance(self.response, str) else json.dumps(self.response)


def test_llm_composed_declarative_plan_is_validated(tmp_path):
    contract = _registry().get("differential_expression")
    counts = _write_standard(tmp_path)
    group = tmp_path / "group.csv"
    with group.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample_id", "sex", "arm"])
        for s in SAMPLES:
            w.writerow([s, "F", "treated" if s in TREATED else "control"])
    # Deterministic profiler cannot tell which column is the group.
    base = prepare_input_adaptation(
        contract, {"counts": counts, "group": group}, tmp_path / "norm0"
    )
    assert base["status"] == "blocked"

    provider = _FakeJSONProvider(
        {
            "plans": {
                "group": [
                    {
                        "op": "select_columns",
                        "params": {"columns": ["sample_id", "arm"]},
                    },
                    {
                        "op": "rename_columns",
                        "params": {"mapping": {"sample_id": "sample", "arm": "group"}},
                    },
                ]
            },
            "explanation": "arm column is the experimental group",
        }
    )
    result = prepare_input_adaptation(
        contract,
        {"counts": counts, "group": group},
        tmp_path / "norm",
        provider=provider,
    )
    assert result["status"] == "adapted", result
    assert result["llm_planned"] is True
    assert provider.calls and "adapter_operations" in provider.calls[0]["user"]
    record = next(r for r in result["records"] if r["input"] == "group")
    header, rows = read_table(record["output"])
    assert header == ["sample", "group"]
    assert {row[0] for row in rows} == set(SAMPLES)


def test_llm_plan_failing_revalidation_is_rejected(tmp_path):
    contract = _registry().get("differential_expression")
    counts = _write_standard(tmp_path)
    group = tmp_path / "group.csv"
    with group.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample_id", "sex", "arm"])
        for s in SAMPLES:
            w.writerow([s, "F", "treated" if s in TREATED else "control"])
    provider = _FakeJSONProvider(
        {
            "plans": {
                "group": [
                    {
                        "op": "select_columns",
                        "params": {"columns": ["sex", "arm"]},
                    },
                    {
                        "op": "rename_columns",
                        "params": {"mapping": {"sex": "sample", "arm": "group"}},
                    },
                ]
            }
        }
    )
    result = prepare_input_adaptation(
        contract,
        {"counts": counts, "group": group},
        tmp_path / "norm",
        provider=provider,
    )
    # Re-validation rejects the plan (sample names do not match counts).
    assert result["status"] == "blocked"
    assert result["records"] == []


def test_transposed_counts_keeps_all_samples_beyond_profile_sample_limit(tmp_path):
    contract = _registry().get("differential_expression")
    n_samples = 250
    samples = [f"SM{i:03d}" for i in range(n_samples)]
    genes = [f"g{i:02d}" for i in range(1, 16)]
    counts = tmp_path / "counts.csv"
    with counts.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", *genes])
        for j, sample in enumerate(samples):
            w.writerow([sample, *[100 + i + j % 7 for i in range(len(genes))]])
    group = tmp_path / "group.csv"
    with group.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group"])
        for j, sample in enumerate(samples):
            w.writerow([sample, "treated" if j % 2 else "control"])
    report = profile_contract_inputs(contract, {"counts": counts, "group": group})
    assert report["status"] == "adaptable", report
    assert len(report["inputs"]["counts"]["sample_names"]) == n_samples
    result = prepare_input_adaptation(
        contract, {"counts": counts, "group": group}, tmp_path / "norm"
    )
    assert result["status"] == "adapted", result
    by_key = {rec["input"]: rec for rec in result["records"]}
    header, rows = read_table(by_key["counts"]["output"])
    assert len(header) == n_samples + 1
    assert header[:3] == ["gene", samples[0], samples[1]]
    assert len(rows) == len(genes)
    # group already conformed and was not rewritten; all 250 samples kept.
    assert len(read_table(group)[1]) == n_samples
