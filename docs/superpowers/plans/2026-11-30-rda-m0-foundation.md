# RDA M0 Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 搭建 RDA 可运行的工程地基（FastAPI 后端 + React/Vite 前端 + 完整数据契约 + R 运行时镜像），并跑通一条真实 DB+HTTP 的薄垂直切片。

**Architecture:** 单仓库 monorepo。后端 FastAPI + SQLAlchemy 2.0（同步）+ SQLite（WAL），按 `core`/`db`/`api` 分层；前端 Vite+React+TS 三栏骨架，经 vite 代理调后端；R 运行时用固定 base 镜像构建并记录镜像 Id。M0 只做骨架与薄切片最小实现，不含 Agent/技能/执行逻辑。

**Tech Stack:** Python 3.13, FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2.0, SQLite, pytest, httpx; Node 22, React 18, Vite 5, TypeScript; Docker (rocker/r-ver).

**设计依据:** `docs/superpowers/specs/2026-11-30-rda-m0-foundation-design.md`

---

## 文件结构

```text
RDA/
├── backend/
│   ├── pyproject.toml
│   ├── .python-version
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── core/{__init__,config,logging}.py
│   │   ├── db/{__init__,base,enums,models}.py
│   │   └── api/{__init__.py, v1/{__init__,router,health,schemas,projects,tasks,messages,context}.py}
│   └── tests/{conftest,test_health,test_settings,test_logging,test_models,test_projects,test_tasks,test_messages,test_context,test_vertical_slice}.py
├── frontend/{package.json,tsconfig.json,tsconfig.node.json,vite.config.ts,index.html,src/{main.tsx,App.tsx,App.css,lib/api.ts}}
├── runtime/{Dockerfile,IMAGE.digest}
├── docker-compose.yml
├── .env.example
├── README.md
└── data/.gitkeep
```

---

## Task 1: 后端脚手架 + 健康检查（TDD 起点）

**Files:**
- Create: `backend/pyproject.toml`, `backend/.python-version`
- Create: `backend/app/__init__.py`, `backend/app/core/__init__.py`, `backend/app/db/__init__.py`, `backend/app/api/__init__.py`, `backend/app/api/v1/__init__.py`
- Create: `backend/app/core/config.py`, `backend/app/main.py`, `backend/app/api/v1/health.py`, `backend/app/api/v1/router.py`
- Create: `backend/tests/conftest.py`, `backend/tests/test_health.py`

- [ ] **Step 1: 写脚手架文件**

`backend/pyproject.toml`:
```toml
[project]
name = "rda-backend"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "fastapi>=0.110",
    "uvicorn[standard]>=0.29",
    "pydantic>=2.6",
    "pydantic-settings>=2.2",
    "sqlalchemy>=2.0",
]

[dependency-groups]
dev = [
    "pytest>=8",
    "httpx>=0.27",
]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
```

`backend/.python-version`:
```text
3.13
```

`backend/app/__init__.py`、`backend/app/core/__init__.py`、`backend/app/db/__init__.py`、`backend/app/api/__init__.py`、`backend/app/api/v1/__init__.py`：均建为空文件。

`backend/app/core/config.py`:
```python
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RDA_", env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str = "sqlite:///./data/rda.db"
    data_dir: str = "./data"
    allowed_data_roots: str = ""  # 冒号分隔；默认空 = 拒绝全部
    llm_provider: str = "disabled"  # ollama | openai | disabled
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    @property
    def allowed_roots(self) -> list[str]:
        return [p for p in self.allowed_data_roots.split(":") if p]


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

`backend/app/api/v1/health.py`:
```python
from fastapi import APIRouter

from app.core.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    s = get_settings()
    return {"status": "ok", "db": "ok", "version": "0.1.0", "env": s.env}
```

`backend/app/api/v1/router.py`:
```python
from fastapi import APIRouter

from app.api.v1 import health

api_router = APIRouter()
api_router.include_router(health.router)
```

`backend/app/main.py`:
```python
from fastapi import FastAPI

from app.api.v1.router import api_router

app = FastAPI(title="R-Discovery Agent", version="0.1.0")
app.include_router(api_router, prefix="/api/v1")
```

`backend/tests/conftest.py`:
```python
import os

