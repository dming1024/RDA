"""Local command-line client for the R-Discovery Agent.

Runs the same orchestration as the HTTP API in-process (no server needed):

    cd backend
    .venv/bin/python -m app.cli --project demo

Interactive commands:
    /help  /exit  /projects  /use <id|name>  /new <name> [data_root]
    /files  /context  /artifacts  /tasks
    /attach <key>=<path>  /clear-attach
    /confirm  /cancel
Anything else is sent as a user message to the project-level agent.

One-shot mode (for scripts):
    python -m app.cli --project demo --message "比较 treated 和 control 做差异分析"
    python -m app.cli --project demo --action confirm
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401  register all tables
from app.agent.llm import get_llm_provider
from app.agent.memory import list_project_context
from app.agent.project_chat import ProjectChatResult, handle_project_chat
from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.db.base import Base, SessionLocal, engine
from app.db.models import Artifact, Project, Task
from app.execution.discovery import discover_project_files
from app.execution.paths import PathNotAllowedError, combined_roots
from app.skills.contract import SkillContractError

HELP_TEXT = """可用命令：
  /help                         显示帮助
  /exit, /quit, Ctrl-D          退出
  /projects                     列出项目
  /use <项目名或ID>             切换当前项目
  /new <项目名> [数据目录]      新建项目并切换
  /files                        列出项目数据文件
  /context                      显示项目上下文记忆
  /artifacts                    列出项目产物
  /tasks                        列出项目任务
  /attach <key>=<path>          为下一条消息附加输入文件（多条可重复）
  /clear-attach                 清空待发送附件
  /confirm                      确认待执行方案
  /cancel                       取消待执行方案
  其他任意文本                  作为需求发送给 Agent（缺参数会追问，齐全后等待确认）
