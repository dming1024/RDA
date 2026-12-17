# R-Discovery Agent (RDA) 使用说明

本文档面向使用者与技能开发者，覆盖安装配置、三种使用入口（网页 / 命令行 / HTTP API）、
内置技能参数与产出、持续分析工作流、自定义技能开发、接口参考、安全边界与故障排查。

- [1. 这是什么](#1-这是什么)
- [2. 环境要求与安装](#2-环境要求与安装)
- [3. 配置说明](#3-配置说明)
- [4. 三种使用入口](#4-三种使用入口)
- [5. 典型分析流程](#5-典型分析流程)
- [6. 内置技能参考](#6-内置技能参考)
- [7. 添加自定义技能](#7-添加自定义技能)
- [8. HTTP API 参考](#8-http-api-参考)
- [9. 数据目录与状态](#9-数据目录与状态)
- [10. 安全边界与诚实声明](#10-安全边界与诚实声明)
- [11. 测试与验证](#11-测试与验证)
- [12. 常见问题排查](#12-常见问题排查)

---

## 1. 这是什么

RDA 是一个本地优先、会话式的生物信息学分析 Agent：

- **自然语言 → 意图识别**：用户用中文/英文描述需求，LLM 通过原生 Tool Calling 选择预置技能；
  未配置 LLM 时降级为 `skill.md` triggers 规则路由。
- **预置脚本执行**：核心统计完全来自技能库中的 R 脚本（`lib/analysis.R`），LLM 不生成或修改
  分析代码，只做意图规划、参数抽取和结果解读。
- **项目级持续分析**：同一 Project 内跨多轮对话、多任务共享上下文（输入路径、参数、上游产物、
  分析摘要），用户说“把差异结果画成图”“对结果做富集”即可自动继承上游 `de_result`。
- **先澄清、后执行**：缺失/推断的参数会追问，信息齐全后生成待确认提案，用户显式确认后才执行。

---

## 2. 环境要求与安装

### 2.1 依赖

| 组件 | 要求 | 说明 |
|---|---|---|
| Python | ≥ 3.11 | 后端 FastAPI / SQLAlchemy |
| Node.js | ≥ 18 | 前端 Vite + React |
| R | 已安装 `Rscript` | 执行技能脚本（当前宿主为 R + edgeR/limma） |

必需 R 包（当前环境已安装）：

```r
edgeR, limma, jsonlite, ggplot2, pheatmap, fgsea
```

可选：`DESeq2`（`differential_expression` 的 `method=auto` 会优先用它，缺失时自动用 edgeR）。

### 2.2 安装步骤

```bash
# 后端
cd /root/r_agent/RDA/backend
uv sync                      # 或使用已有 .venv
.venv/bin/python -m pytest -q   # 可选：验证安装

# 前端
cd /root/r_agent/RDA/frontend
npm install
```

---

## 3. 配置说明

复制模板并按需修改：

```bash
cd /root/r_agent/RDA/backend
cp ../.env.example .env
```

> 推荐把 `.env` 放在 `backend/.env`（也兼容放在仓库根目录 `.env`）；程序会按
> 仓库根目录 → `backend/` → 当前工作目录的顺序自动加载，不依赖启动目录。
> Shell 环境变量优先级高于 `.env`。配置修改后需重新启动服务/CLI 进程。

### 3.1 环境变量一览

| 变量 | 默认值 | 说明 |
|---|---|---|
| `RDA_ENV` | `dev` | 运行环境；`test` 时跳过日志/建表 |
| `RDA_DATABASE_URL` | `sqlite:///./data/rda.db` | SQLite 数据库路径 |
| `RDA_DATA_DIR` | `./data` | 数据目录（日志、workspaces、产物） |
| `RDA_SKILLS_DIR` | `./skills` | 技能库目录（相对启动目录） |
| `RDA_LLM_PROVIDER` | `disabled` | `disabled` / `openai` / `deepseek` / `ollama` |
| `RDA_LLM_BASE_URL` | 空 | OpenAI 兼容接口地址，如 `http://127.0.0.1:11434/v1` |
| `RDA_LLM_MODEL` | 空 | 模型名，如 `deepseek-chat` / `qwen2.5` |
| `RDA_LLM_API_KEY` | 空 | API Key（本地 ollama 可留空） |
| `RDA_LLM_TIMEOUT_SEC` | `60` | LLM 请求超时秒数 |
| `RDA_LOG_LEVEL` | `INFO` | 后端日志级别 |
| `RDA_API_HOST` | `127.0.0.1` | HTTP 服务监听地址 |
| `RDA_API_PORT` | `8000` | HTTP 服务端口 |

### 3.2 最小可运行 `.env`

```dotenv
RDA_ENV=dev
RDA_DATABASE_URL=sqlite:///./data/rda.db
RDA_DATA_DIR=./data
RDA_SKILLS_DIR=./skills
RDA_LLM_PROVIDER=disabled
```

数据存储路径不需要在 `.env` 中配置：首次分析时 Agent 会在多轮对话中请求并确认数据目录。

### 3.3 LLM 配置（可选）

配置 LLM 后，Agent 使用 **原生 Tool/Function Calling**：

- 每个技能的 `skill.md` frontmatter 自动生成 function schema（字段类型、enum、pattern、说明）；
- `skill.md` 正文作为工具描述注入模型上下文；
- 另有 `answer_question`（问答）与 `cancel_pending_analysis`（取消）两个工具；
- 模型填写的参数仍经确定性契约校验；模型推断的必填值标记为 `agent_inferred`，需用户确认；
- 若模型/服务不支持工具调用，自动降级为旧 JSON 规划，再失败则降级规则规划（响应 `note` 写明原因）；
- 技能数量超过 12 个时，会先用 `app/agent/retrieval.py` 的 TF-IDF 检索（基于 skill.md 描述）
  召回 top-k 相关技能，再交给 LLM 选择工具。

OpenAI / DeepSeek 示例：

```dotenv
RDA_LLM_PROVIDER=openai
RDA_LLM_BASE_URL=https://api.deepseek.com/v1
RDA_LLM_MODEL=deepseek-chat
RDA_LLM_API_KEY=sk-...
RDA_LLM_TIMEOUT_SEC=60
```

本地 ollama 示例：

```dotenv
RDA_LLM_PROVIDER=ollama
RDA_LLM_BASE_URL=http://127.0.0.1:11434/v1
RDA_LLM_MODEL=qwen2.5-coder:7b
RDA_LLM_API_KEY=
```

未配置 LLM（`disabled`）时所有编排走确定性规则模式，响应中 `degraded=true`，完全可离线使用。

---

## 4. 三种使用入口

### 4.1 网页前端（工作台）

```bash
# 终端 1：后端
cd /root/r_agent/RDA/backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

# 终端 2：前端（Vite 代理 /api 到 127.0.0.1:8000）
cd /root/r_agent/RDA/frontend
npm run dev
```

浏览器打开 `http://localhost:5173`。工作台包含：

- **左栏**：健康状态、技能列表、项目列表与新建项目（项目数据目录 `data_root`）
- **中栏**：项目对话（消息历史、发送输入、附件 `key=path`、技能选择、待确认提案的确认/取消按钮）
- **右栏**：项目数据文件、上下文记忆、任务、产物列表与下载链接

推荐操作顺序：新建项目（填数据目录）→ 查看自动发现的数据文件 → 用自然语言发需求 →
若被追问则补充参数 → 信息齐全后点击确认/取消 → 查看产物并继续下一步分析。

### 4.2 命令行 CLI（无需前端、无需启动 HTTP 服务）

CLI 直接在本进程调用同一套 Agent 编排与技能引擎：

```bash
cd /root/r_agent/RDA/backend

# 交互模式（首次自动创建项目；数据目录在对话中确认）
.venv/bin/python -m app.cli --project demo
# 按提示回复“帮我做差异分析”，随后提供数据存储目录的绝对路径

# 列出项目
.venv/bin/python -m app.cli --list-projects

# 单次模式（适合脚本/自动化）
.venv/bin/python -m app.cli --project demo \
  --message "比较 treated 和 control 做差异分析，用 edger"

# 显式确认/取消待确认方案
.venv/bin/python -m app.cli --project demo --action confirm
.venv/bin/python -m app.cli --project demo --action cancel

# 附加输入文件（可重复）
.venv/bin/python -m app.cli --project demo \
  --message "做差异分析" \
  --attach counts=/abs/data/counts.csv \
  --attach group=/abs/data/group.csv

# 显式指定技能
.venv/bin/python -m app.cli --project demo --message "做质控" --skill explore_data
```

交互模式命令：

| 命令 | 作用 |
|---|---|
| `/help` | 显示帮助 |
| `/exit`、`/quit`、`Ctrl-D` | 退出 |
| `/projects` | 列出项目 |
| `/use <项目名或ID>` | 切换项目 |
| `/new <项目名> [数据目录]` | 新建项目并切换 |
| `/files` | 查看项目发现的数据文件 |
| `/context` | 查看项目上下文记忆 |
| `/artifacts` | 查看项目产物 |
| `/tasks` | 查看项目任务 |
| `/attach <key>=<path>` | 为下一条消息附加输入文件 |
| `/clear-attach` | 清空待发送附件 |
| `/confirm` | 确认待执行方案 |
| `/cancel` | 取消待执行方案 |
| 其他任意文本 | 作为自然语言需求发送给 Agent |

### 4.3 HTTP API

启动服务后可用 `curl` / 任意 HTTP 客户端调用（详见 [第 8 节](#8-http-api-参考)）：

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/skills
```

---

## 5. 典型分析流程

### 5.1 准备数据

项目数据存储路径（`project.data_root`）在对话中由用户提供并确认，放在系统可读路径下，
RDA 会自动发现并识别角色/列名。

**表达矩阵 `counts.csv`**（第一列基因 ID，其余列为样本名）：

```csv
gene,S1,S2,S3,S4,S5,S6
g01,45,48,51,360,372,384
g02,62,59,65,8,7,9
...
```

**分组表 `group.csv`**：

```csv
sample,group
S1,control
S2,control
S3,control
S4,treated
S5,treated
S6,treated
```

**基因集文件 `.gmt`**（可选；每行 `集合名<TAB>描述<TAB>基因1<TAB>基因2...`）：

```text
DEMO_cell_cycle	description	g01	g02	g03	g04
```

**差异结果表 `DE_result.csv`**（可由 `differential_expression` 自动产出，也可自带）：

```csv
gene,logFC,pvalue,padj
g01,3.21,1e-06,2e-06
g02,-2.85,4e-05,8e-05
...
```

### 5.2 持续分析示例（自然语言）

1. **差异分析**
   - 用户：`比较 treated 和 control 做差异分析，用 edger`
   - 如果数据文件已在项目中自动发现：直接生成提案；否则会追问或需要 `attachments` 指定。
   - 确认后产出 `de_result`、`de_summary`、`volcano`。
2. **可视化**
   - 用户：`把差异结果画成 top 基因图`
   - 自动复用最新 `de_result`；确认后产出 `top_genes`、`viz_summary`、`top_genes_bar`。
3. **富集分析（ORA）**
   - 用户：`对显著基因做富集分析，只取上调基因`（可附加 `用 sets.gmt`）
   - 自动复用 `de_result`；确认后产出 `enrichment_result`、`enrichment_summary`、`enrichment_plot`。
4. **GSEA（预排序）**
   - 用户：`用 GSEA 做基因集富集分析`
   - 自动复用 `de_result`；确认后产出 `gsea_result`、`gsea_summary`、`gsea_plot`。
5. **样本聚类与相关性热图**
   - 用户：`做样本聚类并画热图`
   - 继承项目 `counts`/`group`；确认后产出 `sample_correlation`、`sample_clusters`、`clustering_summary`、`correlation_heatmap`。
6. **数据质控**
   - 用户：`先做数据质控探索`
   - 确认后产出 `sample_qc`、`qc_summary`、`pca`。
7. **结果追问**
   - 用户：`差异分析结果里有几个显著基因？`
   - 返回基于项目记忆/结果摘要的回答，不重新执行任务（不会凭空捏造数字）。
8. **修改/取消**
   - 待确认时说 `把方法改成 limma` 会修改提案；说 `取消` / `取消待确认` 会取消待确认方案。

所有状态（项目上下文、对话、待确认提案）持久化在 SQLite，重启服务后仍可继续之前的对话与确认。

### 5.3 输入格式自适应（已内置）

技能可以在 `skill.md` 的 inputs 中声明机器可读的输入档，例如：

```yaml
inputs:
  properties:
    counts:
      type: file
      format: profile:counts_matrix
      description: "Matrix with genes as rows (first column = gene id) and samples as columns."
    group:
      type: file
      format: profile:sample_group_table
```

执行前 RDA 会做确定性 pre-flight 体检与必要适配（原文件保持不变）：

- **counts**：自动识别转置矩阵（行=样本、列=基因）并转置；清理空行；重复基因按行求和；
  缺失/重复样本名或非数值内容给出诊断。
- **group**：识别 `sample`/`group` 的同义列名（如 `Sample ID`/`Condition`）、两列无标准表头、
  宽表指示矩阵（行=分组、列=样本，0/1 或 true 标记）；只保留 sample/group 两列并清理空白。
- **样本对齐**：counts 列名与 group 样本名做去空白/大小写匹配；样本集合不一致时仅保留
  共同样本（提案中列明移除项）；无法匹配则阻断。
- **de_result**：标准化 `gene, logFC, pvalue, padj` 列名（支持 `log2FoldChange`、`FDR`、
  `adj.P.Val` 等别名）与列顺序。
- 适配产物写入项目工作区 `workspaces/<project>/normalized/<skill>/<task>/<input>.csv`，
  作为 `normalized:<input>` artifact 记录并在提案中展示“输入适配”步骤；复检必须通过目标
  输入档才会生成待确认提案。
- 无法自动修复（如非数值 counts、缺少分组信息、样本无法对齐）时会以追问形式返回诊断说明。
- LLM 可用时，对确定性规则无法修复但格式合法的输入，LLM 可从固定适配算子目录中提出声明式
  JSON 计划（不写自由代码），计划执行后仍需通过确定性复检；不会修改原始数据文件。

### 5.4 项目文件 API 自动发现

`GET /api/v1/projects/<id>/files` 会扫描项目 `data_root`，返回每个文件的 `role`
（如 `counts`、`group`、`gene_sets`、`de_result` 等）、列名与格式；对话时可直接提及文件名
（如“用 counts.csv 和 group.csv 做差异分析”）。

---

### 5.5 文件查看与结果问答

- 直接要求查看数据文件（如“请你查看下 group_table.csv”“sample_info.csv 里有哪些分组”）
  会走只读预览：返回路径、列名、数据行数、前几行与低基数列取值分布（如各分组样本数），
  文件必须位于项目已授权的 `data_root` 内；不会误触发 `explore_data` 等分析技能。
- 询问已有结果（“哪些基因显著上调/下调”“富集最显著的前5条通路是什么”“有没有离群样本”）
  会基于项目记忆、产物预览（`artifact_previews`）与 `de_result`/`enrichment_result`/
  `gsea_result` 表格回答，不应重新运行分析；若问及已有图（如火山图）会返回现有产物路径。
- LLM 规划中引用的上游产物（如 `de_result` 路径 / `latest:de_result`）与已确认的项目记忆
  参数会自动接地为已确认值，不再重复追问；模型误把纯问句路由成技能调用时会被纠正为问答。

## 6. 内置技能参考

所有技能共享约定：核心参数校验由 `skill.md` frontmatter 驱动，输出文件必须满足声明的
schema（列名/数值类型/JSON required_keys/figure 非空）才会记录为 `Artifact`。
R 子进程默认使用确定性 locale（`LC_NUMERIC/LC_TIME/LC_COLLATE=C`），并在可用时保留
`LC_CTYPE=C.UTF-8`，因此支持中文分组名（如 `对照组` / `处理组`）与 UTF-8 数据。

### 6.1 `differential_expression` — 差异表达分析
- 触发示例：差异分析、differential、edger、limma、比较/对比两组
- 输入：`counts`（必需）、`group`（必需）
- 参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `contrast` | string（必需） | — | `A_vs_B`，logFC > 0 表示 A 相对 B 上调；支持中文/含 `. + / -` 的组名 |
| `method` | enum | `auto` | `auto` / `deseq2` / `edger` / `limma` |
| `expression_type` | enum | `counts` | `counts` / `tpm` / `fpkm` / `logcpm` / `other`；非 counts 强制 limma-trend 且 exploratory |
| `min_count` | number | `10` | 低表达过滤阈值 |
| `padj_cutoff` | number | `0.05` | 显著性阈值 |
| `lfc_cutoff` | number | `1.0` | \|log2FC\| 阈值 |
| `inference_type` | enum | `confirmatory` | `confirmatory` / `exploratory`（非 counts 强制 exploratory） |

- 产出：`de_result`（`outputs/DE_result.csv`）、`de_summary`（`outputs/de_summary.json`）、`volcano`（`outputs/volcano.png`）

### 6.2 `explore_data` — 数据质控与探索
- 触发示例：质控、QC、探索、PCA、数据质量、概览
- 输入：`counts`（必需）、`group`（必需）
- 参数：`top_variable_genes`（integer，默认 `500`）
- 产出：`sample_qc`（CSV）、`qc_summary`（JSON）、`pca`（PNG）

### 6.3 `visualize_de` — 差异结果可视化
- 触发示例：可视化、画图、top 基因、条形图
- 输入：`de_result`（必需，可自动继承上游产物）
- 参数：`top_n`（integer，默认 `20`）、`lfc_cutoff`（默认 `1.0`）、`padj_cutoff`（默认 `0.05`）
- 产出：`top_genes`（CSV）、`viz_summary`（JSON）、`top_genes_bar`（PNG）

### 6.4 `enrichment_analysis` — 过表达富集（ORA）

- 未提供 `gene_sets` 时：`gene_set_collection=auto` 会对真实人源基因符号/Ensembl ID 自动使用
  本地离线 GO BP 基因集（`org.Hs.eg.db + GO.db`，`gene_set_source=bundled_go_bp_gene_sets`）；
  g01–g50 演示 ID 继续使用内置演示集。可用 `go_bp` / `go_cc` / `go_mf` 指定 GO 本体，
  或用 `demo` 强制演示集；`direction` 默认 `all`（上下调一起）。

- 触发示例：富集、enrichment、pathway、通路、基因集、gmt、GO 分析
- 输入：`de_result`（必需）、`gene_sets`（可选 GMT；省略时使用内置演示基因集）
- 参数：`padj_cutoff`（默认 `0.05`）、`lfc_cutoff`（默认 `1.0`）、`direction`（`up`/`down`/`all`，默认 `up`）、`min_gene_set_size`（默认 `2`）、`max_gene_set_size`（默认 `500`）
- 产出：`enrichment_result`（CSV）、`enrichment_summary`（JSON）、`enrichment_plot`（PNG）

### 6.5 `gsea_prerank` — 预排序 GSEA（fgsea）

- 与 `enrichment_analysis` 相同：未提供 `gene_sets` 时 `gene_set_collection=auto` 会对真实
  人源基因自动构建离线 GO BP 基因集（`bundled_go_bp_gene_sets`），演示 ID 继续用演示集。

- 触发示例：GSEA、基因集富集、预排序、preranked
- 输入：`de_result`（必需）、`gene_sets`（可选 GMT；省略时使用内置演示基因集）
- 参数：`ranking_metric`（`signed_logp`/`logfc`，默认 `signed_logp`，即 `sign(logFC)*-log10(pvalue)`）、`min_gene_set_size`（默认 `2`）、`max_gene_set_size`（默认 `500`）、`padj_cutoff`（默认 `0.05`）
- 产出：`gsea_result`（CSV：`pathway,size,ES,NES,pvalue,padj,leading_edge`）、`gsea_summary`（JSON）、`gsea_plot`（PNG）

### 6.6 `sample_clustering` — 样本聚类与相关性热图
- 触发示例：样本聚类、聚类、cluster、样本相关、热图、heatmap
- 输入：`counts`（必需）、`group`（必需）
- 参数：`top_variable_genes`（默认 `500`）、`n_clusters`（默认 `2`）、`linkage`（`average`/`complete`/`ward.D2`，默认 `average`）
- 产出：`sample_correlation`（样本相关矩阵 CSV）、`sample_clusters`（CSV：`sample,group,cluster`）、`clustering_summary`（JSON）、`correlation_heatmap`（PNG）

### 6.7 `geo_series_matrix_extract` — GEO series matrix 确定性拆分
- 触发示例：series_matrix、GEO 数据、解析 GEO、拆分/拆表/拆解、提取表达矩阵
- 输入：`series_matrix`（必需，`.txt`/`.txt.gz`）、`annotation`（可选，两列样本-分组注释表，列名 `sample,group` 或恰好两列）
- 参数：`group_field`（可选 string，`!Sample_characteristics_ch1` 的字段名；不提供则不猜分组，只输出字段摘要）
- 产出：`counts`（`outputs/expression_matrix.csv`，第一列 `ID_REF`）、`sample_metadata`（CSV）、`characteristics_fields`（字段摘要 CSV）、`group`（可选，仅在提供 `group_field` 或 `annotation` 时生成）、`extract_summary`（JSON）
- 说明：只做格式解析与校验，不做归一化/探针映射；`counts` 与 `group` 产物可被下游 `explore_data` / `differential_expression` 按逻辑名自动继承。
- 续接：拆分完成且已生成 `group` 产物时，会自动为 `differential_expression` 准备待确认的后续任务（预填 `counts`/`group` 产物路径；若表达值不是非负整数，则推断 `expression_type=other` 并在提案中列出）；用户仍需给出 `contrast`（如“比较 A 和 B”，组名可含 `/`、`+`）并显式确认后才会执行。

---

## 7. 添加自定义技能

### 7.1 目录结构

```text
backend/skills/<skill_name>/
├── skill.md          # 唯一权威定义
├── lib/analysis.R    # 预置脚本（入口函数固定）
└── resources/        # 可选内置资源
```

启动或每次请求时自动扫描 `RDA_SKILLS_DIR` 下的技能目录，无需修改代码。

### 7.2 `skill.md` 格式

YAML frontmatter（机器契约）+ Markdown 正文（Agent 指令）。示例：

```markdown
---
name: my_skill
version: 0.1.0
language: r
description: >-
  One-line description of what this analysis does and when to use it.
triggers:
  - 关键词1
  - keyword2
entrypoint:
  file: lib/analysis.R
  call: run_my_skill
inputs:
  required: [counts]
  properties:
    counts:
      type: file
      description: "Gene-by-sample matrix."
params:
  required: [contrast]
  properties:
    contrast:
      type: string
      pattern: '^[A-Za-z0-9_.-]+_vs_[A-Za-z0-9_.-]+$'
      description: "A_vs_B; logFC > 0 means A up relative to B."
    top_n:
      type: integer
      default: 20
      description: "Number of top genes."
outputs:
  - artifact: my_result
    kind: table
    path: outputs/my_result.csv
    schema:
      columns: [gene, logFC]
      types: {gene: string, logFC: number}
  - artifact: my_summary
    kind: report
    path: outputs/my_summary.json
    schema:
      required_keys: [n_genes]
  - artifact: my_plot
    kind: figure
    path: outputs/my_plot.png
dependencies:
  r_packages: [ggplot2]
validation:
  min_rows: 1
---

# my_skill

## 何时使用
...

## 必须澄清的问题
...

## 产出
...

## 结果解读
...

## 注意事项
...
```

字段说明：

- `name`：技能名（同时作为原生工具函数名，仅允许字母/数字/下划线/连字符）
- `version`、`language`：`r`（当前 runner 只执行 R；合约解析支持 `r`/`python`）
- `description`：简短描述，用于 LLM 工具选择与检索
- `triggers`：无 LLM 规则模式的关键词列表；也参与日志/调试
- `entrypoint.file` / `entrypoint.call`：相对技能目录的脚本文件与入口函数名
- `inputs` / `params`：`required` 列表 + `properties`（`type`：string/number/integer/boolean；参数支持 `enum`、`pattern`、`default`、`description`）
- `outputs`：每个产物的 `artifact`（逻辑名）、`kind`（`table`/`figure`/`report`/`log`/`other`）、`path`（相对 workspace 的输出路径，不可 `..` 或绝对路径）及 `schema`（table 的 `columns`/`types`；report JSON 的 `required_keys`）；可选产物加 `required: false`（缺省时跳过，存在时仍按 schema 校验）
- `dependencies` / `validation`：可选元数据

旧格式 `skill.yaml` 仍兼容（无 Markdown 正文），但建议统一使用 `skill.md`。

### 7.3 脚本契约

`lib/analysis.R` 必须定义入口函数：

```r
run_my_skill <- function(inputs, params, output_dir) {
  # inputs$counts / params 已由执行器解析：
  # - inputs 中为相对 workspace 的路径，可用 file.path(Sys.getenv("RDA_WORKSPACE"), inputs$counts)
  #   或自行解析相对/绝对路径
  # - params 已合并默认值并完成类型/enum/pattern 校验
  df <- read.csv(if (grepl("^(/|[A-Za-z]:)", inputs$counts)) inputs$counts
                 else file.path(Sys.getenv("RDA_WORKSPACE"), inputs$counts))
  # ... 分析并写出 output_dir 下声明的文件 ...
  write.csv(res, file.path(output_dir, "my_result.csv"), row.names = FALSE)
  jsonlite::write_json(list(n_genes = nrow(res)),
                       file.path(output_dir, "my_summary.json"),
                       auto_unbox = TRUE)
  png(file.path(output_dir, "my_plot.png"), width = 1000, height = 800)
  barplot(res$logFC)
  dev.off()
}
```

要求：
- 只把文件写到 `output_dir` 下的声明输出路径；
- 输出必须通过 schema 校验（表列名与数值列、JSON required_keys、figure 非空），否则任务失败；
- 核心统计应确定性、可重复；路径解析不得越出 workspace；
- 建议把错误信息写得可读（会进入任务日志/错误提示）。

### 7.4 验证新技能

```bash
# 在 Python 中直接执行技能端到端（参考 tests/test_advanced_skills_e2e.py）
cd /root/r_agent/RDA/backend
.venv/bin/python - <<'PY'
from app.skills.registry import discover
reg = discover("skills")
print(reg.names())
print(reg.get("my_skill").instructions[:200])
PY

# 通过 CLI 自然语言触发
.venv/bin/python -m app.cli --project demo --message "做 my_skill"
```

---

## 8. HTTP API 参考

基础路径：`/api/v1`。请求/响应均为 JSON（下载接口返回文件流）。

### 8.1 主要端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 服务与数据库健康状态 |
| GET | `/skills` | 列出技能（名称、版本、描述、inputs、params、outputs） |
| POST | `/projects` | 创建项目 `{name, description?, data_root?}` |
| GET | `/projects` | 项目列表 |
| GET | `/projects/{id}` | 项目详情 |
| GET | `/projects/{id}/files` | 发现项目数据文件（角色/列名/格式） |
| POST | `/projects/{id}/chat` | 项目级对话入口（`message` / `confirm` / `cancel`） |
| GET | `/projects/{id}/messages` | 项目消息历史（可选 `?limit=N`） |
| GET | `/projects/{id}/context` | 项目级上下文记忆 |
| GET | `/projects/{id}/artifacts` | 项目产物列表 |
| GET | `/projects/{id}/tasks` | 项目任务列表 |
| POST | `/tasks` | 创建任务 `{project_id, title, analysis_type?}` |
| GET | `/tasks/{id}` | 查询任务 |
| POST | `/tasks/{id}/execute` | 直接执行技能（底层接口，不经过对话） |
| POST | `/tasks/{id}/chat` | 任务级对话（M3 子集，`action=confirm_run` 确认） |
| GET | `/tasks/{id}/messages` | 任务消息 |
| GET | `/tasks/{id}/context` | 任务上下文 |
| GET | `/tasks/{id}/artifacts` | 任务产物 |
| GET | `/tasks/{id}/artifacts/{artifact_id}/download` | 下载产物文件 |

### 8.2 项目对话接口

请求体（`POST /api/v1/projects/{id}/chat`）：

```json
{
  "content": "比较 treated 和 control 做差异分析，用 edger",
  "action": "message",
  "attachments": {"counts": "/abs/counts.csv", "group": "/abs/group.csv"},
  "skill": null
}
```

- `action`：`message`（默认，自然语言）/ `confirm`（确认待执行方案）/ `cancel`（取消）
- `attachments`：本轮显式附件，键必须属于技能 inputs；路径必须在白名单内
- `skill`：可选，显式指定技能（跳过意图识别）

响应关键字段：

```json
{
  "project_id": "...",
  "state": "awaiting_execution_approval",
  "intent": "run_analysis",
  "action": "message",
  "skill": "differential_expression",
  "task_id": "...",
  "assistant": {"role": "agent", "message_type": "approval_request", "content": "..."},
  "missing_fields": [],
  "question": null,
  "proposal": {
    "skill": "differential_expression",
    "inputs": {"counts": "/abs/counts.csv", "group": "/abs/group.csv"},
    "params": {"contrast": "treated_vs_control", "method": "edger"},
    "defaults_applied": ["min_count", "padj_cutoff", "lfc_cutoff"]
  },
  "context": [],
  "execution": null,
  "artifacts": [],
  "degraded": true,
  "note": "LLM disabled; used rule-based planning"
}
```

常见 `state`：`idle`、`interview`（等待用户回答缺失/确认参数）、
`awaiting_execution_approval`（提案待确认）、`completed`、`failed`、`cancelled`。
`degraded=true` 表示未使用 LLM 或发生了显式降级（看 `note`）。

### 8.3 curl 完整示例

```bash
BASE=http://127.0.0.1:8000/api/v1

# 1) 创建项目
PID=$(curl -s -X POST $BASE/projects -H 'Content-Type: application/json' \
  -d '{"name":"demo","data_root":"/abs/data"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# 2) 查看发现的数据文件
curl -s $BASE/projects/$PID/files

# 3) 发起差异分析
curl -s -X POST $BASE/projects/$PID/chat -H 'Content-Type: application/json' \
  -d '{"content":"比较 treated 和 control 做差异分析，用 edger","action":"message"}'

# 4) 确认执行
curl -s -X POST $BASE/projects/$PID/chat -H 'Content-Type: application/json' \
  -d '{"action":"confirm"}'

# 5) 基于上游产物继续：GSEA
curl -s -X POST $BASE/projects/$PID/chat -H 'Content-Type: application/json' \
  -d '{"content":"用 GSEA 做基因集富集分析","action":"message"}'
curl -s -X POST $BASE/projects/$PID/chat -H 'Content-Type: application/json' \
  -d '{"action":"confirm"}'

# 6) 查看产物并下载 de_result
curl -s $BASE/projects/$PID/artifacts
curl -s -OJ "$BASE/tasks/<task_id>/artifacts/<artifact_id>/download"
```

### 8.4 底层直接执行

绕过对话直接执行技能（适合集成/测试）：

```bash
curl -X POST $BASE/tasks/<task_id>/execute \
  -H 'Content-Type: application/json' -d '{
    "skill": "differential_expression",
    "inputs": {"counts": "/abs/counts.csv", "group": "/abs/group.csv"},
    "params": {"contrast": "treated_vs_control", "method": "edger"}
  }'
```

响应包含 `ok`、`exit_code`、`params`、`inputs`、`input_hashes`、`summary`、`artifacts`、
`workspace`、`stdout`、`stderr`。

---

## 9. 数据目录与状态

- SQLite 数据库：`<RDA_DATABASE_URL>`（默认 `backend/data/rda.db`），保存项目、任务、对话、
  项目/任务上下文记忆、产物、血缘与（声明中的）审批/执行表。
- 执行工作区按 **分析项目** 组织（同一项目多次 task/运行共享同一结果目录）：

```text
<data_dir>/workspaces/<project_id>/
├── outputs/                 项目级分析结果（按技能归类）
│   └── <skill>/
│       └── DE_result.csv ...  最近产物的稳定路径；同名但内容不同的重跑会带 run_id 后缀
├── logs/                    每个技能最近一次执行日志 <skill>.log
└── _runs/                   每次运行的技术存档（不可变，保证血缘可追溯）
    └── <run_id>/
        ├── inputs/          复制进的输入文件（带哈希，不改动原始数据）
        ├── scripts/         自动生成的薄 I/O 胶水 run.R 与 run_spec.json
        ├── logs/            本次执行日志 run.log
        └── outputs/         本次技能原始产物
```

- 产物记录（`Artifact`）指向项目级 `outputs/<skill>/` 下的文件；下载接口仅允许访问
  `<data_dir>/workspaces` 内的文件。同名产物若来自不同内容的运行，会以 `<name>_<run_id>`
  版本化保存，不会覆盖旧产物。
- 项目上下文通过 `ProjectContext` / `ProjectMessage` 等持久化，支持跨任务继承与重启恢复。

---

## 10. 安全边界与诚实声明

- **本地单用户**：无登录/权限/多租户隔离，默认只监听 `127.0.0.1`，不建议直接暴露公网。
- **路径白名单**：以项目在对话中确认的数据存储路径作为授权根目录；附件/技能输入路径校验在
  白名单内，技能工作区隔离，产物下载限制在工作区。
- **确认不是审批**：执行前需要用户显式确认提案，但执行记录**未写入**
  `Execution`/`ApprovalRecord`，仅记录 `Artifact` 与 `ProvenanceRecord`
  （`confirmed_by=user_turn`）；不能宣称不可篡改审计。
- **核心统计来自技能库**：LLM 不生成/修改 R 分析代码，只做意图规划、字段抽取和结果解读；
  LLM 解读要求仅基于结构化摘要/产物预览，不捏造数据。
- **环境可复现性**：尚未生成 `renv.lock`；R 运行时镜像构建在当前环境因网络未通过；
  宿主缺少 `DESeq2` 时 `method=auto` 走 edgeR/limma。
- **演示数据**：`enrichment_analysis` / `gsea_prerank` 省略 `gene_sets` 时使用内置
  demo GMT，仅用于演示/测试，正式分析请提供真实 GMT。
- **用途**：科研数据分析辅助，不适用于临床诊断决策；健康检查不代表分析结果可信。

---

## 11. 测试与验证

```bash
# 后端全量测试（当前 161 项，包含真实 Rscript 端到端、项目对话、原生工具调用、CLI）
cd /root/r_agent/RDA/backend
.venv/bin/python -m pytest -q

# 指定测试
.venv/bin/python -m pytest tests/test_native_tool_calling.py -q
.venv/bin/python -m pytest tests/test_advanced_skills_e2e.py -q
.venv/bin/python -m pytest tests/test_cli.py -q

# 前端类型检查与生产构建
cd /root/r_agent/RDA/frontend
npm run build
```

---

## 12. 常见问题排查

| 现象 | 原因与处理 |
|---|---|
| `input 'xxx' is outside allowed data roots`（HTTP 403） | 输入/附件路径不在项目已确认的数据存储目录内；在对话中确认/更新数据目录，或把数据放在该目录中 |
| 找不到技能 / `/api/v1/skills` 为空 | 确认在 `backend/` 目录启动（默认 `RDA_SKILLS_DIR=./skills`），或设置绝对路径 `RDA_SKILLS_DIR` |
| 响应 `degraded=true` | 未配置 LLM（规则模式）或发生了降级；查看 `note`，配置 `RDA_LLM_PROVIDER/BASE_URL/MODEL` 后重试 |
| LLM 已配置但 `note` 提示 tool calling failed | 该模型/服务不支持原生工具调用，自动降级 JSON/规则；可换支持 function calling 的模型 |
| 追问缺失参数不结束 | 补充缺失字段或发送确认（如追问 `contrast` 时回复“确认”/“是”）；也可显式传 `attachments` |
| R 执行失败 | 查看响应的 `stderr`/任务日志；检查 R 包 `edgeR`/`limma`/`fgsea`/`pheatmap`/`jsonlite` 与数据格式 |
| 输出契约校验失败 | 检查脚本是否写全了 `skill.md` 声明的输出路径、CSV 列名/数值类型与 JSON required_keys |
| 前端页面请求 404 / 连不上 | 前端 dev 代理目标是 `127.0.0.1:8000`；确认后端跑在 8000 端口 |
| 重启后状态丢失 | 检查 `RDA_DATABASE_URL` 与 `RDA_DATA_DIR` 是否稳定（未被临时目录替换） |
| 端口上有旧进程 | 用 `ps aux | grep uvicorn` 确认运行的是新代码进程，重启服务 |

---

更多架构背景见 `project.md` 与 `docs/superpowers/`；技能实现见 `backend/skills/*/skill.md`。
