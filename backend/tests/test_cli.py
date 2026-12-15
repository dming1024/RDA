import csv
import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = BACKEND_DIR / "skills"


def _write_fixtures(data_dir: Path) -> tuple[Path, Path]:
    data_dir.mkdir(parents=True, exist_ok=True)
    samples = ["S1", "S2", "S3", "S4", "S5", "S6"]
    counts = data_dir / "counts.csv"
    with counts.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["gene", *samples])
        for i in range(1, 31):
            row = [int(40 + (i * 13) % 40)] * len(samples)
            if i == 1:
                row[3:] = [v * 6 for v in row[3:]]
            w.writerow([f"g{i:02d}", *row])
    group = data_dir / "group.csv"
    with group.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sample", "group"])
        for s in samples:
            w.writerow([s, "treated" if s in {"S4", "S5", "S6"} else "control"])
    return counts, group


def _env(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "RDA_ENV": "test",
            "RDA_DATA_DIR": str(tmp_path / "rda_data"),
            "RDA_DATABASE_URL": f"sqlite:///{tmp_path}/rda.db",
            "RDA_ALLOWED_DATA_ROOTS": str(tmp_path),
            "RDA_SKILLS_DIR": str(SKILLS_DIR),
            "RDA_LLM_PROVIDER": "disabled",
        }
    )
    return env


def _run_cli(tmp_path: Path, args: list[str], stdin: str | None = None):
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args],
        cwd=BACKEND_DIR,
        env=_env(tmp_path),
        input=stdin,
        text=True,
        capture_output=True,
        timeout=120,
    )


def test_cli_one_shot_propose_confirm_execute(tmp_path):
    data_dir = tmp_path / "inputs"
    counts, group = _write_fixtures(data_dir)

    created = _run_cli(
        tmp_path,
        ["--project", "cli_demo", "--data-root", str(data_dir)],
        stdin="",
    )
    # Creating with no --message enters REPL; EOF exits cleanly.
    assert created.returncode == 0, created.stderr

    proposed = _run_cli(
        tmp_path,
        [
            "--project",
            "cli_demo",
            "--message",
            "比较 treated 和 control 做差异分析，用 edger",
            "--attach",
            f"counts={counts}",
            "--attach",
            f"group={group}",
        ],
    )
    assert proposed.returncode == 0, proposed.stderr
    assert "待确认方案" in proposed.stdout
    assert "awaiting_execution_approval" in proposed.stdout

    confirmed = _run_cli(tmp_path, ["--project", "cli_demo", "--action", "confirm"])
    assert confirmed.returncode == 0, confirmed.stderr
    assert "本次产物" in confirmed.stdout
    assert "状态: completed" in confirmed.stdout
    assert "de_result" in confirmed.stdout


def test_cli_interactive_commands(tmp_path):
    data_dir = tmp_path / "inputs"
    _write_fixtures(data_dir)
    proc = _run_cli(
        tmp_path,
        [],
        stdin=f"/new p1 {data_dir}\n/files\n/projects\n/help\n/exit\n",
    )
    assert proc.returncode == 0, proc.stderr
    assert "已创建并切换到项目" in proc.stdout
    assert "counts.csv" in proc.stdout
    assert "可用命令" in proc.stdout