"""


def _init_db(settings: Settings) -> None:
    if settings.env != "test":
        setup_logging(settings.log_level, os.path.join(settings.data_dir, "logs"))
    os.makedirs(settings.data_dir, exist_ok=True)
    Base.metadata.create_all(engine)


def _find_project(db: Session, key: str) -> Project | None:
    project = db.get(Project, key)
    if project is not None:
        return project
    rows = list(db.execute(select(Project).where(Project.name == key)).scalars())
    if len(rows) == 1:
        return rows[0]
    if len(rows) > 1:
        exact = [p for p in rows if p.id == key]
        return exact[0] if exact else rows[-1]
    return None


def _create_project(db: Session, name: str, data_root: str | None) -> Project:
    project = Project(name=name, description=None, data_root=data_root)
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def _print_projects(db: Session, current_id: str | None = None) -> None:
    projects = list(db.execute(select(Project).order_by(Project.created_at)).scalars())
    if not projects:
        print("（尚无项目）")
        return
    for p in projects:
        mark = "*" if p.id == current_id else " "
        root = p.data_root or "(未设置，将在对话中确认)"
        print(f"{mark} {p.id}  {p.name}  data_root={root}")


def _print_files(db: Session, project: Project, settings: Settings) -> None:
    if not project.data_root:
        print("（尚未确认数据存储路径；请在对话中提供数据所在目录的绝对路径）")
        return
    resolved_root = Path(project.data_root).expanduser().resolve()
    if not resolved_root.is_dir():
        print(f"（数据存储路径不存在或不是目录: {resolved_root}；请在对话中重新提供）")
        return
    roots = combined_roots(project.data_root, settings.allowed_root_list())
    files = discover_project_files(db, project, roots)
    if not files:
        print(
            "（目录存在但未发现数据文件；支持 .csv/.tsv/.txt/.gmt/.rds/.h5ad/.xlsx，"
            "最多向下扫描 3 层，请确认 counts/group 文件在 data_root 内）"
        )
        return
    for f in files:
        cols = ",".join(f["columns"][:6])
        extra = f" cols=[{cols}]" if cols else ""
        print(f"  [{f['role']}] {f['path']} ({f['size_bytes']} bytes, {f['file_format']}){extra}")


def _print_context(db: Session, project: Project) -> None:
    rows = list_project_context(db, project.id)
    if not rows:
        print("（尚无上下文记忆）")
        return
    for row in rows:
        value = (row.value_json or {}).get("value")
        print(
            f"  {row.field_key} = {value!r}  status={row.status}  source={row.source}  v{row.version}"
        )


def _print_artifacts(db: Session, project: Project) -> None:
    rows = list(
        db.execute(
            select(Artifact)
            .join(Task, Task.id == Artifact.task_id)
            .where(Task.project_id == project.id)
            .order_by(Artifact.created_at)
        ).scalars()
    )
    if not rows:
        print("（尚无产物）")
        return
    for a in rows:
        meta = a.meta_json or {}
        print(f"  [{a.kind}] {meta.get('artifact', '?')} {a.path} ({a.size_bytes} bytes)")


def _print_tasks(db: Session, project: Project) -> None:
    rows = list(
        db.execute(select(Task).where(Task.project_id == project.id).order_by(Task.created_at)).scalars()
    )
    if not rows:
        print("（尚无任务）")
        return
    for t in rows:
        print(f"  {t.id}  state={t.state}  skill={t.analysis_type}  {t.title}")


def _print_result(result: ProjectChatResult) -> None:
    print(f"\n[{result.assistant.message_type}] {result.assistant.content}")
    if result.proposal:
        p = result.proposal
        print(f"\n待确认方案：技能={p.get('skill')}")
        print(f"  输入: {p.get('inputs')}")
        print(f"  参数: {p.get('params')}")
        if p.get("defaults_applied"):
            print(f"  默认值: {p.get('defaults_applied')}")
        print("输入 /confirm（或“确认”）执行；/cancel 取消。")
    if result.artifacts:
        print("\n本次产物：")
        for a in result.artifacts:
            print(f"  [{a.get('kind')}] {a.get('artifact')}  {a.get('path')}")
    if result.execution:
        status = "成功" if result.execution.get("ok") else "失败"
        print(f"执行结果：{status} (exit_code={result.execution.get('exit_code')})")
    if result.degraded:
        print(f"[降级提示] {result.note or '未配置 LLM，使用确定性规则模式'}")
    print(
        f"[状态: {result.state} | intent: {result.intent} | skill: {result.skill} | task: {result.task_id}]"
    )


def _send(
    db: Session,
    project: Project,
    settings: Settings,
    *,
    content: str | None,
    action: str,
    attachments: dict[str, str],
    skill: str | None,
) -> ProjectChatResult:
    llm = get_llm_provider(settings)
    try:
        return handle_project_chat(
            db,
            project,
            content=content,
            action=action,
            attachments=attachments,
            explicit_skill=skill,
            settings=settings,
            llm=llm,
        )
    except PathNotAllowedError as exc:
        db.rollback()
        print(f"路径未被允许：{exc}", file=sys.stderr)
        raise SystemExit(2)
    except (ValueError, SkillContractError) as exc:
        db.rollback()
        print(f"请求无效：{exc}", file=sys.stderr)
        raise SystemExit(2)


def _parse_attachments(items: Sequence[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"附件格式应为 key=path，收到: {item!r}")
        key, path = item.split("=", 1)
        out[key.strip()] = path.strip()
    return out


def _configure_stdio() -> None:
    """Make interactive CLI resilient to malformed terminal/paste bytes."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def run_repl(
    db: Session,
    project: Project | None,
    settings: Settings,
    *,
    initial_content: str | None = None,
) -> int:
    pending_attachments: dict[str, str] = {}
    if initial_content is None:
        print("R-Discovery Agent 命令行模式。输入 /help 查看命令。")
    first = True
    while True:
        try:
            if first and initial_content is not None:
                line = initial_content
                first = False
                print(f"你> {line}")
            else:
                if project is not None:
                    prompt = f"你[{project.name}]> "
                else:
                    prompt = "你> "
                line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        except UnicodeDecodeError:
            print("（输入包含无效的 UTF-8 字节，请重新输入）")
            continue
        line = line.strip()
        if not line:
            continue
        first = False
        if line in ("/exit", "/quit", "exit", "quit"):
            return 0
        if line == "/help":
            print(HELP_TEXT)
            continue
        if line == "/projects":
            _print_projects(db, project.id if project else None)
            continue
        if line.startswith("/use "):
            key = line[5:].strip()
            found = _find_project(db, key)
            if found is None:
                print(f"未找到项目: {key}")
            else:
                project = found
                print(f"已切换到项目: {project.name} ({project.id})")
            continue
        if line.startswith("/new"):
            parts = line.split()
            if len(parts) < 2:
                print("用法: /new <项目名> [数据目录]")
                continue
            data_root = parts[2] if len(parts) >= 3 else None
            project = _create_project(db, parts[1], data_root)
            print(f"已创建并切换到项目: {project.name} ({project.id})")
            continue
        if line.startswith("/attach "):
            item = line[8:].strip()
            if "=" not in item:
                print("用法: /attach <key>=<path>")
                continue
            key, path = item.split("=", 1)
            pending_attachments[key.strip()] = path.strip()
            print(f"已附加: {key.strip()} = {path.strip()}")
            continue
        if line == "/clear-attach":
            pending_attachments.clear()
            print("已清空待发送附件")
            continue

        if project is None:
            print("请先创建或选择项目：/new <项目名> [数据目录] 或 /use <项目名或ID>")
            continue

        if line == "/files":
            _print_files(db, project, settings)
            continue
        if line == "/context":
            _print_context(db, project)
            continue
        if line == "/artifacts":
            _print_artifacts(db, project)
            continue
        if line == "/tasks":
            _print_tasks(db, project)
            continue

        action = "message"
        content: str | None = line
        if line == "/confirm":
            action, content = "confirm", None
        elif line == "/cancel":
            action, content = "cancel", None
        attachments = pending_attachments if action == "message" else {}
        try:
            result = _send(
                db,
                project,
                settings,
                content=content,
                action=action,
                attachments=dict(attachments),
                skill=None,
            )
        except SystemExit:
            # Invalid input in interactive mode should not terminate the REPL.
            print("（本次输入未被接受，请修正后重试；可用 /clear-attach 清除附件）")
            continue
        if action == "message":
            pending_attachments.clear()
        _print_result(result)


