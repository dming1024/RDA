# R-Discovery Agent (RDA)

本地优先、会话式的科学数据分析 Agent：LLM 解读用户意图，调度预定义 R 技能脚本执行分析，
并在项目级持久上下文之上承接用户的持续分析需求。

- **详细使用说明**：`docs/USAGE.md`（安装配置、网页/CLI/API、内置技能、持续分析流程、自定义技能开发、故障排查）
- 架构设计：`project.md`（v3 完整设计）、`docs/superpowers/specs/2026-11-30-rda-m3-design.md`
- 计划：`docs/superpowers/plans/2026-11-30-rda-m0-foundation.md`、`2026-11-30-rda-m3-interview.md`
- 后续开发计划（暂缓特性）：`docs/BACKLOG.md`（含多步骤工作流 / DAG 编排设计草案）

## 结构

- `backend/` FastAPI + SQLAlchemy(SQLite)，17 张表（含项目级对话/上下文内存表）。
  - `app/agent/` 对话编排：`llm.py`（LLM provider）、`rules.py`（无 LLM 规则抽取）、
    `planner.py`（意图/技能规划）、`context.py`（参数就绪度）、`memory.py`（项目级持久记忆）、
    `interpret.py`（结果解读）、`project_chat.py`（项目级持续分析状态机）。
  - `app/execution/` 执行引擎：路径白名单、项目文件发现、技能 runner、执行记录服务，
    以及输入体检与确定性适配层（`preflight.py` 按 skill.md 的 `format: profile:*` 校验/诊断输入，
    `adapters.py` 执行声明式变换计划并生成规范化副本）。
  - `skills/` 内置技能：`differential_expression`、`explore_data`、`visualize_de`、`enrichment_analysis`、`gsea_prerank`、`sample_clustering`、`geo_series_matrix_extract`。
- `frontend/` Vite + React + TS 工作台：项目与数据文件、持续对话、提案确认/取消、
  上下文记忆、任务、产物下载。
- `runtime/` R 执行引擎镜像。

## 开发

后端：
```bash
cd backend && uv sync && uv run pytest
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

前端：
```bash
cd frontend && npm install && npm run dev   # 代理到 127.0.0.1:8000
npm run build
```

配置：复制 `.env.example` 为 `.env`（推荐 `backend/.env`，也兼容仓库根目录 `.env`）。
数据存储路径不再通过启动参数或环境变量设置，而是在多轮对话中由 Agent 请求并由用户确认
（确认后写入 `project.data_root`）。

LLM（可选，OpenAI 兼容接口或 ollama）：
```bash
RDA_LLM_PROVIDER=openai        # disabled | openai | ollama
RDA_LLM_BASE_URL=http://.../v1
RDA_LLM_MODEL=...
RDA_LLM_API_KEY=...
RDA_LLM_TIMEOUT_SEC=60
```
`RDA_LLM_PROVIDER=disabled` 时全部编排走确定性规则抽取，响应标记 `degraded=true`。

LLM 可用时优先使用**原生 Tool/Function Calling**（`app/agent/tooling.py`）：
每个技能的 `skill.md` frontmatter 自动生成 OpenAI 兼容 function schema
（输入/参数类型、enum、pattern、说明），`skill.md` 正文作为工具描述；另有
`answer_question` 与 `cancel_pending_analysis` 两个编排工具。模型直接选择工具并填参，
参数仍经过确定性契约校验与“显式/推断”接地判定（推断的必填值必须用户确认）。
若模型/服务不支持工具调用，依次降级为结构化 JSON 规划、确定性规则规划，并在响应 `note` 中写明原因。
技能数量增长后（>12）会自动启用 `app/agent/retrieval.py` 的 RAG 式技能召回：基于
`skill.md` 名称/描述/triggers/正文构建 TF-IDF 向量检索（中文 bigram + 英文词），先召回
top-k 相关技能再交给 LLM 工具选择。

## 本地命令行使用（无需前端、无需启动 HTTP 服务）

`app.cli` 直接在本进程调用同一套 Agent 编排与技能引擎：

```bash
cd /root/r_agent/RDA/backend