os.environ.setdefault("RDA_ENV", "test")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
```

`backend/tests/test_health.py`:
```python
def test_health_ok(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    assert body["env"] == "test"
```

- [ ] **Step 2: 安装依赖**

Run: `cd backend && uv sync`
Expected: 创建 `.venv/`，安装 fastapi/uvicorn/sqlalchemy 等，无报错。

- [ ] **Step 3: 运行测试，确认通过**

Run: `cd backend && uv run pytest tests/test_health.py -v`
Expected: `test_health_ok PASSED`，1 passed。

- [ ] **Step 4: 提交**

```bash
git add backend/pyproject.toml backend/.python-version backend/app backend/tests
git commit -m "feat(backend): scaffold FastAPI app with health endpoint"
```

---

## Task 2: 设置与默认策略（默认拒绝数据根）

**Files:**
- Create: `backend/tests/test_settings.py`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_settings.py`:
```python
from app.core.config import Settings


def test_allowed_roots_default_empty():
    s = Settings()
    assert s.allowed_root_list() == []


def test_allowed_roots_from_colon(monkeypatch):
    monkeypatch.setenv("RDA_ALLOWED_DATA_ROOTS", "/home/user/data:/mnt/data")
    s = Settings()
    assert s.allowed_root_list() == ["/home/user/data", "/mnt/data"]


def test_llm_defaults_disabled():
    s = Settings()
    assert s.llm_provider == "disabled"


def test_api_defaults_localhost():
    s = Settings()
    assert s.api_host == "127.0.0.1"
```

> 注：测试引用 `allowed_root_list()`；Task 1 的 `Settings` 用 property 名 `allowed_roots`。本任务把方法统一为 `allowed_root_list()` 以与测试一致。

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend && uv run pytest tests/test_settings.py -v`
Expected: FAIL —— `AttributeError: 'Settings' object has no attribute 'allowed_root_list'`。

- [ ] **Step 3: 修改 config.py，提供 `allowed_root_list()`**

编辑 `backend/app/core/config.py`，将 `allowed_roots` 属性替换为方法：
```python
    def allowed_root_list(self) -> list[str]:
        return [p for p in self.allowed_data_roots.split(":") if p]
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend && uv run pytest tests/test_settings.py -v`
Expected: 4 passed。

- [ ] **Step 5: 提交**

```bash
git add backend/app/core/config.py backend/tests/test_settings.py
git commit -m "feat(backend): settings with default-deny data roots"
```

---

## Task 3: 日志脱敏（TDD）

**Files:**
- Create: `backend/app/core/logging.py`
- Create: `backend/tests/test_logging.py`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_logging.py`:
```python
from app.core.logging import redact


def test_redacts_sk_token():
    assert "sk-" not in redact("token=sk-abc123456789")


def test_redacts_api_key():
    out = redact("api_key=supersecret")
    assert "supersecret" not in out
    assert "[REDACTED]" in out


def test_leaves_normal_text():
    assert redact("inspecting counts.csv") == "inspecting counts.csv"
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend && uv run pytest tests/test_logging.py -v`
Expected: FAIL —— `ModuleNotFoundError` / `ImportError`。

- [ ] **Step 3: 实现 logging.py**

`backend/app/core/logging.py`:
```python
import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SK = re.compile(r"sk-[A-Za-z0-9_\-]{6,}")
_APIKEY = re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)\S+")
_AUTH = re.compile(r"(?i)(authorization\s*[=:]\s*)\S+")


def redact(text: str) -> str:
    text = _SK.sub("[REDACTED]", text)
    text = _APIKEY.sub(r"\1[REDACTED]", text)
    text = _AUTH.sub(r"\1[REDACTED]", text)
    return text


def setup_logging(level: str = "INFO", log_dir: str = "data/logs") -> None:
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    root = logging.getLogger("rda")
    root.setLevel(level.upper())
    if root.handlers:
        return
    fh = RotatingFileHandler(
        Path(log_dir) / "rda.log", maxBytes=10 * 1024 * 1024, backupCount=5
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend && uv run pytest tests/test_logging.py -v`
Expected: 3 passed。

- [ ] **Step 5: 提交**

```bash
git add backend/app/core/logging.py backend/tests/test_logging.py
git commit -m "feat(backend): logging with secret redaction"
```

---

## Task 4: 数据契约——enums + 14 张表（TDD）

**Files:**
- Create: `backend/app/db/enums.py`
- Create: `backend/app/db/base.py`
- Create: `backend/app/db/models.py`
- Create: `backend/tests/test_models.py`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_models.py`:
```python
from sqlalchemy import create_engine, inspect

import app.db.models  # noqa: F401  注册所有表
from app.db.base import Base

EXPECTED_TABLES = {
    "projects", "project_files", "tasks", "conversation_messages",
    "scientific_contexts", "context_revisions", "data_inspections", "skills",
    "analysis_plans", "approval_records", "executions", "execution_logs",
    "artifacts", "provenance_records",
}


def test_all_tables_created():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    names = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES.issubset(names)


def test_scientific_context_contract_columns():
    cols = {c.name for c in Base.metadata.tables["scientific_contexts"].columns}
    assert {
        "value_json", "status", "source", "evidence_text",
        "is_required", "invalidates_dependents", "version",
    } <= cols


def test_approval_binding_columns():
    cols = {c.name for c in Base.metadata.tables["approval_records"].columns}
    assert {
        "plan_version", "script_hash", "input_hashes_json",
        "image_digest", "decision",
    } <= cols


def test_artifact_inference_type():
    cols = {c.name for c in Base.metadata.tables["artifacts"].columns}
    assert "inference_type" in cols
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend && uv run pytest tests/test_models.py -v`
Expected: FAIL —— `ModuleNotFoundError: app.db.models`。

- [ ] **Step 3: 实现 enums.py**

`backend/app/db/enums.py`:
```python
TASK_STATES = (
    "created", "understanding", "data_discovery", "interview",
    "context_validation", "planning", "awaiting_plan_approval",
    "plan_approved", "script_preparation", "awaiting_execution_approval",
    "executing", "validating_results", "completed", "failed", "blocked",
    "cancelled",
)
CONTEXT_STATUSES = ("file_verified", "user_confirmed", "agent_inferred", "missing")
MESSAGE_ROLES = ("user", "agent", "tool", "system")
MESSAGE_TYPES = ("text", "question", "approval_request", "progress", "error", "result")
INSPECTION_STATUSES = ("ok", "warn", "blocked")
PLAN_STATUSES = ("draft", "current", "superseded", "invalidated")
INFERENCE_TYPES = ("confirmatory", "exploratory")
APPROVAL_TYPES = ("plan", "execution")
DECISIONS = ("approved", "rejected")
EXECUTION_STATUSES = ("prepared", "running", "succeeded", "failed", "cancelled")
ARTIFACT_KINDS = ("table", "figure", "report", "log", "other")
SKILL_STATUSES = ("draft", "validated", "registered")


def sql_in(values: tuple[str, ...]) -> str:
    """Render a SQL IN (...) literal for CheckConstraint."""
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"
```

- [ ] **Step 4: 实现 base.py**

`backend/app/db/base.py`:
```python
from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False} if url.startswith("sqlite") else {},
    )
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _pragma(dbapi_conn, _record):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    return engine


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

