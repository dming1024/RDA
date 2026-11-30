# RDA — M0 工程地基设计（完整契约版）

- 版本：v1.0
- 日期：2026-11-30
- 关联规格：`R-Discovery-Agent_Conversational_Product_Architecture_Specification_v1.0.md`
- 基线：`/root/r_agent/project_v1`（rc4，CLI 版 R 分析 Agent）
- 里程碑：M0（工程地基）+ 验收后立即一条薄垂直切片

> 设计原则：**设计一步到位（数据契约一次定死），交付分步可验证（每个里程碑拿真东西验证）**。
> M0 不含 Agent 业务逻辑、技能执行、统计验证（分别属 M3/M5/M6）。

---

## 1. 目标与非目标

### 目标（M0 Acceptance，对应规格 §17 M0）
- 后端可启动，`/api/v1/health` 可访问。
- 前端可启动、可构建。
- Python 依赖可安装（uv）。
- R 运行时镜像可构建，**并记录镜像 digest**。
- 配置与源码分离（`.env` + settings）。
- 完整数据模型骨架（14 张表，含科学严谨性承重字段）。
- 前端/后端工程结构、日志、文档齐全。
- git 仓库初始化并提交。

### 非目标（留到后续里程碑，明确边界）
- Agent/意图分类/访谈引擎/状态机**逻辑**（M3）。
- 技能发现/加载/执行、Docker 隔离执行逻辑（M1/M2）。
- 统计有效性验证、golden 测试（M6）。
- 真实 renv 依赖锁定（M1，需实际构建）。
- LLM 实际调用（仅配置占位）。

---

## 2. Monorepo 结构

```text
RDA/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                 # FastAPI 实例、路由挂载、生命周期
│   │   ├── core/
│   │   │   ├── config.py           # pydantic-settings, RDA_ 前缀
│   │   │   └── logging.py          # 结构化日志 + 脱敏
│   │   ├── db/
│   │   │   ├── base.py             # engine/session/Base, WAL
│   │   │   ├── models.py           # 14 张表 ORM
│   │   │   └── enums.py            # 状态枚举（TEXT 存储）
│   │   └── api/v1/
│   │       ├── __init__.py
│   │       ├── router.py           # 聚合
│   │       └── health.py           # 健康检查
│   ├── tests/
│   │   ├── conftest.py
│   │   └── test_health.py
│   ├── pyproject.toml              # uv / PEP 621
│   └── .python-version
├── frontend/
│   ├── src/
│   │   ├── main.tsx
│   │   ├── App.tsx                 # 三栏骨架
│   │   ├── lib/api.ts              # fetch 客户端
│   │   └── components/             # ProjectSidebar/ChatPanel/TaskPanel 占位
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts              # /api 代理到 127.0.0.1:8000
├── runtime/
│   ├── Dockerfile                  # rocker/r-ver + renv, 非 root
│   ├── renv/
│   │   └── activate.R
│   └── IMAGE.digest                # 构建后 docker inspect 写入（git 跟踪）
├── skills/                         # 预留（M2）
├── data/                           # SQLite/日志/工作区（gitignore）
├── docs/superpowers/specs/         # 设计文档
├── docker-compose.yml
├── .env.example
├── .gitignore
└── README.md
```

**模块边界**：`core`(横切) / `db`(持久化) / `api`(传输)。后续 `agent/`、`skills_engine/`、`execution/` 各自独立包，互不越层。

---

## 3. 后端技术栈

| 层 | 选型 | 说明 |
|---|---|---|
| Web | FastAPI + uvicorn | 默认绑定 `127.0.0.1:8000` |
| 校验 | Pydantic v2 | 请求/响应模型 |
| 配置 | pydantic-settings | `RDA_` 前缀环境变量 + `.env` |
| ORM | SQLAlchemy 2.0（同步） | SQLite 单写者，够 MVP |
| DB | SQLite | 文件 `data/rda.db`，开 WAL |
| 测试 | pytest + httpx TestClient | |
| 依赖/环境 | uv | `backend/.venv`，不入库 |