# 交互模式（首次自动创建项目；数据目录在对话中确认）
.venv/bin/python -m app.cli --project demo
# 然后在对话中输入需求（如“帮我做差异分析”），按提示回复数据存储目录的绝对路径

# 交互命令：直接输入需求即可；/help 查看全部命令
#   /projects /use <id|name> /new <name> [data_root]
#   /files /context /artifacts /tasks
#   /attach <key>=<path>  /clear-attach
#   /confirm  /cancel  /exit

# 单次/脚本模式
.venv/bin/python -m app.cli --list-projects
.venv/bin/python -m app.cli --project demo \
  --message "比较 treated 和 control 做差异分析，用 edger"
.venv/bin/python -m app.cli --project demo --action confirm
```

仍通过 `.env`（或环境变量）配置 LLM（可选，未配置时规则模式工作）；
数据存储路径在多轮对话中确认，无需在启动时或环境中设置。

## 项目级持续分析（主入口）

一个 Project 承载跨任务对话、上下文记忆与产物目录；同项目后续请求会继承已确认的输入/参数
与上游产物（如 DE 结果自动作为可视化和富集分析的输入）。

```bash
# 创建项目（无需在创建时指定数据目录）
curl -X POST http://127.0.0.1:8000/api/v1/projects \
  -H 'Content-Type: application/json' \
  -d '{"name": "tutorial"}'

# 发现项目数据文件（返回角色/列名，供对话引用）
curl http://127.0.0.1:8000/api/v1/projects/<project_id>/files

# 发送自然语言需求（LLM 规划意图；无 LLM 时规则规划）
# 若尚未确认数据目录，会先追问；回复数据目录绝对路径即可
curl -X POST http://127.0.0.1:8000/api/v1/projects/<project_id>/chat \
  -H 'Content-Type: application/json' \
  -d '{"content": "比较 treated 和 control 做差异分析，用 edger", "action": "message"}'
curl -X POST http://127.0.0.1:8000/api/v1/projects/<project_id>/chat \
  -H 'Content-Type: application/json' \
  -d '{"content": "/abs/data", "action": "message"}'

# 缺失参数会追问；信息齐全时返回 state=awaiting_execution_approval 与 proposal
# 用户显式确认后执行（或 cancel 取消待确认方案）
curl -X POST http://127.0.0.1:8000/api/v1/projects/<project_id>/chat \
  -H 'Content-Type: application/json' -d '{"action": "confirm"}'

# 持续分析：基于上一步产物继续（自动解析 artifact 引用）
curl -X POST http://127.0.0.1:8000/api/v1/projects/<project_id>/chat \
  -H 'Content-Type: application/json' \
  -d '{"content": "把差异结果画成 top 基因图", "action": "message"}'
```

查询接口：
- `GET /api/v1/projects/<id>/messages`、`/context`、`/artifacts`、`/tasks`、`/files`
- `GET /api/v1/skills`（技能契约）

## 技能维护方式（skill.md 单源）

每个技能是一个目录，**以 `skill.md` 作为唯一权威定义**（兼容旧 `skill.yaml`）：

```text
backend/skills/<skill_name>/
├── skill.md          # YAML frontmatter（机器契约 + triggers）+ Markdown 指令正文
├── lib/analysis.R    # 预置分析脚本（入口函数由 entrypoint.call 固定）
└── resources/        # 可选内置资源（如 demo GMT）
```

- `skill.md` frontmatter：`name / version / language / description / triggers /
  entrypoint / inputs / params / outputs / dependencies / validation`，执行器用它做
  参数校验、就绪度检查与产物校验；`triggers` 用于无 LLM 时的规则路由。
- `skill.md` 正文：何时使用、必须澄清的问题、产出、结果解读、注意事项——会被注入
  LLM 规划器与结果解读上下文。
- `lib/analysis.R`：提前写好的分析脚本，核心统计只来自技能库，LLM 不生成/修改分析代码。

新增技能只需新建上述目录并写好 `skill.md` + 脚本，启动/请求时会自动扫描加载。

## 直接技能执行（底层接口）

技能 = `skill.md` 契约 + 库函数入口（如 `lib/analysis.R::run_de`）。核心统计只来自技能库，
执行器仅生成薄 I/O 胶水。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tasks/<task_id>/execute \
  -H 'Content-Type: application/json' -d '{
    "skill": "differential_expression",
    "inputs": {"counts": "/abs/counts.csv", "group": "/abs/group.csv"},
    "params": {"contrast": "treated_vs_control", "method": "edger"}
  }'
```