- [ ] **Step 5: 实现 models.py**

`backend/app/db/models.py`:
```python
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String,
    Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import enums
from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    data_root: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
    tasks: Mapped[list["Task"]] = relationship(back_populates="project")


class ProjectFile(Base):
    __tablename__ = "project_files"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    path: Mapped[str] = mapped_column(String, nullable=False)
    rel_path: Mapped[str] = mapped_column(String, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String)
    file_format: Mapped[str | None] = mapped_column(String)
    role: Mapped[str] = mapped_column(String, default="input")
    read_only: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    analysis_type: Mapped[str | None] = mapped_column(String)
    state: Mapped[str] = mapped_column(String, default="created")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
    __table_args__ = (
        CheckConstraint(f"state IN {enums.sql_in(enums.TASK_STATES)}", name="ck_task_state"),
    )
    project: Mapped["Project"] = relationship(back_populates="tasks")


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    role: Mapped[str] = mapped_column(String, default="user")
    message_type: Mapped[str] = mapped_column(String, default="text")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (
        CheckConstraint(f"role IN {enums.sql_in(enums.MESSAGE_ROLES)}", name="ck_msg_role"),
    )


class ScientificContext(Base):
    __tablename__ = "scientific_contexts"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    field_key: Mapped[str] = mapped_column(String, nullable=False)
    value_json: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String, default="missing")
    source: Mapped[str | None] = mapped_column(String)
    evidence_text: Mapped[str | None] = mapped_column(Text)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False)
    invalidates_dependents: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
    __table_args__ = (
        UniqueConstraint("task_id", "field_key", name="uq_ctx_task_field"),
        CheckConstraint(
            f"status IN {enums.sql_in(enums.CONTEXT_STATUSES)}", name="ck_ctx_status"
        ),
    )


class ContextRevision(Base):
    __tablename__ = "context_revisions"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    field_key: Mapped[str] = mapped_column(String, nullable=False)
    prev_value_json: Mapped[dict | None] = mapped_column(JSON)
    new_value_json: Mapped[dict | None] = mapped_column(JSON)
    prev_status: Mapped[str | None] = mapped_column(String)
    new_status: Mapped[str | None] = mapped_column(String)
    source: Mapped[str | None] = mapped_column(String)
    evidence_text: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class DataInspection(Base):
    __tablename__ = "data_inspections"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    file_id: Mapped[str | None] = mapped_column(ForeignKey("project_files.id"))
    inspector: Mapped[str] = mapped_column(String, nullable=False)
    input_sha256: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="ok")
    report_json: Mapped[dict | None] = mapped_column(JSON)
    missing_fields_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (
        CheckConstraint(
            f"status IN {enums.sql_in(enums.INSPECTION_STATUSES)}", name="ck_insp_status"
        ),
    )


class Skill(Base):
    __tablename__ = "skills"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[str] = mapped_column(String, default="0.0.1")
    category: Mapped[str | None] = mapped_column(String)
    path: Mapped[str | None] = mapped_column(String)
    description: Mapped[str | None] = mapped_column(Text)
    knowledge_only: Mapped[bool] = mapped_column(Boolean, default=True)
    inputs_schema_json: Mapped[dict | None] = mapped_column(JSON)
    outputs_contract_json: Mapped[dict | None] = mapped_column(JSON)
    execution_status: Mapped[str] = mapped_column(String, default="draft")
    metadata_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
    __table_args__ = (
        CheckConstraint(
            f"execution_status IN {enums.sql_in(enums.SKILL_STATUSES)}", name="ck_skill_status"
        ),
    )


class AnalysisPlan(Base):
    __tablename__ = "analysis_plans"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String, default="draft")
    objective: Mapped[str | None] = mapped_column(Text)
    input_refs_json: Mapped[dict | None] = mapped_column(JSON)
    design_json: Mapped[dict | None] = mapped_column(JSON)
    assumptions_json: Mapped[dict | None] = mapped_column(JSON)
    methods_json: Mapped[dict | None] = mapped_column(JSON)
    selected_skills_json: Mapped[dict | None] = mapped_column(JSON)
    software_versions_json: Mapped[dict | None] = mapped_column(JSON)
    qc_json: Mapped[dict | None] = mapped_column(JSON)
    expected_outputs_json: Mapped[dict | None] = mapped_column(JSON)
    limitations_json: Mapped[dict | None] = mapped_column(JSON)
    validation_criteria_json: Mapped[dict | None] = mapped_column(JSON)
    inference_type: Mapped[str] = mapped_column(String, default="confirmatory")
    plan_hash: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (
        CheckConstraint(f"status IN {enums.sql_in(enums.PLAN_STATUSES)}", name="ck_plan_status"),
        CheckConstraint(
            f"inference_type IN {enums.sql_in(enums.INFERENCE_TYPES)}",
            name="ck_plan_inference",
        ),
    )


class ApprovalRecord(Base):
    __tablename__ = "approval_records"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_plans.id"))
    approval_type: Mapped[str] = mapped_column(String, nullable=False)
    plan_version: Mapped[int | None] = mapped_column(Integer)
    script_hash: Mapped[str | None] = mapped_column(String)
    input_hashes_json: Mapped[dict | None] = mapped_column(JSON)
    image_ref: Mapped[str | None] = mapped_column(String)
    image_digest: Mapped[str | None] = mapped_column(String)
    approved_by: Mapped[str | None] = mapped_column(String)
    decision: Mapped[str] = mapped_column(String, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (
        CheckConstraint(
            f"approval_type IN {enums.sql_in(enums.APPROVAL_TYPES)}", name="ck_appr_type"
        ),
        CheckConstraint(f"decision IN {enums.sql_in(enums.DECISIONS)}", name="ck_appr_decision"),
    )


class Execution(Base):
    __tablename__ = "executions"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    plan_id: Mapped[str] = mapped_column(ForeignKey("analysis_plans.id"), nullable=False)
    approval_id: Mapped[str] = mapped_column(ForeignKey("approval_records.id"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String, default="prepared")
    image_ref: Mapped[str | None] = mapped_column(String)
    image_digest: Mapped[str | None] = mapped_column(String)
    script_hash: Mapped[str | None] = mapped_column(String)
    input_hashes_json: Mapped[dict | None] = mapped_column(JSON)
    params_json: Mapped[dict | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime)
    exit_code: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (
        CheckConstraint(
            f"status IN {enums.sql_in(enums.EXECUTION_STATUSES)}", name="ck_exec_status"
        ),
    )


class ExecutionLog(Base):
    __tablename__ = "execution_logs"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    execution_id: Mapped[str] = mapped_column(ForeignKey("executions.id"), nullable=False)
    stream: Mapped[str] = mapped_column(String, default="system")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Artifact(Base):
    __tablename__ = "artifacts"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    execution_id: Mapped[str | None] = mapped_column(ForeignKey("executions.id"))
    kind: Mapped[str] = mapped_column(String, nullable=False)
    path: Mapped[str] = mapped_column(String, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    inference_type: Mapped[str | None] = mapped_column(String)
    meta_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (
        CheckConstraint(f"kind IN {enums.sql_in(enums.ARTIFACT_KINDS)}", name="ck_art_kind"),
        CheckConstraint(
            "inference_type IS NULL OR inference_type IN "
            f"{enums.sql_in(enums.INFERENCE_TYPES)}",
            name="ck_art_inference",
        ),
    )


class ProvenanceRecord(Base):
    __tablename__ = "provenance_records"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    execution_id: Mapped[str | None] = mapped_column(ForeignKey("executions.id"))
    record_type: Mapped[str] = mapped_column(String, nullable=False)
    payload_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `cd backend && uv run pytest tests/test_models.py -v`
Expected: 4 passed。

- [ ] **Step 7: 提交**

```bash
git add backend/app/db backend/tests/test_models.py
git commit -m "feat(db): full data contract (enums + 14 tables)"
```

---

## Task 5: 用真实 DB 覆盖 get_db + health 查库（TDD）

**Files:**
- Modify: `backend/app/api/v1/health.py`
- Modify: `backend/tests/conftest.py`
- Modify: `backend/tests/test_health.py`

- [ ] **Step 1: 升级 conftest，提供基于内存库的 client**

替换 `backend/tests/conftest.py` 全文：
```python
import os