同步 SQLAlchemy + FastAPI 同步端点（线程池），避免 async SQLite 复杂性，利于事务语义清晰。

---

## 4. 配置（`app/core/config.py`）

`Settings(BaseSettings)`，`env_prefix="RDA_"`，`.env` 自动加载。

关键字段（`RDA_` 前缀）：
- `RDA_ENV`（dev/prod，默认 dev）
- `RDA_DATABASE_URL`（默认 `sqlite:///./data/rda.db`）
- `RDA_DATA_DIR`（默认 `./data`）
- `RDA_ALLOWED_DATA_ROOTS`（**默认空 = 拒绝全部**，冒号分隔，对齐规格 §5.2）
- `RDA_LLM_PROVIDER`（`ollama|openai|disabled`，默认 `disabled`）
- `RDA_LLM_BASE_URL`、`RDA_LLM_MODEL`、`RDA_LLM_API_KEY`（默认空）
- `RDA_LOG_LEVEL`（默认 INFO）
- `RDA_API_HOST`（默认 `127.0.0.1`）、`RDA_API_PORT`（默认 8000）

`.env.example` 全部列出，注释默认拒绝策略与"原始矩阵默认不发送到云 LLM"。

---

## 5. 日志（`app/core/logging.py`）

- 结构化（JSON 行）写 `data/logs/rda.log`（RotatingFileHandler），同时 stderr。
- **脱敏**：对疑似 key（`api_key`、`authorization`、`sk-*`）与绝对数据路径做 redact；原始表达矩阵内容不得进日志（规格 §15.1）。
- 与源码分离，级别由 `RDA_LOG_LEVEL` 控制。

---

## 6. 数据库（`app/db/base.py`）

- `create_engine("sqlite:///...", connect_args={"check_same_thread": False})`。
- 连接上执行 `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`。
- `sessionmaker`，`get_db()` 生成器依赖（commit/rollback/close）。
- M0 启动时 `Base.metadata.create_all()` 建表。
- **Alembic 引入时点**：M3（首次产生需长期保留的任务记录前）。README 与本文档明确记录此决定；M0 不引入迁移工具。

---

## 7. 数据模型契约（完整，一步到位）

通用：`id`(String UUID PK)、`created_at`/`updated_at`(DateTime, server default)。
SQLite 无原生枚举：状态列用 `TEXT` + 应用层 `enums.py` 校验（关键列加 `CheckConstraint`）。

### 7.1 Project
| 列 | 类型 | 说明 |
|---|---|---|
| id | str PK | |
| name | str | |
| description | str? | |
| data_root | str? | 已授权数据根目录（须落在 allowed roots） |
| created_at / updated_at | dt | |

### 7.2 ProjectFile
`id, project_id FK→Project, path, rel_path, size_bytes, sha256, file_format, role(input|metadata|derived), read_only(bool,default true), created_at`

### 7.3 Task
`id, project_id FK, title, analysis_type(str?), state(TEXT)`
`state` ∈ `enums.TaskState`：`created, understanding, data_discovery, interview, context_validation, planning, awaiting_plan_approval, plan_approved, script_preparation, awaiting_execution_approval, executing, validating_results, completed, failed, blocked, cancelled`
（M0 仅存字段与枚举；合法转移校验逻辑留 M3。）

### 7.4 ConversationMessage（**追加不可变**）
`id, task_id FK, role(user|agent|tool|system), message_type(text|question|approval_request|progress|error|result), content(TEXT), payload_json(JSON?), created_at`