def main(argv: Sequence[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="rda", description="R-Discovery Agent local command-line client"
    )
    parser.add_argument("--project", help="项目名或 ID（不存在时自动创建，数据目录在对话中确认）")
    parser.add_argument(
        "--data-root",
        help="已弃用：数据路径改为在多轮对话中确认，此参数会被忽略",
    )
    parser.add_argument("--list-projects", action="store_true", help="列出项目后退出")
    parser.add_argument("--message", help="单次发送的消息（非交互模式）")
    parser.add_argument(
        "--action",
        choices=("message", "confirm", "cancel"),
        default="message",
        help="配合 --message/--action 使用；默认 message",
    )
    parser.add_argument(
        "--attach",
        action="append",
        default=[],
        metavar="KEY=PATH",
        help="附加输入文件（可重复），用于单次发送",
    )
    parser.add_argument("--skill", help="显式指定技能名")
    args = parser.parse_args(argv)

    settings = get_settings()
    _init_db(settings)
    db = SessionLocal()
    try:
        if args.list_projects:
            _print_projects(db)
            return 0

        project: Project | None = None
        if args.project:
            project = _find_project(db, args.project)
            if project is None:
                if args.data_root:
                    print(
                        "提示：--data-root 已弃用并被忽略；数据存储路径会在对话中确认。",
                        file=sys.stderr,
                    )
                project = _create_project(db, args.project, None)
                print(f"已创建项目: {project.name} ({project.id})")

        if args.message is not None or args.action != "message":
            if project is None:
                print("非交互模式需要 --project <项目名或ID>", file=sys.stderr)
                return 2
            content = args.message
            if args.action == "message" and content is None:
                print("请提供 --message 或 --action confirm/cancel", file=sys.stderr)
                return 2
            result = _send(
                db,
                project,
                settings,
                content=content,
                action=args.action,
                attachments=_parse_attachments(args.attach),
                skill=args.skill,
            )
            _print_result(result)
            return 0

        return run_repl(db, project, settings, initial_content=None)
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