os.environ.setdefault("RDA_ENV", "test")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.db.models  # noqa: E402,F401
from app.db.base import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client():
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

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
```

- [ ] **Step 2: 写失败测试（健康检查真正查库）**

替换 `backend/tests/test_health.py` 全文：
```python
def test_health_ok(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["version"] == "0.1.0"
    assert body["env"] == "test"
```

- [ ] **Step 3: 运行测试，确认失败**

Run: `cd backend && uv run pytest tests/test_health.py -v`
Expected: FAIL —— `db` 断言约等于 `None`/缺失（当前 health 未查询数据库）。

- [ ] **Step 4: 修改 health.py 真正执行 `SELECT 1`**

替换 `backend/app/api/v1/health.py` 全文：
```python
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    try:
        db.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception:  # noqa: BLE001
        db_status = "error"
    return {"status": "ok", "db": db_status, "version": "0.1.0", "env": s.env}
```

- [ ] **Step 5: 运行测试，确认通过**

Run: `cd backend && uv run pytest tests/test_health.py -v`
Expected: 1 passed。

- [ ] **Step 6: 提交**

```bash
git add backend/app/api/v1/health.py backend/tests/conftest.py backend/tests/test_health.py
git commit -m "feat(health): verify DB connectivity, add in-memory test client"
```

---

## Task 6: 薄切片 API——Projects（TDD）

**Files:**
- Create: `backend/app/api/v1/schemas.py`
- Create: `backend/app/api/v1/projects.py`
- Modify: `backend/app/api/v1/router.py`
- Create: `backend/tests/test_projects.py`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_projects.py`:
```python
def test_create_and_get_project(client):
    resp = client.post("/api/v1/projects", json={"name": "GSE297974"})
    assert resp.status_code == 201
    pid = resp.json()["id"]

    got = client.get(f"/api/v1/projects/{pid}")
    assert got.status_code == 200
    assert got.json()["name"] == "GSE297974"


def test_list_projects(client):
    client.post("/api/v1/projects", json={"name": "A"})
    client.post("/api/v1/projects", json={"name": "B"})
    resp = client.get("/api/v1/projects")
    assert resp.status_code == 200
    assert {p["name"] for p in resp.json()} == {"A", "B"}


def test_get_missing_project_404(client):
    assert client.get("/api/v1/projects/nope").status_code == 404
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend && uv run pytest tests/test_projects.py -v`
Expected: FAIL —— 404/路由不存在。

- [ ] **Step 3: 实现 schemas.py 与 projects.py**

`backend/app/api/v1/schemas.py`:
```python
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ProjectCreate(BaseModel):
    name: str
    description: str | None = None
    data_root: str | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    description: str | None
    data_root: str | None
    created_at: datetime
```

`backend/app/api/v1/projects.py`:
```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import ProjectCreate, ProjectOut
from app.db.base import get_db
from app.db.models import Project

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    project = Project(
        name=payload.name,
        description=payload.description,
        data_root=payload.data_root,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    return list(db.execute(select(Project).order_by(Project.created_at)).scalars())


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="project not found")
    return project
```

更新 `backend/app/api/v1/router.py`：
```python
from fastapi import APIRouter

from app.api.v1 import health, projects

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(projects.router)
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend && uv run pytest tests/test_projects.py -v`
Expected: 3 passed。

- [ ] **Step 5: 提交**

```bash
git add backend/app/api/v1/schemas.py backend/app/api/v1/projects.py backend/app/api/v1/router.py backend/tests/test_projects.py
git commit -m "feat(api): minimal projects create/list/get"
```

---

## Task 7: 薄切片 API——Tasks（TDD）

**Files:**
- Modify: `backend/app/api/v1/schemas.py`
- Create: `backend/app/api/v1/tasks.py`
- Modify: `backend/app/api/v1/router.py`
- Create: `backend/tests/test_tasks.py`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_tasks.py`:
```python
def _make_project(client):
    return client.post("/api/v1/projects", json={"name": "P"}).json()["id"]


def test_create_task(client):
    pid = _make_project(client)
    resp = client.post("/api/v1/tasks", json={"project_id": pid, "title": "DE analysis"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["state"] == "created"
    assert body["project_id"] == pid


def test_get_task(client):
    pid = _make_project(client)
    tid = client.post("/api/v1/tasks", json={"project_id": pid, "title": "T"}).json()["id"]
    got = client.get(f"/api/v1/tasks/{tid}")
    assert got.status_code == 200
    assert got.json()["title"] == "T"


def test_task_bad_project_404(client):
    resp = client.post("/api/v1/tasks", json={"project_id": "missing", "title": "T"})
    assert resp.status_code == 404
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend && uv run pytest tests/test_tasks.py -v`
Expected: FAIL —— 路由不存在。

- [ ] **Step 3: 扩展 schemas.py（追加）**

在 `backend/app/api/v1/schemas.py` 末尾追加：
```python
class TaskCreate(BaseModel):
    project_id: str
    title: str
    analysis_type: str | None = None


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    project_id: str
    title: str
    analysis_type: str | None
    state: str
    created_at: datetime
```

- [ ] **Step 4: 实现 tasks.py**

`backend/app/api/v1/tasks.py`:
```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.v1.schemas import TaskCreate, TaskOut
from app.db.base import get_db
from app.db.models import Project, Task

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskOut, status_code=201)
def create_task(payload: TaskCreate, db: Session = Depends(get_db)):
    if db.get(Project, payload.project_id) is None:
        raise HTTPException(status_code=404, detail="project not found")
    task = Task(
        project_id=payload.project_id,
        title=payload.title,
        analysis_type=payload.analysis_type,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: str, db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    return task
```

更新 `backend/app/api/v1/router.py`：
```python
from fastapi import APIRouter

from app.api.v1 import health, projects, tasks

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(projects.router)
api_router.include_router(tasks.router)
```

- [ ] **Step 5: 运行测试，确认通过**

Run: `cd backend && uv run pytest tests/test_tasks.py -v`
Expected: 3 passed。

- [ ] **Step 6: 提交**

```bash
git add backend/app/api/v1/schemas.py backend/app/api/v1/tasks.py backend/app/api/v1/router.py backend/tests/test_tasks.py
git commit -m "feat(api): minimal tasks create/get"
```

---

## Task 8: 薄切片 API——Messages + Context（TDD）

**Files:**
- Modify: `backend/app/api/v1/schemas.py`
- Create: `backend/app/api/v1/messages.py`
- Create: `backend/app/api/v1/context.py`
- Modify: `backend/app/api/v1/router.py`
- Create: `backend/tests/test_messages.py`, `backend/tests/test_context.py`, `backend/tests/test_vertical_slice.py`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_messages.py`:
```python
def _task(client):
    pid = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    return client.post("/api/v1/tasks", json={"project_id": pid, "title": "T"}).json()["id"]


def test_post_and_list_message(client):
    tid = _task(client)
    resp = client.post(
        f"/api/v1/tasks/{tid}/messages",
        json={"content": "please analyze my RNA-seq data"},
    )
    assert resp.status_code == 201
    assert resp.json()["role"] == "user"
    assert resp.json()["message_type"] == "text"

    lst = client.get(f"/api/v1/tasks/{tid}/messages")
    assert lst.status_code == 200
    assert len(lst.json()) == 1


def test_message_bad_task_404(client):
    resp = client.post("/api/v1/tasks/nope/messages", json={"content": "x"})
    assert resp.status_code == 404
```

`backend/tests/test_context.py`:
```python
def test_context_empty_for_new_task(client):
    pid = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    tid = client.post("/api/v1/tasks", json={"project_id": pid, "title": "T"}).json()["id"]
    resp = client.get(f"/api/v1/tasks/{tid}/context")
    assert resp.status_code == 200
    assert resp.json() == []


def test_context_bad_task_404(client):
    assert client.get("/api/v1/tasks/nope/context").status_code == 404
```

`backend/tests/test_vertical_slice.py`:
```python
def test_end_to_end_slice(client):
    project = client.post("/api/v1/projects", json={"name": "GSE297974"}).json()
    task = client.post(
        "/api/v1/tasks", json={"project_id": project["id"], "title": "DE"}
    ).json()
    client.post(
        f"/api/v1/tasks/{task['id']}/messages",
        json={"content": "compare WTKO and KQKO"},
    )
    msgs = client.get(f"/api/v1/tasks/{task['id']}/messages").json()
    ctx = client.get(f"/api/v1/tasks/{task['id']}/context").json()
    assert len(msgs) == 1
    assert ctx == []
    assert client.get(f"/api/v1/tasks/{task['id']}").json()["state"] == "created"
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend && uv run pytest tests/test_messages.py tests/test_context.py tests/test_vertical_slice.py -v`
Expected: FAIL —— 路由不存在。

- [ ] **Step 3: 扩展 schemas.py（追加）**

在 `backend/app/api/v1/schemas.py` 末尾追加：
```python
class MessageCreate(BaseModel):
    content: str
    role: str = "user"
    message_type: str = "text"


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    task_id: str
    role: str
    message_type: str
    content: str
    created_at: datetime


class ContextItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    field_key: str
    value_json: dict | None
    status: str
    source: str | None
    evidence_text: str | None
    is_required: bool
    invalidates_dependents: bool
    version: int
```

- [ ] **Step 4: 实现 messages.py**

`backend/app/api/v1/messages.py`:
```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import MessageCreate, MessageOut
from app.db.base import get_db
from app.db.models import ConversationMessage, Task

router = APIRouter(prefix="/tasks", tags=["messages"])


@router.post("/{task_id}/messages", response_model=MessageOut, status_code=201)
def post_message(task_id: str, payload: MessageCreate, db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    msg = ConversationMessage(
        task_id=task_id,
        role=payload.role,
        message_type=payload.message_type,
        content=payload.content,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


@router.get("/{task_id}/messages", response_model=list[MessageOut])
def list_messages(task_id: str, db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    stmt = (
        select(ConversationMessage)
        .where(ConversationMessage.task_id == task_id)
        .order_by(ConversationMessage.created_at)
    )
    return list(db.execute(stmt).scalars())
```

- [ ] **Step 5: 实现 context.py**

`backend/app/api/v1/context.py`:
```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import ContextItemOut
from app.db.base import get_db
from app.db.models import ScientificContext, Task

router = APIRouter(prefix="/tasks", tags=["context"])


@router.get("/{task_id}/context", response_model=list[ContextItemOut])
def get_context(task_id: str, db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    stmt = select(ScientificContext).where(ScientificContext.task_id == task_id)
    return list(db.execute(stmt).scalars())
```

更新 `backend/app/api/v1/router.py`：
```python
from fastapi import APIRouter

from app.api.v1 import context, health, messages, projects, tasks

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(projects.router)
api_router.include_router(tasks.router)
api_router.include_router(messages.router)
api_router.include_router(context.router)
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `cd backend && uv run pytest tests/test_messages.py tests/test_context.py tests/test_vertical_slice.py -v`
Expected: 6 passed。

- [ ] **Step 7: 提交**

```bash
git add backend/app/api/v1 backend/tests/test_messages.py backend/tests/test_context.py backend/tests/test_vertical_slice.py
git commit -m "feat(api): messages + context + vertical slice"
```

---

## Task 9: 前端脚手架（三栏 + 健康灯 + 构建）

**Files:**
- Create: `frontend/package.json`, `frontend/index.html`, `frontend/tsconfig.json`, `frontend/tsconfig.node.json`, `frontend/vite.config.ts`
- Create: `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/App.css`, `frontend/src/lib/api.ts`

- [ ] **Step 1: 写 package.json 与配置**

`frontend/package.json`:
```json
{
  "name": "rda-frontend",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc && vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1"
  },
  "devDependencies": {
    "@types/react": "^18.3.3",
    "@types/react-dom": "^18.3.0",
    "@vitejs/plugin-react": "^4.3.1",
    "typescript": "^5.5.3",
    "vite": "^5.3.3"
  }
}
```

`frontend/index.html`:
```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>R-Discovery Agent</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

`frontend/tsconfig.json`:
```json
{
  "compilerOptions": {
    "target": "ES2020",
    "useDefineForClassFields": true,
    "lib": ["ES2020", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "resolveJsonModule": true,
    "isolatedModules": true,
    "noEmit": true,
    "jsx": "react-jsx",
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true
  },
  "include": ["src"],
  "references": [{ "path": "./tsconfig.node.json" }]
}
```

`frontend/tsconfig.node.json`:
```json
{
  "compilerOptions": {
    "composite": true,
    "skipLibCheck": true,
    "module": "ESNext",
    "moduleResolution": "bundler",
    "allowSyntheticDefaultImports": true
  },
  "include": ["vite.config.ts"]
}
```

`frontend/vite.config.ts`:
```ts
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
```

- [ ] **Step 2: 写 src 文件**

`frontend/src/lib/api.ts`:
```ts
export interface Health {
  status: string;
  db: string;
  version: string;
  env: string;
}

export async function getHealth(): Promise<Health> {
  const resp = await fetch("/api/v1/health");
  if (!resp.ok) {
    throw new Error(`health request failed: ${resp.status}`);
  }
  return (await resp.json()) as Health;
}
```

`frontend/src/App.tsx`:
```tsx
import { useEffect, useState } from "react";
import { getHealth, type Health } from "./lib/api";
import "./App.css";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getHealth().then(setHealth).catch((e) => setError(String(e)));
  }, []);

  return (
    <div className="workspace">
      <header className="topbar">
        <span className="brand">R-Discovery Agent</span>
        <span className={"dot " + (health ? "ok" : error ? "err" : "wait")} />
        <span className="status">
          {health
            ? `service online · db ${health.db} · v${health.version}`
            : error
              ? "service offline"
              : "connecting…"}
        </span>
      </header>
      <main className="panels">
        <aside className="panel left">
          <h3>Projects</h3>
          <p className="muted">No projects yet.</p>
          <h3>Skills</h3>
          <p className="muted">Not loaded (M2).</p>
        </aside>
        <section className="panel center">
          <h3>Conversation</h3>
          <p className="muted">
            Conversational agent activates in M3. This is the M0 shell.
          </p>
        </section>
        <aside className="panel right">
          <h3>Task Context</h3>
          <p className="muted">State: —</p>
          <p className="muted">Data inspection: not run.</p>
        </aside>
      </main>
    </div>
  );
}
```

`frontend/src/main.tsx`:
```tsx
import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
```

`frontend/src/App.css`:
```css
* { box-sizing: border-box; }
body { margin: 0; font-family: system-ui, sans-serif; color: #1a1a1a; }
.workspace { display: flex; flex-direction: column; height: 100vh; }
.topbar { display: flex; align-items: center; gap: 8px; padding: 10px 16px; border-bottom: 1px solid #e2e2e2; }
.brand { font-weight: 600; margin-right: auto; }
.dot { width: 10px; height: 10px; border-radius: 50%; background: #ccc; }
.dot.ok { background: #2a9d48; }
.dot.err { background: #c0392b; }
.dot.wait { background: #d9a400; }
.status { font-size: 13px; color: #555; }
.panels { display: grid; grid-template-columns: 240px 1fr 300px; flex: 1; min-height: 0; }
.panel { padding: 16px; border-right: 1px solid #eee; overflow: auto; }
.panel.right { border-right: none; border-left: 1px solid #eee; }
.muted { color: #888; font-size: 13px; }
```

- [ ] **Step 3: 安装并构建**

Run: `cd frontend && npm install && npm run build`
Expected: 生成 `frontend/dist/`，`tsc` 无类型错误，构建成功。

- [ ] **Step 4: 提交**

```bash
git add frontend/package.json frontend/package-lock.json frontend/index.html frontend/tsconfig.json frontend/tsconfig.node.json frontend/vite.config.ts frontend/src
git commit -m "feat(frontend): Vite+React three-panel shell with health indicator"
```

---

## Task 10: R 运行时镜像 + 记录镜像 Id

**Files:**
- Create: `runtime/Dockerfile`
- Create: `runtime/IMAGE.digest`（构建后写入）
- Create: `runtime/README.md`

- [ ] **Step 1: 写 Dockerfile**

`runtime/Dockerfile`:
```dockerfile
FROM rocker/r-ver:4.5.3

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && Rscript -e 'install.packages("renv", repos="https://cloud.r-project.org")'

WORKDIR /work
RUN useradd -m -u 1000 rda \
    && mkdir -p /work/inputs /work/outputs \
    && chown -R rda:rda /work

USER rda

# 执行约定：/work/inputs 只读挂载，/work/outputs 可写挂载
ENTRYPOINT ["Rscript"]
```

`runtime/README.md`:
```markdown
# RDA R Runtime

固定 base 镜像 `rocker/r-ver:4.5.3`（与宿主 R 4.5.3 一致）。M0 仅安装 `renv`，
**尚未锁定分析包**——`renv.lock` 将在 M1 随实际分析依赖生成。

构建并记录镜像 Id（可复现证据）：

```bash
docker build -t rda-runtime:0.1.0 runtime/
docker inspect --format '{{.Id}}' rda-runtime:0.1.0 > runtime/IMAGE.digest
```

> 诚实边界：未生成 `renv.lock` 前，**不得声称分析环境完全可复现**。
```

- [ ] **Step 2: 构建镜像**

Run: `cd /root/r_agent/RDA && docker build -t rda-runtime:0.1.0 runtime/`
Expected: 构建成功（需能拉取 `rocker/r-ver:4.5.3`；如网络受限，记录失败原因并在 README 标注，继续后续任务）。

- [ ] **Step 3: 记录镜像 Id**

Run: `docker inspect --format '{{.Id}}' rda-runtime:0.1.0 > runtime/IMAGE.digest && cat runtime/IMAGE.digest`
Expected: 输出 `sha256:...`。

- [ ] **Step 4: 提交**

```bash
git add runtime/Dockerfile runtime/README.md runtime/IMAGE.digest
git commit -m "feat(runtime): R runtime image + recorded image id"
```

---

## Task 11: Docker Compose + .env.example + README

**Files:**
- Create: `docker-compose.yml`
- Create: `.env.example`
- Create: `README.md`

- [ ] **Step 1: 写 docker-compose.yml**

`docker-compose.yml`:
```yaml
services:
  backend:
    build:
      context: ./backend
      dockerfile: Dockerfile
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000
    ports:
      - "127.0.0.1:8000:8000"
    volumes:
      - ./data:/app/data
    env_file:
      - .env
```

- [ ] **Step 2: 写 backend/Dockerfile**

`backend/Dockerfile`:
```dockerfile
FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
RUN pip install --no-cache-dir uv && uv sync --no-dev
COPY app ./app
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"]
```

- [ ] **Step 3: 写 .env.example**

`.env.example`:
```dotenv
# 运行环境
RDA_ENV=dev
# SQLite 数据库位置
RDA_DATABASE_URL=sqlite:///./data/rda.db
RDA_DATA_DIR=./data
# 授权数据根目录（冒号分隔）。默认空 = 拒绝全部路径（安全默认）
RDA_ALLOWED_DATA_ROOTS=
# LLM：ollama | openai | disabled（默认 disabled）
RDA_LLM_PROVIDER=disabled
RDA_LLM_BASE_URL=
RDA_LLM_MODEL=
RDA_LLM_API_KEY=
# 服务绑定（默认仅本机）
RDA_API_HOST=127.0.0.1
RDA_API_PORT=8000
RDA_LOG_LEVEL=INFO
```

- [ ] **Step 4: 写 README.md**

`README.md`:
```markdown
# R-Discovery Agent (RDA)

本地优先、会话式的科学数据分析 Agent。当前为 **M0 工程地基**。

- 设计：`docs/superpowers/specs/2026-11-30-rda-m0-foundation-design.md`
- 计划：`docs/superpowers/plans/2026-11-30-rda-m0-foundation.md`

## 结构

- `backend/` FastAPI + SQLAlchemy(SQLite)，含完整数据契约（14 表）。
- `frontend/` Vite + React + TS 三栏骨架。
- `runtime/` R 执行引擎镜像（M0 仅 base + renv）。

## 开发

后端：
```bash
cd backend && uv sync && uv run pytest && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

前端：
```bash
cd frontend && npm install && npm run dev   # 代理到 127.0.0.1:8000
```

配置：复制 `.env.example` 为 `.env`。

## 里程碑边界与诚实声明

- M0 仅脚手架 + 薄切片（建项目/建任务/发消息/查上下文），**不含** Agent 推理、技能执行、统计验证。
- 审批/执行记录「append-only」当前仅**建列声明**，强制约束在 M3 落地；在此之前不声称不可篡改。
- R 运行时尚未生成 `renv.lock`，分析环境**尚不可复现**（M1 补）。
- 健康检查只表示服务在线，**不代表分析结果可信**。
```

- [ ] **Step 5: 提交**

```bash
git add docker-compose.yml backend/Dockerfile .env.example README.md
git commit -m "chore: compose, env example, README"
```

---

## Task 12: 全量验收

- [ ] **Step 1: 后端全量测试**

Run: `cd backend && uv run pytest -q`
Expected: 全部通过（health/settings/logging/models/projects/tasks/messages/context/vertical_slice）。

- [ ] **Step 2: 后端启动冒烟**

Run:
```bash
cd backend && (uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 &) && sleep 3 && curl -s http://127.0.0.1:8000/api/v1/health
```
Expected: 输出包含 `"status":"ok"`、`"db":"ok"`。随后 `pkill -f "uvicorn app.main"` 关闭。

- [ ] **Step 3: 前端构建验收**

Run: `cd frontend && npm run build`
Expected: 成功生成 `dist/`。

- [ ] **Step 4: 契约字段抽查**

Run:
```bash
cd backend && uv run python -c "import app.db.models; from app.db.base import Base; \
print(sorted(c.name for c in Base.metadata.tables['scientific_contexts'].columns)); \
print(sorted(c.name for c in Base.metadata.tables['approval_records'].columns))"
```
Expected: 含 `status/source/evidence_text/is_required/invalidates_dependents/version` 与 `plan_version/script_hash/input_hashes_json/image_digest/decision`。

- [ ] **Step 5: 提交收尾**

```bash
git add -A && git commit -m "chore: M0 foundation acceptance pass" || echo "nothing to commit"
```

---

## Self-Review 记录

- **Spec 覆盖**：M0 验收（后端起/前端起/依赖安装/运行时可构建/配置分离/数据契约/测试）→ Task 1–12 全覆盖；薄切片 §13 → Task 6–8；运行时 digest → Task 10；诚实边界 → Task 11 README。
- **占位符扫描**：无 TBD/TODO；代码均为可直接执行内容。
- **类型一致性**：`allowed_root_list()`（Task 2）与 config 方法统一；`get_db`/`Base`/model 名称前后一致；表名单复数风格统一为复数。
- **已知取舍**：`renv.lock` 明确留 M1（诚实声明，不伪造）；append-only 强制留 M3（README 声明）。