### 7.5 ScientificContext（**核心承重表**）
| 列 | 类型 | 说明 |
|---|---|---|
| id | str PK | |
| task_id | FK | |
| field_key | str | 如 `experimental_design.reference_group` |
| value_json | JSON? | 当前值（**空值≠mock；missing 用 status 表达**） |
| status | TEXT | `file_verified, user_confirmed, agent_inferred, missing` |
| source | str? | `file_inspection / user_message:<msg_id> / agent_inference` |
| evidence_text | TEXT? | 原始用户陈述或体检结果摘录 |
| is_required | bool | 该字段是否必需 |
| invalidates_dependents | bool | 本字段变更是否作废下游决策 |
| version | int | 递增 |
| updated_at / created_at | dt | |
约束：`UNIQUE(task_id, field_key)`（当前态一行）；历史进 ContextRevision。
**规则**：`agent_inferred` 永不静默升级为 `user_confirmed`（规格 §4.2）。

### 7.6 ContextRevision（**追加不可变**）
`id, task_id FK, field_key, prev_value_json, new_value_json, prev_status, new_status, source, evidence_text, version, created_at`

### 7.7 DataInspection
`id, task_id FK, file_id FK?, inspector(str), input_sha256, status(ok|warn|blocked), report_json, missing_fields_json, created_at`
（"缺失"与"未做"分别用 `missing_fields_json` 与 `status` 明确表达，避免空值歧义。）

### 7.8 Skill
`id, name, version, category, path, description, knowledge_only(bool,default true), inputs_schema_json, outputs_contract_json, execution_status(draft|validated|registered,default draft), metadata_json, created_at, updated_at`
（`draft` 不可执行——M2 生效，M0 仅字段。）

### 7.9 AnalysisPlan
`id, task_id FK, version(int), status(draft|current|superseded|invalidated), objective, input_refs_json, design_json, assumptions_json, methods_json, selected_skills_json, software_versions_json, qc_json, expected_outputs_json, limitations_json, validation_criteria_json, inference_type(confirmatory|exploratory), plan_hash, created_at`
约束：每个 task 至多一个 `status=current`。

### 7.10 ApprovalRecord（**追加不可变，哈希绑定**）
`id, task_id FK, plan_id FK?, approval_type(plan|execution), plan_version, script_hash?, input_hashes_json?, image_ref?, image_digest?, approved_by, decision(approved|rejected), comment, created_at`
（规格 §8.3/§15.3：审批绑定计划版本 + 脚本/输入/镜像哈希；任一材料变更须作废受影响审批。）

### 7.11 Execution
`id, task_id FK, plan_id FK, approval_id FK, attempt_no(int), status(prepared|running|succeeded|failed|cancelled), image_ref, image_digest, script_hash?, input_hashes_json?, params_json?, started_at?, ended_at?, exit_code?, created_at`
（一次任务多次执行尝试，记录保留不删。）

### 7.12 ExecutionLog
`id, execution_id FK, stream(stdout|stderr|system), content(TEXT), created_at`

### 7.13 Artifact
`id, task_id FK, execution_id FK?, kind(table|figure|report|log|other), path, sha256, size_bytes, inference_type(confirmatory|exploratory|null), meta_json?, created_at`

### 7.14 ProvenanceRecord（**追加不可变**）
`id, task_id FK, execution_id FK?, record_type, payload_json, created_at`

### 关系
Project 1—N Task；Task 1—N Message/Context/Revision/Inspection/Plan/Approval/Execution/Artifact/Provenance；Plan 1—N Approval；Execution 1—N Log/Artifact。

### 不可变性的诚实边界
M0 **声明并建列**（append-only 意图），但**强制写入约束在 M3 写入层 + 可选 SQLite trigger 落地**。
在此之前**不得对外声称"审批/执行记录已保证不可篡改"**——避免 audit theater。README 明确标注。

---

## 8. API v1 骨架

- `GET /api/v1/health` → `{status:"ok", db:"ok"|"error", version, env}`（探活，**不代表分析有效**）。
- `api/v1/router.py` 预挂载空 `projects`/`tasks` 子路由占位（返回 501 或不注册），M3 实装。
- 全部请求经 Pydantic 校验；默认仅绑 localhost。

---

## 9. 前端骨架