另有任务级对话接口 `POST /api/v1/tasks/<task_id>/chat`（M3 子集：抽取 + 追问 + `confirm_run`）。

## 里程碑边界与诚实声明

- 项目级对话已完成：意图识别（LLM/规则双通道、LLM 故障降级）、项目文件发现、
  参数继承与就绪度检查、追问、显式确认/取消、产物记录、项目级持久记忆与重启恢复、
  结果解读（LLM/模板降级）。
- 输入自适配已完成（确定性优先）：技能输入声明 `format: profile:*`，执行前做 pre-flight
  体检（方向/转置、分隔符、列名、样本对齐、重复/空值等）；可修复时自动生成声明式适配计划，
  在项目 `normalized/` 工作区生成规范化副本（原文件只读不改，记录 artifact 与 provenance），
  复检通过后再进入技能提案/执行；无法修复或存在语义歧义时返回诊断并转追问。LLM 可用时可
  从固定适配算子目录中提出声明式计划，但同样必须通过确定性复检才会被采用；尚不支持 LLM
  自由生成预处理代码（Tier 2 见 `docs/BACKLOG.md`）。
- 只读文件查看与结果问答已完成：请求查看文件会直接返回受限预览（列/行数/样例/取值分布）；
  问结果（显著基因、top 通路、离群样本、已有图路径）基于项目记忆与 `artifact_previews`
  回答，不重复运行分析；上游产物引用与已确认项目记忆参数自动接地，LLM 误路由的纯问句会被
  纠正为问答。详见 `docs/USAGE.md` §5.5。
- 富集/GSEA 基因集：未提供 GMT 时，真实人源基因（Symbol/Ensembl/Entrez）自动使用本地离线
  GO BP 基因集（`org.Hs.eg.db + GO.db`，可在 `go_bp/go_cc/go_mf` 间选择），演示基因 ID 仍用
  内置演示集；`direction` 默认 `all`；R 子进程保留 UTF-8 `LC_CTYPE`，支持中文分组名。
- 内置 7 个技能均以真实 `Rscript` 端到端测试覆盖；依赖限于本机已安装的 R 包
  （`DESeq2` 在当前宿主缺失，走 edgeR/limma 路径）。
- 会话内确认**不是**不可篡改审批：执行**未**写入 `Execution`/`ApprovalRecord`，
  仅记录 `Artifact` 与 `ProvenanceRecord`（`confirmed_by=user_turn`）；审批/执行记录
  「append-only」仅建列声明，尚未强制约束。
- LLM 仅做意图规划/字段抽取/结果解读；核心统计 100% 来自预定义技能库。
- R 运行时尚未生成 `renv.lock`，分析环境**尚不可复现**。
- R 运行时镜像构建在当前环境因无法访问 Docker Hub 而**未通过**（见 `runtime/README.md`）。
- 健康检查只表示服务在线，**不代表分析结果可信**。
- 测试：后端 176 项通过（`cd backend && .venv/bin/python -m pytest -q`）；前端 `tsc && vite build` 通过。