- Vite + React + TS，三栏：左 ProjectSidebar / 中 ChatPanel / 右 TaskPanel（均为占位）。
- 顶部状态灯：轮询 `GET /api/v1/health`，区分"服务在线"与"数据/设计就绪"（文案克制，不暗示分析可信）。
- `lib/api.ts`：统一 fetch，基址 `/api`；`vite.config.ts` 代理到 `http://127.0.0.1:8000`。
- 不引入状态管理/UI 库（YAGNI）；纯 CSS。

---

## 10. R 运行时（`runtime/Dockerfile`）

- `FROM rocker/r-ver:4.5.3`（与宿主 R 4.5.3 一致）；`ENV RENV_DISABLE=0`。
- 安装 `renv`；`WORKDIR /work`；建非 root 用户 `rda` 并切换。
- 约定挂载：`/work/inputs`（只读）、`/work/outputs`（可写）。
- **可复现诚实处理**：
  - 构建后运行 `docker inspect --format '{{index .RepoDigests 0}}'` 写入 `runtime/IMAGE.digest` 并提交。
  - `renv.lock`：M0 在镜像内 `renv::init()` + `renv::snapshot()` 生成**真实最小锁文件**；若构建环境不可用，README 标"未锁定，M1 补"，**不得写伪造 lock**。
- M0 不装 Bioconductor 全家桶（M1/M5）；镜像保持小、可快速构建。

---

## 11. Docker Compose + 配置样例

- `docker-compose.yml`：`backend` 服务（build `backend/`，挂 `./data`，绑 127.0.0.1:8000）为主；前端开发期用 `npm run dev`，M0 不强制前端容器化。
- `.env.example`：见 §4，注明默认拒绝数据根、默认 `disabled` LLM、密钥不入库。

---

## 12. 测试与验收

| 验收项 | 方法 |
|---|---|
| health 200 | `pytest` TestClient 断言 `/api/v1/health` |
| 建表成功 | 测试内 `create_all` 后检查 14 张表存在 |
| 契约字段存在 | 断言 ScientificContext 有 status/source/evidence_text/is_required/invalidates_dependents/version；ApprovalRecord 有哈希列 |
| 前端构建 | `npm run build` 通过 |
| 后端启动 | `uv run uvicorn app.main:app` 起、health 可访问 |
| R 镜像构建 | `docker build runtime/` 成功 + 写 IMAGE.digest |
| 配置分离 | `.env` 生效、`.gitignore` 排除 data/.venv/node_modules |

---

## 13. 薄垂直切片（M0 验收后立即做）

目标：看到**真跑通**的最小链路，而非空壳。
1. `POST /api/v1/projects` 建项目（写库）。
2. `POST /api/v1/tasks` 建任务（state=created）。
3. `POST /api/v1/tasks/{id}/messages` 写一条 user 消息（追加）。
4. `GET /api/v1/tasks/{id}/context` 返回空/结构占位。
5. 前端：左栏列出项目、中栏发一条消息并显示、右栏显示任务状态。
—— 全程真实 DB + 真实 HTTP，无 mock。这会先拉动 `api/v1/projects|tasks` 的最小实现（但仍不含 Agent 推理/技能/执行）。

---

## 14. 风险与取舍

| 风险 | 处理 |
|---|---|
| SQLite 单写者并发弱 | MVP 可接受；开 WAL；高并发留后续 |
| `create_all` 无迁移 | M3 引入 Alembic；M0 README 记录 |
| 不可变仅"声明未强制" | 明确标注，M3 落地 trigger/写入层，不夸大声称 |
| 镜像 digest/renv 需实际构建 | 构建后写 digest；失败则如实标未锁定 |
| 范围蔓延到 M3 | M0 只做骨架与薄切片最小实现，不写状态机/访谈/技能逻辑 |

---

## 15. 下一步

1. 写实现计划（writing-plans）。
2. 实现 M0 地基并跑通 §12 验收。
3. 实现 §13 薄垂直切片并演示。
