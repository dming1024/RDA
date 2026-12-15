# R Agent 开发框架与设计文件（v3.0）

> 目标：构建一个基于 R 代码、通过终端命令行交互的数据分析 Agent。
> 通过可扩展的 `skill_name/skill.md + user_guide.md + examples/` 结构来组织和沉淀分析技能。
>
> **版本演进**
> - **v1.0（原稿）**：确立「技能库 + 工作区契约 + 澄清访谈」三大支柱，LLM 决策 / R 计算的职责分层。
> - **v2.0（第一轮审阅）**：补齐六个工程缺口——上下文三层加载、执行守卫、pre-flight 数据体检、artifact 数据契约与 manifest 血缘、体系化错误恢复、参数继承与交互式决策点。
> - **v3.0（本轮，自包含）**：修复 v2 自身引入的新风险与实现卡点——manifest 原子写入与并发、stale 传播算法、示例加载的结构化触发、守卫误杀/漏杀治理、检查点参数变更一致性、体检模板库、artifact 级参数继承、错误模式配置化、验收容差标准化、进度回显机制；并新增「确定性优先」原则、技能版本兼容性、依赖拓扑检测、日志轮转、多语言文档、环境变量覆盖等条目。
>
> v3.0 是**自包含**文档，无需回看 v1/v2。完整变更对照见附录 F。

---

## 0. 一句话理解这个系统

这个 Agent 的本质，不是"一个会写 R 代码的 ChatGPT"，而是：

> **一套「技能库 + 工作区契约 + 澄清访谈 + 执行守卫」驱动、以确定性代码为骨架、以 LLM 为决策器的 R 分析执行器。**

- **技能库**：每套分析方法（差异分析、富集、WGCNA…）是一份"机器可读的操作手册"。
- **工作区契约**：Agent 和 R 之间的"握手协议"——两者都读写同一批文件，谁都不依赖看不见的内存。
- **澄清访谈**：分析前的"问诊"环节，把模糊指令变成可执行、可复现的参数。
- **执行守卫**：体检、超时、路径边界、错误恢复——保证 LLM 生成的代码在受控范围内运行。

前两样是地基，后两样是承重墙。地基打对，加技能是"往库里塞一个包"；承重墙立住，塞进来的包才不会把房子压塌。

**v3 的关键认知升级**：Agent 的可靠性不来自"LLM 更聪明"，而来自**把尽可能多的环节从 LLM 手里拿走**，交给模板、规则、确定性代码。LLM 只在真正需要判断的地方出场（选方法、解读结果、修代码）。这条认知固化为原则 6。

---

## 1. 核心原则（六条，贯穿始终）

### 原则 1：`skill.md` 是给 LLM 看的机器指令，不是给人看的说明书

三种文件分工必须严格：

| 文件 | 读者 | 内容 | 类比 |
|---|---|---|---|
| `skill.md` | **LLM（Agent）** | 何时启动、顺序步骤、参数决策树、必须澄清的问题、产出契约、错误处理 | "程序的主流程 + SOP" |
| `examples/` | **LLM（few-shot 素材）** | 输入示例 → 期望输出示例（一段段真实对话或 R 代码片段） | "参考答案集" |
| `user_guide.md` | **人** | 这个分析是什么、适合什么场景、结果怎么解读 | "产品说明书" |

> 关键：`skill.md` 里不要写"WGCNA 是一种…"这种科普段落。要写"当用户说 WGCNA 时，先做 A，再问 B，若 C 则选 D"。

### 原则 2：文件系统是唯一的状态契约，禁止依赖 R 内存

Agent 运行时，绝不能假设"上一次 R 里还存着那个 `dds` 对象"或"那个变量还在"。

- 每一次 R 脚本运行都应该是**从文件读入、写到文件**。
- 中间结果（矩阵、DE 结果表、富集结果、图）全部落盘到工作区。
- Agent 靠"读文件 → 判断下一步"来维持长流程，而不是靠"记住上次的变量"。

### 原则 3：生信分析必须"先澄清，后执行"

很多生信分析有隐性前提，做错了不会报错，只会静默地错（例如 DE 分析的对比方向反了、WGCNA 没选对 power）。所以：

> **Agent 在跑重活之前，必须先完成"澄清访谈"，把参数问清楚并回显确认，再执行。**

但澄清有边界（详见 §6）：**同一项目内已确认的参数自动继承，不重复盘问**；访谈最多 2 轮，超过则收敛为"默认方案 + 一次性确认"。

### 原则 4：先体检，后执行（数据校验是硬闸）

澄清访谈解决"参数对不对"，数据体检解决"数据配不配得上参数"。生信最大的静默错误来源往往不是参数，而是数据本身：counts 矩阵里混着小数、分组表的样本名和矩阵列名差一个字符、某组只有 1 个样本。**任何分析脚本执行前，必须先跑 pre-flight 体检脚本**（见 §7），体检不通过则带着诊断信息回到澄清环节。

### 原则 5：一切执行有守卫，一切产物有血缘

- **守卫**：LLM 生成的 R 代码在受控环境执行——超时上限、工作区路径白名单、危险模式检查（见 §11）。不假设生成代码永远正确。
- **血缘**：工作区里的每个产物文件，都能回答"哪个脚本、什么参数、什么环境生成的"（manifest，见 §5）。这是可复现性、断点续跑、技能对接的基础。

### 原则 6：确定性优先（v3 新增，全局设计准绳）

> **能用模板、规则表、确定性代码解决的环节，一律不交给 LLM。**

LLM 的输出是概率性的；凡是要求"每次都一样"的环节，都必须由代码兜住。本框架中已按此原则重新设计的部分：

| 环节 | v2 做法（依赖 LLM） | v3 做法（确定性） |
|---|---|---|
| 体检脚本生成 | LLM 按 schema 描述现写 R 代码 | **模板库**填参（§7.2） |
| 示例选择 | LLM 判断"最相关"的 example | **结构化 trigger 字段**按阶段索引（§10.1） |
| 错误分类 | LLM 读 stderr 自行归类 | **`error_patterns.yaml`** 正则映射（§11.1、附录 D） |
| 危险代码检测 | 无 / LLM 自查 | **黑名单 + 高风险技能白名单**双模静态扫描（§11.2） |
| 验收判定 | 人工看结果 | **三类容差断言脚本**（§14.2） |
| 进度回显 | LLM 解析 stdout | **进度文件**轮询（§11.4） |

LLM 保留的职责只有四类：**意图路由、方法决策、代码修复、结果解读**。其余全部确定性化。

---

## 2. 系统架构（三层 + 三条贯穿机制）

```
┌──────────────────────────────────────────────────────────┐
│  交互层：CLI（终端命令行 / 对话式 REPL）                      │
│   - 解析用户意图 → 路由（上下文优先，见 §10.3）              │
│   - 澄清访谈（问参数、回显、确认、参数继承）                  │
│   - 展示结果摘要 / 引导查看产出文件 / 长任务进度回显          │
│   - SIGINT 优雅中断 → 保存 session → 支持『继续』            │
└──────────────────────┬───────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────┐
│  编排层：Agent 核心（LLM + 确定性代码）                      │
│   - Skill Manager：三层加载（L0 索引/L1 正文/L2 示例）      │
│                    依赖拓扑检查 / 版本兼容性校验             │
│   - Executor：模板填参 → 守卫检查 → Rscript 执行            │
│               → manifest 原子登记                          │
│   - State Manager：工作区 / manifest / session 读写         │
│   - Recovery：错误模式匹配 → 有限自动修复 → 降级报告          │
└──────────────────────┬───────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────┐
│  执行层：R 运行时（Rscript 子进程）                          │
│   - 每个分析 = 一段可复现的 R 脚本                           │
│   - 统一 source ra_runtime.R（路径/日志/进度/sessionInfo）   │
│   - 输入输出指向工作区文件；产物登记进 manifest              │
└──────────────────────────────────────────────────────────┘

  贯穿机制 ①：数据体检（pre-flight）——插在"澄清确认后、执行前"
  贯穿机制 ②：执行守卫（guard）——包住每一次 Rscript 调用
  贯穿机制 ③：血缘登记（manifest）——每一次成功执行后原子写入
```

**职责边界（重要）**：

- LLM 负责"**决策**"（选哪个方法、下一步做什么、参数对不对、报错后怎么修）。
- R 负责"**计算**"（读数据、跑模型、写结果）。
- 确定性代码负责"**约束**"（体检、守卫、血缘、路由索引、错误分类、验收）。
- 不要让 LLM 直接心算统计结果，不要让 R 脚本里写死业务决策，也不要把可规则化的判断交给 LLM。

---

## 3. Skill 包规范

### 3.1 目录结构

```
skills/
└── differential_expression/
    ├── skill.md              # 机器可读指令（核心）
    ├── user_guide.zh.md      # 给人看的说明（中文）
    ├── user_guide.en.md      # 可选：英文版（见 §3.7）
    ├── templates/            # 可选：本技能专属 R 脚本模板（见 §7.2 同理）
    │   └── de_deseq2.R.tmpl
    └── examples/
        ├── deseq2_input_expected.R     # 示例：DESeq2 标准流程片段
        ├── limma_voom_chat.md          # 示例：一段澄清对话
        └── edgeR_result_interpret.md   # 示例：结果解读话术
```

### 3.2 `skill.md` 的强制结构（frontmatter + 八区块，缺一不可）

frontmatter 字段是**机器可读的路由与校验依据**，不是给人看的注释。v3 在 v2 基础上新增 `risk_level`、`doc_lang`、`changelog`、`breaking`，并把 `requires` 升级为带版本约束的对象、把「示例索引」从正文区块提升为 frontmatter 结构化字段（原因见 §10.1）。

```markdown
---
name: differential_expression          # 技能唯一 ID（小写下划线）
description: 差异表达分析（limma/edgeR/DESeq2） # 一行，LLM 用于意图匹配
keywords: [差异分析, DE, limma, edger, deseq2, 差异表达, DEG]
version: 1.1.0                         # 语义化版本（见 §3.5）
changelog:                             # 版本变更记录（新增）
  - version: 1.1.0
    date: 2026-11-04
    changes: "outputs_contract 增加 meta.contrast；体检项增加整数性检查"
    breaking: false                    # true 时下游技能必须复核
dependencies:                          # 需要预装的 R 包（含最低版本，可选）
  - limma
  - edgeR
  - DESeq2
requires: []                           # 前置技能，带版本约束：
                                       # - {name: differential_expression, version: ">=1.1.0"}
risk_level: low                        # low | medium | high（决定守卫模式，见 §11.2）
doc_lang: [zh]                         # user_guide 提供的语言（见 §3.7）
inputs_required:                       # 声明本技能需要什么输入（供体检与路由）
  - name: counts_matrix
    type: file                         # file | artifact（上游产物）
    template: counts_matrix            # 体检模板名（见 §7.2）
    schema: "行=基因，列=样本，整数矩阵"
  - name: sample_group
    type: file
    template: sample_group
    schema: "列: sample, group"
outputs_contract:                      # 标准产物契约（下游技能按此对接）
  - artifact: de_result                # 产物逻辑名（跨技能引用用这个，不用文件名）
    file: work/DE_result.csv
    schema:
      columns: [gene, logFC, pvalue, padj]
      types: {gene: str, logFC: float, pvalue: float, padj: float}
    meta:                              # 随产物记录的关键语义
      contrast: "treated_vs_control"   # 对比方向必须随产物落盘
      method: DESeq2
timeout_hint: 600                      # 建议超时（秒），覆盖全局默认值
memory_hint_mb: 4096                   # 建议内存上限（可选）
interactive_checkpoints: []            # 交互式决策点（见 §6.5）
examples_index:                        # 结构化示例索引（v3：从正文移入 frontmatter）
  - file: examples/limma_voom_chat.md
    trigger: clarify                   # clarify | generate_code | interpret | recover
    note: 澄清对话节奏
  - file: examples/deseq2_input_expected.R
    trigger: generate_code
    note: 代码风格与落盘写法基准
  - file: examples/edgeR_result_interpret.md
    trigger: interpret
    note: 结果解读话术
---

## 1. 何时启动（Trigger）
用户提出"找差异基因 / DE / 差异分析 / 哪些基因变了"等意图时启动。

## 2. 必须澄清的问题（Clarification）
- 输入数据类型：counts 还是连续表达？有无实验设计（design）？
- 分组/对比方向：谁 vs 谁（必须明确 order）？
- 期望的方法：limma / edgeR / DESeq2，还是"你帮我推荐"？
（已在本项目确认过的参数自动继承，见 §6.3）

## 3. 执行步骤（Steps）
1. 检查工作区有无现成的表达矩阵和分组信息（查 manifest，见 §5.2）。
2. 若缺失，先引导用户提供 counts 文件和样本分组表。
3. 跑 pre-flight 数据体检（§7），不通过则带诊断回到澄清。
4. 根据数据特征 + 用户偏好选方法（决策树见下），回显确认。
5. 生成 R 脚本（优先用 templates/ 模板填参），写入 scripts/。
6. 守卫检查（§11.2）→ Rscript 执行 → 读运行日志。
7. 校验产物 schema → 原子登记 manifest（§5.3）→ 给出摘要。

## 4. 方法选择决策树（Decision Tree）
- 原始 counts（整数、稀疏、有 replicate）→ DESeq2（RNA-seq 首选）
- counts 且要跑得稳 → edgeR
- 连续表达值 / 微阵列 / 需要 limma-trend → limma + voom
- 用户已明确指定 → 按用户指定

## 5. 产出规范（Outputs）
以 frontmatter 的 outputs_contract 为准；正文只写人能看懂的补充说明。

## 6. 错误处理（Error Handling）
- 报错"design not full rank"→ 检查分组是否两两共线、是否有空组。
- padj 全为 NA → 样本量不足或过滤过度，提示用户。
（系统级错误分类与重试策略见 §11.1，此处只写本技能特有的诊断知识；
  可机器匹配的模式请登记到 error_patterns.yaml，见附录 D）

## 7. 结果解读话术（Interpretation）
- 用 padj < 0.05 且 |logFC| > 1 说"显著差异"，并提示阈值可调。

## 8. 补充说明（Notes）
- 本技能特有的坑、性能提示、与其他技能的衔接注意事项。
```

> **v3 变更说明**：v2 的第 8 区块是「示例索引」，v3 将其提升为 frontmatter 的 `examples_index` 结构化字段，第 8 区块改为自由「补充说明」。原因：示例加载时机需要被 Executor **按阶段程序化索引**，写在正文里 LLM 每次都要重新解析，既费 token 又不可靠（详见 §10.1）。

### 3.3 `examples/` 的两种用途

- **`*_chat.md`**：一段真实的"用户提问 → Agent 澄清 → Agent 执行 → 回显"对话。供 LLM 做 few-shot，学习该技能的交互节奏。
- **`*_input_expected.R`**：一段规范的 R 代码片段（输入长什么样、输出长什么样）。供 LLM 生成 R 代码时仿照其风格、包调用方式、落盘写法。

每个 example 必须在 `examples_index` 中登记 `trigger`，未登记的 example **不会被加载**（避免无效上下文占用）。

### 3.4 技能间数据契约（多技能编排的粘合剂）

「DE 结果 → 富集分析」是最高频链路。契约规则：

1. **上游技能**在 frontmatter `outputs_contract` 里声明产物：逻辑名（`artifact: de_result`）+ 文件路径 + schema + 语义 meta（如对比方向）。
2. **下游技能**在 `inputs_required` 里声明依赖：`type: artifact, artifact: de_result`。
3. **Skill Manager** 在启动下游技能前，先查工作区 `manifest.json`：该 artifact 是否存在、schema 是否匹配、语义是否兼容（例如富集分析要求 meta 里有 contrast）、是否被标记 stale。缺失或 stale 则引导用户先跑上游，或提供文件。
4. 下游脚本**只按 schema 读列名**，不猜格式；对不上即报数据类错误（§11.1）。

这样，技能库的增长是"插件式"的：新技能只要声明吃哪些 artifact、吐哪些 artifact，就能自动接入已有链路，无需改 Agent 主体。

### 3.5 技能版本与兼容性（v3 新增）

技能库会长期演进，下游技能必须能感知上游变更。规则：

- **版本号**：语义化 `MAJOR.MINOR.PATCH`。
  - `MAJOR`：`outputs_contract` 的 artifact 名或 schema 列发生不兼容变更 → `breaking: true`。
  - `MINOR`：新增可选产物、新增体检项、扩充决策树。
  - `PATCH`：文案、示例、错误处理条目修订。
- **依赖声明**：下游用 `requires: [{name: differential_expression, version: ">=1.1.0"}]` 表达约束。
- **启动校验**：Skill Manager 建 L0 索引时校验所有 `requires` 的版本约束；不满足 → 启动报错并指明"技能 X 要求 Y>=1.1.0，当前 Y=1.0.0"。
- **breaking 变更流程**：上游标 `breaking: true` 时，Skill Manager 列出所有依赖它的下游技能，要求逐个复核并在其 `changelog` 中记录适配动作。**未复核的下游技能在索引中标记 `compat_unverified`，被路由命中时向用户提示风险。**

### 3.6 技能依赖拓扑与循环检测（v3 新增）

`requires` 可能形成链（生存分析 → DE → 预处理）甚至环。规则：

- 启动时用 DFS 对技能依赖图做**拓扑排序**；检测到环 → **启动失败**，打印完整环路径（`A → B → C → A`），要求人工拆解。
- 拓扑序同时决定**依赖预检顺序**：启动下游技能前，按拓扑序自底向上检查每一层的 artifact 是否就绪。
- `requires` 只表达"逻辑前置"，不表达"自动执行"。Agent **不会**因为用户点了富集分析就自动去跑 DE；它会提示"缺少 de_result，是否现在执行差异分析？"，由用户确认。

### 3.7 多语言文档（v3 新增，可选）

- 命名规范：`user_guide.zh.md` / `user_guide.en.md`；仅有一种语言时可保留 `user_guide.md`（视为默认语言）。
- frontmatter `doc_lang: [zh, en]` 声明已提供的语言。
- CLI 按 `config.yaml` 的 `ui.language` 选择；缺失时回退到 `doc_lang` 的第一项，再回退 `user_guide.md`。
- **`skill.md` 不做多语言**：它是给 LLM 的指令，单份维护，避免中英两份漂移不一致。

---

## 4. 工作区契约（文件系统即状态）

### 4.1 目录结构

每个分析任务建一个工作区目录，结构与文件名固定。Agent 和 R 都遵守这个契约：

```
workspace/<project_id>/
├── inputs/            # 用户上传/提供的原始数据（rds、csv、tsv、counts...）
├── scripts/           # 每一步生成的 R 脚本（可复现、可审计）
│   ├── 00_preflight.R
│   ├── 01_preprocess.R
│   ├── 02_de_analysis.R
│   └── 03_visualization.R
├── work/              # 中间结果（Agent 内部读，不进最终交付）
│   ├── counts.rds
│   ├── DE_result.csv
│   ├── enrichment_result.csv
│   ├── validation_report.json    # 体检报告（§7）
│   └── .progress.json            # 进度文件（§11.4，点号前缀=运行时临时态）
├── outputs/           # 最终交付物（图、表、报告），给用户看
│   ├── volcano.png
│   └── report.md
├── logs/              # 运行日志（stdout/stderr、sessionInfo、耗时、守卫记录）
│   ├── 02_de_analysis.log
│   ├── 02_de_analysis.sessionInfo.txt
│   ├── 02_de_analysis.exec.json      # 执行快照（§11.2）
│   └── guard_reject.log              # 守卫拒绝记录（JSONL，§11.2）
├── manifest.json      # 数据血缘（§5.2）
├── manifest.lock      # 血缘写入锁文件（§5.3）
└── session.json       # 会话元信息（§8）
```

### 4.2 关键规则

1. **每个 `scripts/*.R` 脚本必须独立可跑**：开头从 `inputs/` 或 `work/` 读，结尾写到 `work/` 或 `outputs/`，不依赖上一个脚本留在内存里的变量。
2. **`outputs/` 只放最终交付物**，中间产物一律进 `work/`。
3. **Agent 想判断"下一步做什么"时，永远去读 `work/` 的文件和 `manifest.json`，而不是回忆。**
4. **每个脚本执行完，stdout/stderr 与 `sessionInfo()` 落盘到 `logs/`**——这是排错与复现的第一现场。
5. **脚本内禁止 `setwd()`**：所有路径由 Agent 以工作区根目录为基准注入（守卫会静态检查，见 §11.2）。
6. **所有生成的脚本第一行统一 `source("<abs>/agent/runtime/ra_runtime.R")`**：该文件提供路径解析、日志、进度写入、sessionInfo 落盘等公共能力（见 §11.4），保证行为一致。
7. **点号前缀文件（`.progress.json`）是运行时临时态**，不进 manifest、不算产物、可随时删除重建。

### 4.3 日志与轮转（v3 新增）

长项目的 `logs/` 会无限膨胀，必须治理：

| 日志类型 | 轮转策略 | 实现 |
|---|---|---|
| Agent 主日志 `~/.r_agent/agent.log` | 单文件 10MB × 保留 5 份 | Python `RotatingFileHandler` |
| 工作区脚本日志 `logs/*.log` | 不轮转，但按项目归档；项目 `archive` 时整体压缩为 `logs.tar.gz` | State Manager |
| 守卫拒绝日志 `guard_reject.log` | JSONL 追加，超过 1000 行时截断保留最近 500 行 | guard.py |
| 执行快照 `*.exec.json` | 每次执行一个文件，随项目归档 | executor.py |

规则：**工作区内日志默认保留最近 50 次执行**，超出时删除最旧的（但 `manifest.json` 引用的日志永不删除，保证血缘可追溯）。

---

## 5. 状态与血缘

### 5.1 三类状态，分开存

| 状态 | 存哪里 | 内容 | 用途 |
|---|---|---|---|
| **任务内状态** | 工作区 `/work`、`/scripts` | 中间结果文件、已跑脚本 | 长流程的记忆（真正的"记忆"靠文件） |
| **会话元信息** | `session.json` | 当前项目、已确认参数、当前步骤、待决检查点 | Agent 判断"现在到哪一步了" |
| **数据血缘** | `manifest.json` | 每个产物的生产者、参数、环境、上下游 | 技能对接、断点续跑、复现、失效传播 |

### 5.2 `manifest.json`（数据血缘登记表）

每次 R 脚本成功执行后，Executor 自动追加一条产物记录：

```json
{
  "schema_version": 3,
  "project_id": "proj_20261104_diff",
  "artifacts": [
    {
      "id": "de_result@a3f9c2",
      "artifact": "de_result",
      "file": "work/DE_result.csv",
      "producer_skill": "differential_expression",
      "skill_version": "1.1.0",
      "producer_script": "scripts/02_de_analysis.R",
      "script_sha256": "a3f9c2...",
      "params": {"method": "DESeq2", "contrast": "treated_vs_control", "padj_cutoff": 0.05},
      "params_hash": "7b1e...",
      "env": {"r_version": "4.3.2", "key_packages": {"DESeq2": "1.42.0", "edgeR": "3.44.0"}},
      "schema": {"columns": ["gene", "logFC", "pvalue", "padj"], "rows": 18544},
      "meta": {"contrast": "treated_vs_control", "method": "DESeq2"},
      "created_at": "2026-11-04T14:32:11+08:00",
      "elapsed_sec": 47.3,
      "upstream": ["inputs/counts.csv", "inputs/sample_group.csv"],
      "upstream_artifact_ids": [],
      "log": "logs/02_de_analysis.log",
      "stale": false,
      "stale_reason": null,
      "superseded_by": null
    }
  ]
}
```

字段说明（v3 新增字段加粗）：

- **`id`**：`<artifact>@<params_hash 前 6 位>`，全局唯一，是 DAG 的节点标识。同一 artifact 不同参数会产生不同 id，**旧记录不删除**，只标 `superseded_by`。
- **`params_hash`**：`sha256(canonical_json({skill, skill_version, params, upstream_artifact_ids}))`。canonical_json = 键排序 + 无空格分隔符。**这是 stale 传播的判定依据**（§5.4）。
- **`upstream_artifact_ids`**：上游产物的 `id` 列表，构成 DAG 的边。文件路径型上游记在 `upstream`。
- **`stale` / `stale_reason`**：上游变更导致本产物过期（§5.4）。
- **`superseded_by`**：本产物被同 artifact 的新 id 取代（参数变更后重跑）。

用途：

- **技能对接**：下游技能查 manifest 找 `artifact: de_result` 且 `stale=false` 且未被 superseded 的最新记录，拿到文件路径 + schema + 对比方向。
- **断点续跑**：中断后 Agent 扫 manifest + session.completed_steps，判断从哪一步继续，已完成的产物不重跑。
- **复现审计**：任何产物可追溯到"哪个脚本（含哈希）+ 什么参数 + 什么 R 环境"生成；`report.md` 末尾自动附血缘摘要。
- **失效传播**：见 §5.4。

### 5.3 manifest 原子写入与并发（v3 新增，修复 A1）

**问题**：`json.load → append → json.dump` 不是原子操作。进程崩溃、磁盘满、或两个脚本几乎同时完成时，manifest 会被截断或丢记录——而 manifest 是整个系统的状态中枢，它坏了等于全项目失忆。

**规范（强制）**：

1. **单写者约定**：只有 `executor.py` 可以写 `manifest.json`。其他模块（state_manager、recovery、CLI）只读。需要写入时通过 Executor 的接口，不自行 open(..., "w")。
2. **排他锁**：读-改-写全程持有 `manifest.lock` 的 `fcntl.flock(LOCK_EX)`（Windows 回退 `msvcrt.locking`）。
3. **原子替换**：新内容先写同目录临时文件 → `fsync` → `os.replace()`（POSIX 保证原子）。**禁止**直接 `open(manifest.json, "w")`。
4. **写前备份**：替换前把旧文件复制为 `manifest.json.bak`；启动时若检测到 manifest 损坏（JSON 解析失败），自动从 `.bak` 恢复并告警。
5. **启动自检**：加载 manifest 后校验 `schema_version`；不匹配则触发迁移函数（v2→v3 补 `id`/`params_hash` 字段），迁移前备份。

参考实现（`state_manager.py`）：

```python
import json, os, tempfile, hashlib, shutil
from contextlib import contextmanager

try:
    import fcntl
    def _lock(f):  fcntl.flock(f, fcntl.LOCK_EX)
    def _unlock(f): fcntl.flock(f, fcntl.LOCK_UN)
except ImportError:            # Windows 回退
    import msvcrt
    def _lock(f):   msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
    def _unlock(f): msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def params_hash(skill: str, skill_version: str, params: dict, upstream_ids: list) -> str:
    payload = {"skill": skill, "skill_version": skill_version,
               "params": params, "upstream_artifact_ids": sorted(upstream_ids)}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()

@contextmanager
def manifest_txn(path: str):
    """读-改-写事务：持锁 + 原子替换 + 写前备份。"""
    lock_path = path + ".lock"
    with open(lock_path, "w") as lf:
        _lock(lf)
        try:
            data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) \
                   else {"schema_version": 3, "artifacts": []}
            yield data                                   # 调用方原地修改 data
            d = os.path.dirname(path) or "."
            fd, tmp = tempfile.mkstemp(dir=d, prefix=".manifest.", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush(); os.fsync(f.fileno())
            if os.path.exists(path):
                shutil.copy2(path, path + ".bak")
            os.replace(tmp, path)                        # 原子
        except BaseException:
            try: os.unlink(tmp)
            except Exception: pass
            raise
        finally:
            _unlock(lf)
```

### 5.4 stale 失效传播算法（v3 新增，修复 A2）

**问题**：v2 只说"上游重跑则下游标 stale"，没给算法。多分支依赖（DE → 富集、DE → 火山图，只重跑富集）时，无规则就会误标或漏标。

**模型**：以 artifact `id` 为节点、`upstream_artifact_ids` 为边构成 DAG。

**触发条件**：某次执行产生的新记录，其 `params_hash` 与同 `artifact` 名下**当前有效记录**（`stale=false` 且 `superseded_by=null`）的 `params_hash` 不同。

**算法**：

```
输入：new_record（刚写入的产物记录）
1. 找同 artifact 的旧有效记录 old
   - 若不存在 old → 首次产出，无传播，结束
   - 若 new.params_hash == old.params_hash → 幂等重跑，
       仅更新 created_at/elapsed_sec，不传播，结束
2. old.superseded_by = new.id                       # 旧记录让位
3. queue = BFS 起点 = 所有 upstream_artifact_ids 含 old.id 的记录
4. 对 queue 中每个节点 d：
     d.stale = true
     d.stale_reason = f"上游 {old.artifact}@{old.id[-6:]} 参数已变更"
     d.stale_since = now
     将 d 的下游继续入队（去重，防环）
5. 写回 manifest（走 §5.3 事务）
```

**stale 清除规则**（关键，v2 完全缺失）：

- 下游技能**重跑成功**后，计算其新 `params_hash`：
  - 若与旧值**相同**（即上游变更未影响本步骤的有效参数）→ 新记录 `stale=false`，并**递归清除**其下游的 stale 标记（同样走 BFS）。
  - 若**不同** → 新记录 `stale=false`，但其下游继续标 stale（传播链未终止）。
- 用户显式执行 `忽略过期`（元命令）→ 在 session 中记录 `stale_ack: [artifact_id...]`，Agent 不再重复告警，但 manifest 中 stale 标记**保留**（审计需要）。

**多分支正确性**：BFS 只从"参数确实变化的节点"出发，兄弟分支（未被依赖的产物）不受影响。上例中只重跑富集时，火山图的 upstream 是 `de_result`，而 `de_result` 未变 → 火山图不被标 stale。✔

**消费端行为**：Skill Manager 做依赖预检时，遇到 `stale=true` 的 artifact → 向用户提示"该结果已过期（原因：…），是否重跑？"，**不静默使用**。

### 5.5 参数继承优先级（v3 新增，修复 B2）

v2 只分了 project / skill 两级，但同一项目内可能做了两次 DE（不同对比方向），第二次的富集分析该继承哪个 contrast？靠 `current_skill` 无法区分。

**v3 四级优先级（从高到低）**：

| 级别 | 来源 | 示例 |
|---|---|---|
| **1. 当轮显式指定** | 用户本轮消息中明确给出 | "用 padj<0.01 重跑" |
| **2. artifact meta** | 本次要消费的上游产物在 manifest 中记录的 `meta` | 富集分析读 `de_result@xxx` 的 `meta.contrast` |
| **3. skill 级 confirmed_params** | `session.json → confirmed_params.skill[<skill_name>]` | 上次 DE 用的 method=DESeq2 |
| **4. project 级 confirmed_params** | `session.json → confirmed_params.project` | 物种、ID 类型、全局分组定义 |

**规则**：

- 逐级查找，命中即停；命中后**必须在回显中说明来源**，例如：
  > 对比方向：`treated vs control`（继承自上游产物 `de_result@a3f9c2`）
- 级别 2 与级别 3/4 **冲突时以级别 2 为准**（产物事实优先于会话记忆），并向用户提示冲突：
  > 注意：会话中记录的方法为 edgeR，但你要消费的 DE 产物由 DESeq2 生成。本次沿用产物事实（DESeq2）。
- 用户当轮显式指定与 artifact meta 冲突时（如"对比方向反过来"），以用户为准，并触发 §5.4 的 stale 传播。

---

## 6. 分析访谈协议（澄清）

这是生信 Agent 成败的关键。规则：**动重活前，先完成闭环访谈。**

### 6.1 访谈流程（以差异分析为例）

```
Agent：好的，做差异表达分析。先确认几件事：
  1. 你的表达数据是 counts（整数）还是连续值？文件在哪？
  2. 分组设计是什么？对照组 vs 处理组分别叫什么？
  3. 你想用哪个方法（limma / edgeR / DESeq2），还是我帮你选？
用户：counts，文件在 inputs/counts.csv，分组是 control vs treated，帮我选。
Agent：收到。原始 counts + 有 replicates → 我建议 DESeq2，对比方向为
  treated vs control（logFC 为正 = 在 treated 中上调）。
  确认这样吗？（确认后我就开跑）
用户：确认。
Agent：→ 体检 → 写脚本 → 守卫 → Rscript 执行 → 读结果 → 摘要 + 火山图路径
```

### 6.2 三条纪律

1. **对比方向（order）必须显式确认**——这是最常见的静默错误来源。
2. **参数要"回显"**：把关键参数用一句话复述给用户确认，不许直接开跑。
3. **用户说"你看着办"要先给默认建议再要确认**，而不是真的自己乱定。

### 6.3 参数继承与免问边界

重复盘问是体验陷阱：用户做完 DE 再要富集，Agent 不该再问一遍"分组是什么、对比方向是什么"。规则：

- 继承来源与优先级严格按 **§5.5** 执行。
- 命中技能后，先比对 `inputs_required` 与可继承参数：**已确认的直接继承**，回显时说明来源，只问缺失项。
- 用户说"阈值改成 padj<0.01"这类**追问式修改**：只更新对应参数并回显 diff，不重新走全量访谈。
- 继承的参数**同样计入 `params_hash`**——因此继承值变化会正确触发 stale 传播，不会因为"没问用户"而丢失血缘。

### 6.4 访谈轮次上限

- 澄清访谈**最多 2 轮**。第 2 轮结束时仍有缺失项 → Agent 给出"默认参数方案 + 风险说明"，让用户一次性确认或修改，不再逐项追问。
- 目的：防止 Agent 退化成"问询机器"，也防止用户在长流程中被磨掉耐心。
- 例外：**阻断级体检失败**（§7.3）不计入轮次，因为那是数据问题不是参数问题，必须解决。

### 6.5 交互式决策点（人在环上的分析模式）

WGCNA 选 soft power、单细胞看 QC 图定过滤阈值，这类决策**必须由人看图后做出**，不能靠访谈问出来。模式：

```
Agent：WGCNA 第一步：scale-free topology 拟合。
  → 执行 04_wgcna_power.R → 产出 outputs/wgcna_power_curve.png
  → 暂停（checkpoint: choose_soft_power）
Agent：请查看 outputs/wgcna_power_curve.png。
  图中 power=6 时 R²=0.85，建议 soft power=6（无标度网络）。
  你也可以指定其他值。用 6 吗？
用户：用 6。
Agent：→ 以 power=6 续跑后续步骤
```

实现要点：

- skill.md 的 `interactive_checkpoints` 声明检查点名、触发条件、产出图路径、建议话术模板：

```yaml
interactive_checkpoints:
  - name: choose_soft_power
    after_step: 4                      # 第几步执行后暂停
    output: outputs/wgcna_power_curve.png
    suggest_from: work/power_fit.csv   # Agent 从该文件读数据生成建议值
    suggest_rule: "取 R²≥0.85 的最小 power；若无则取 R² 最大者"
    prompt_template: "请查看 {output}。{evidence}，建议 soft power={suggest}。用 {suggest} 吗？"
    param_key: soft_power              # 用户决策写入哪个参数
```

- 检查点处 Agent **主动暂停并保存 session**（`pending_checkpoint` 记录检查点名与建议值，`next_step` 指向检查点后的步骤），用户可以关掉终端，下次进来从检查点继续。
- Agent 给"建议值 + 依据"，但**决策权在人**；用户不回应建议值而另给值时，照办并记录进 manifest 的 params。

**检查点参数变更的一致性（v3 新增，修复 A5）**：

用户在检查点给出的值若与建议值/先前值不同，视为一次**参数变更事件**，必须：

1. 将新值写入 `session.confirmed_params.skill[<skill>][param_key]`；
2. 该参数参与后续脚本的 `params_hash` 计算 → 后续产物自然带上新参数；
3. 检查点**之前**已产出的中间产物（如 power 拟合表、软阈值矩阵）：
   - 若其 `params_hash` 不含该参数（如 power 拟合本身与最终选定的 power 无关）→ **保留且有效**，不标 stale；
   - 若含该参数 → 按 §5.4 标 stale，旧记录写 `superseded_by`，**不删除文件**（保留审计链，用户可对比 power=6 与 power=8 的结果）。
4. 回显时明确告知：
   > 已采用 soft power=8（原建议 6）。此前基于 power=6 的模块划分结果已标记为过期，将在后续步骤重算；旧文件保留在 work/ 供对比。

**禁止**：静默丢弃旧产物、或静默沿用旧产物。二者都会造成"图上写的和表里存的不是一回事"。

---

## 7. 数据体检（pre-flight）

### 7.1 位置与产物

- **位置**：澄清确认之后、正式分析脚本之前。
- **实现**：由**模板库填参**生成的确定性 R 体检脚本（`scripts/00_preflight.R`），输出 `work/validation_report.json`，Agent 读报告后决策。
- **不走 LLM 生成代码**（原则 6）：schema 是自然语言描述，LLM 每次生成的体检代码都可能不同，导致"同样的数据今天通过明天不通过"。

### 7.2 体检模板库（v3 新增，修复 B1）

```
agent/preflight_templates/
├── counts_matrix.R.tmpl      # 整数表达矩阵
├── sample_group.R.tmpl       # 样本分组表
├── generic_table.R.tmpl      # 通用二维表（DE 结果、富集结果等）
├── seurat_object.R.tmpl      # Seurat/h5seurat 对象
├── sce_object.R.tmpl         # SingleCellExperiment
├── gmt_file.R.tmpl           # 基因集文件（富集分析用）
├── fasta_gtf.R.tmpl          # 参考序列/注释
└── _common.R                 # 公共检查函数（被各模板 source）
```

模板变量用 `{{VAR}}` 占位，Agent 只做**填参**：

```r
# counts_matrix.R.tmpl（节选）
source("{{RA_RUNTIME}}")
ra_log("preflight", "start", file = "{{FILE_PATH}}")

m <- ra_read_matrix("{{FILE_PATH}}", sep = "{{SEP}}")
rep <- ra_report_init("{{SKILL_NAME}}")

rep <- ra_check_integer(m, rep, tol = {{INTEGER_TOL}})          # 整数性
rep <- ra_check_dim(m, rep, min_rows = {{MIN_GENES}}, min_cols = {{MIN_SAMPLES}})
rep <- ra_check_dup_rownames(m, rep)
rep <- ra_check_na(m, rep, max_ratio = {{MAX_NA_RATIO}})
rep <- ra_check_negative(m, rep)
rep <- ra_check_colnames_match(m, "{{GROUP_FILE}}", rep)        # 与分组表样本名对齐
rep <- ra_check_replicates(m, "{{GROUP_FILE}}", rep, min_n = {{MIN_REPLICATE}})

ra_report_write(rep, "{{REPORT_PATH}}")
ra_log("preflight", "done", blocking = rep$n_blocking, warnings = rep$n_warning)
```

规则：

- `inputs_required[].template` 指定用哪个模板；缺省按 `type` 推断（file→generic_table，artifact→按上游 schema 选 generic_table）。
- **模板未覆盖的 schema** → 回退 `generic_table` + 允许 LLM 补充**额外**检查项（追加到模板之后，不替换模板），并在报告中标 `template_fallback: true`、`llm_assisted: true`，提示用户该次体检非纯确定性。
- 模板与 `_common.R` 中的检查函数属于 **Agent 主体代码**，随版本管理，改动需跑测试；技能作者**不需要**写 R 体检代码，只需在 frontmatter 声明 template 名与阈值参数。

### 7.3 检查项与分级

| 检查项 | 判定 | 级别 | 处置 |
|---|---|---|---|
| 文件可读性 | 编码/分隔符解析失败 | **阻断** | 报告实际探测结果（尝试的 sep/encoding 列表） |
| 样本名匹配 | 分组表 sample 与矩阵列名不一致 | **阻断** | 列出差异清单（只在矩阵/只在分组表/疑似拼写变体），回到澄清 |
| 组内 replicate | 任一组 n = 1 | **阻断**（DE 类技能） | 无 replicate 不可做稳健 DE，说明后果让用户选（继续则记 `no_replicate_ack`） |
| 必需列缺失 | schema 声明的列不存在 | **阻断** | 列出实际列名，提示映射 |
| counts 整数性 | 小数元素比例 > `INTEGER_TOL`（默认 0.1%） | 警告 | 疑似非 raw counts，建议 limma 系方法或确认来源 |
| 矩阵维度 | 基因数 < 500 或样本数 < 4 | 警告 | 统计功效存疑 |
| NA 比例 | NA > 30% | 警告 | 提示插补/过滤策略 |
| 负值 | counts 出现负值 | 警告（DE）/ 阻断（需非负的方法） | 视技能声明 |
| 行名重复 | 基因 ID 重复 | 警告 | 提示聚合（sum/max/mean）或去重策略 |
| 全零行比例 | > 80% 基因全零 | 警告 | 提示过滤，说明对多重检验的影响 |

级别可由技能在 `inputs_required[].strict` 中覆盖（如单细胞技能把"高线粒体比例"设为警告而非阻断）。

### 7.4 体检报告与规则

`work/validation_report.json`：

```json
{
  "skill": "differential_expression",
  "checked_at": "2026-11-04T14:30:02+08:00",
  "template": "counts_matrix",
  "template_fallback": false,
  "llm_assisted": false,
  "inputs": {"counts_matrix": "inputs/counts.csv", "sample_group": "inputs/sample_group.csv"},
  "observed_schema": {"rows": 18544, "cols": 8, "colnames": ["S1","S2","..."], "rownames_sample": ["ENSG00000000003","..."]},
  "checks": [
    {"name": "integer_counts", "level": "warn", "passed": false,
     "detail": "发现 12 个小数元素（占比 0.0008%）", "suggestion": "确认是否为 normalized 值"},
    {"name": "sample_name_match", "level": "block", "passed": true, "detail": "8/8 匹配"}
  ],
  "n_blocking": 0,
  "n_warning": 1,
  "verdict": "pass_with_warnings"
}
```

规则：

- **阻断级**问题必须解决才能执行；**警告级**记录进报告，回显给用户，用户说"继续"则照跑并在 manifest 里留痕（`params.preflight_warnings_ack: [...]`）。
- 体检脚本本身也走守卫、也落 logs/；体检报告是"数据质量档案"，随最终报告一并归档。
- 体检通过的 `observed_schema` 写进 manifest，供后续技能直接消费，**同一输入文件在同一项目内不重复体检**（除非文件 mtime/size 变化，用哈希判定）。
- 体检**必须快**：目标 < 10s（大文件只抽样检查，如整数性检查最多抽 1e6 个元素）。体检本身超时按资源类错误处理（§11.1）。

---

## 8. 会话状态管理（Session State）

### 8.1 `session.json` 结构（v3 扩展）

```json
{
  "schema_version": 3,
  "project_id": "proj_20261104_diff",
  "current_skill": "differential_expression",
  "confirmed_params": {
    "project": {
      "contrast": "treated_vs_control",
      "group_levels": ["control", "treated"],
      "id_type": "ensembl",
      "species": "human"
    },
    "skill": {
      "differential_expression": {
        "method": "DESeq2",
        "padj_cutoff": 0.05
      }
    }
  },
  "completed_steps": ["clarify", "preflight", "run_de"],
  "next_step": "visualize_volcano",
  "pending_checkpoint": null,
  "stale_ack": [],
  "history": [
    {"turn": 12, "ts": "2026-11-04T14:32:11+08:00",
     "skill": "differential_expression", "action": "run_de", "status": "ok"}
  ]
}
```

字段说明：

- **`confirmed_params.skill`** 按技能名分桶（v3 修复 B2），避免多技能参数互相覆盖。
- **`pending_checkpoint`**：非空时记录 `{name, suggest_value, output_path, prompt}`，CLI 启动时检测到该字段 → 直接进入检查点等待用户决策，不重新走澄清。
- **`stale_ack`**：用户显式确认忽略的 artifact id 列表（§5.4），Agent 不再重复告警但 manifest 中 stale 标记保留。
- **`history`** 只保留最近 N 条（默认 20，config 可调），防止无限膨胀；每条带时间戳便于审计。

### 8.2 session 原子写入

与 manifest 同理，`session.json` 也走 §5.3 的事务模式（锁 + 临时文件 + fsync + os.replace）。session 损坏时从 `.bak` 恢复。

### 8.3 session 与工作区的绑定

- 一个 `session.json` 对应一个 `workspace/<project_id>/`。
- 切换项目 = 加载另一个工作区的 session.json；旧 session 自动保存。
- CLI 元命令 `切换项目 <id>` / `新建项目 <id>` 触发此行为。

---

## 9. Agent 执行循环（主循环）

```
LOOP:
  1. 读取用户输入
  2. 意图识别 → 路由（上下文优先，见 §10.3）
  3. 若命中技能：
     a. L1 加载该技能 skill.md（L0 索引启动时已建好）
     b. 进入澄清访谈：按 §5.5 继承参数 → 只问缺失项 → 回显确认（≤2 轮）
     c. 依赖预检：inputs_required 的 artifact 在 manifest 中是否存在、未 stale、未被 superseded
        - 缺失/stale → 提示用户，提供"先跑上游"或"手动提供文件"选项
     d. 生成并执行 pre-flight 体检脚本（模板填参）→ 读报告 → 通过/警告确认/阻断
     e. 按 Steps 生成 R 脚本（优先 templates/ 模板填参）→ 写入 scripts/
     f. 守卫检查（§11.2）→ 拒绝则喂回 LLM 修复（计入重试次数）
     g. Rscript 执行（超时控制、进度文件轮询）
     h. 读 work/ 结果 + logs/ → 校验产物 schema → 原子登记 manifest（§5.3）
     i. 若失败：错误模式匹配（§11.1）→ 有限自动修复（≤2 次）→ 降级报告
     j. 产出到 outputs/ → 告知用户文件路径
     k. 遇 interactive_checkpoints → 暂停保存 session，等用户决策（§6.5）
  4. 若未命中：询问是否要新建技能，或按通用问答处理
  5. 更新 session.json（原子写入）
```

---

## 10. 技能加载器 / 管理器（Skill Manager）

职责：**发现 → 校验 → 选择 → 加载 → 编排**。

### 10.1 三层加载（上下文预算策略）

| 层级 | 时机 | 内容 | 预算 |
|---|---|---|---|
| **L0 索引** | Agent 启动时一次 | 所有技能的 frontmatter（name/description/keywords/requires/outputs_contract 摘要/examples_index 摘要） | 每技能 ~150 token，50 个技能 ≈ 7.5K token，常驻 |
| **L1 正文** | 技能命中后 | 完整 skill.md（八区块） | 单技能 1–3K token，任务期间驻留 |
| **L2 示例** | 按需 | examples/ 中 1–2 个片段，按当前步骤类型从 `examples_index.trigger` 直接索引 | 用完可释放 |

规则：

- **任何时刻 L1 驻留的技能 ≤ 2 个**（主技能 + 1 个辅助技能）。切换任务时卸载旧技能正文，只留 L0 索引。
- **L2 加载是确定性的**（原则 6）：Executor 在执行到某一步时，根据当前阶段标签（`clarify` / `generate_code` / `interpret` / `recover`）从 `examples_index` 中筛选匹配的条目，取前 N 个（N 由 config `l2_max_examples_per_skill` 控制，默认 2）。**不走 LLM 判断"最相关"**——这避免了每次选示例都额外一轮 LLM 调用，也避免了 LLM 选错示例导致代码风格漂移。
- 未在 `examples_index` 登记的 example 文件**永远不会被加载**；启动时扫描发现未登记文件 → 警告但不阻断，提示技能作者补登记。

### 10.2 发现与启动校验

启动时 Skill Manager 做以下检查，任一失败 → **启动报错**（不是运行时才发现）：

1. **frontmatter 完整性**：必填字段（name/description/version/inputs_required/outputs_contract）缺失 → 指明哪个技能不合格。
2. **版本约束满足**：所有 `requires[].version` 约束在当前已加载技能中可满足 → 否则打印"技能 X 要求 Y>=1.1.0，当前 Y=1.0.0"。
3. **依赖拓扑无环**：DFS 检测循环依赖 → 打印完整环路径。
4. **breaking 变更复核**：上游标 `breaking: true` 且下游未在其 changelog 中记录适配 → 标记下游为 `compat_unverified`。
5. **examples_index 引用有效**：每个 `file` 指向的文件存在 → 不存在则警告。
6. **template 引用有效**：`inputs_required[].template` 指向的模板文件存在于 `agent/preflight_templates/` → 不存在则警告（允许运行时回退 generic_table，但应提醒作者补模板）。

### 10.3 路由歧义规则

- **上下文优先**：追问式输入（"阈值改成…"、"再画个热图"、"对比方向反过来"）优先路由到**当前技能**或 manifest 中最近产物的生产技能，不做全库匹配。判定规则：
  - 用户消息不含技能关键词 + session.current_skill 非空 → 路由到 current_skill。
  - 用户消息含"重跑/修改/调整"类动词 + 提及某参数名 → 路由到该参数所属技能。
- **多技能命中**：按匹配得分排序取 top1；若 top1 与 top2 得分差 < 阈值（歧义），列出候选问用户，**不猜**。
- **元命令**（`当前进度` / `列出技能` / `切换项目` / `继续` / `忽略过期`）由 CLI 层直接处理，不进 LLM 路由。
- 未命中任何技能 → 不强行匹配，向用户确认意图或询问是否新建。
- **`compat_unverified` 技能被路由命中** → 向用户提示"该技能尚未适配上游 breaking 变更，结果可能不准确"，用户确认后才加载。

### 10.4 编排

- 一次任务**主技能只选 1 个**，必要时加载辅助技能（如可视化是通用技能，常在 DE/WGCNA 后调用）。
- 多技能链路（DE → 富集 → 可视化）靠 §3.4 的 artifact 契约 + manifest 串起来，**不是**靠把多个 skill.md 全塞进上下文。
- 辅助技能的 L1 正文只在需要其决策树/解读话术时加载；仅消费其产物时不需要加载正文（manifest 里的 schema/meta 足够）。

---

## 11. 执行守卫与错误恢复

### 11.1 错误分类学（配置化，修复 B3）

| 类别 | 信号来源 | 自动处理 | 上限 |
|---|---|---|---|
| **环境类** | `error_patterns.yaml` 中 `category: env` 的正则命中 | 提示安装命令，**不自动装**（装包有副作用，需用户确认） | 0 次自动 |
| **数据类** | 体检阻断、schema 不匹配、读文件失败、`error_patterns.yaml` 中 `category: data` | 带诊断回澄清访谈 | 1 次 |
| **代码类** | R 运行时报错（stderr 非空、退出码 ≠ 0）、`error_patterns.yaml` 中 `category: code` | stderr + 脚本喂回 LLM 修复重跑 | **2 次** |
| **资源类** | 超时、内存超限、`error_patterns.yaml` 中 `category: resource` | kill 进程；提示缩小数据或调 timeout_hint/memory_hint | 1 次后降级 |

**自动修复总上限 2 次**：第 3 次失败即停止重试，向用户报告"错误现场"（脚本路径 + stderr 摘要 + 已尝试的修复），请人介入。这条红线防止 Agent 无限烧 token 死循环。

**错误模式配置化（v3 新增）**：

R stderr 的文本千变万化，硬编码正则不可维护。v3 引入 `agent/error_patterns.yaml`：

```yaml
# agent/error_patterns.yaml
patterns:
  - regex: "there is no package called ['\"](\\w+)['\"]"
    category: env
    message: "缺少 R 包 {1}，请运行 install.packages('{1}') 或 BiocManager::install('{1}')"
    extract_group: 1

  - regex: "Error in loadNamespace\\(['\"](\\w+)['\"]\\)"
    category: env
    message: "包 {1} 加载失败，可能版本不兼容或缺少系统依赖"
    extract_group: 1

  - regex: "design not full rank"
    category: data
    message: "实验设计矩阵不满秩，常见原因：空组、共线分组变量、样本数不足"

  - regex: "all genes have equal counts"
    category: data
    message: "所有基因计数相同，疑似输入了 normalized 值而非 raw counts"

  - regex: "cannot allocate vector of size ([\\d.]+) (\\w+)"
    category: resource
    message: "内存不足（请求 {1}{2}），建议缩小数据或增大 memory_hint_mb"
    extract_groups: [1, 2]

  - regex: "subscript out of bounds"
    category: code
    message: "数组越界，常见于列名/行名不匹配或空子集"

# 技能专属 pattern 放在 skills/<skill>/error_patterns.yaml，启动时合并
# 优先级：技能专属 > 全局；同正则后定义的覆盖先定义的
```

规则：

- Recovery 模块按顺序匹配 patterns，**首个命中**即采用该 category + message；无命中 → 归为 `code` 类（兜底，交给 LLM 修）。
- 新技能入库时**必须**补充该技能已知坑的专属 pattern（验收标准之一，§14.2）。
- patterns 文件支持 `{1}` `{2}` 占位符引用捕获组，message 可直接作为用户提示。
- **禁止**用 LLM 做错误分类（原则 6）；LLM 只在 `code` 类错误的修复环节出场。

### 11.2 执行守卫（每次 Rscript 调用前）

#### 11.2.1 双模检查（v3 新增，修复 A4）

纯黑名单对高风险技能不够（动态构造危险调用如 `do.call("system", ...)` 漏杀），纯白名单对低风险技能太严（误杀正常代码）。v3 按 `risk_level` 分流：

| risk_level | 检查模式 | 适用技能 |
|---|---|---|
| `low` | 黑名单静态扫描 | 差异分析、富集、基础可视化 |
| `medium` | 黑名单 + 包白名单（只允许声明的 dependencies） | WGCNA、生存分析 |
| `high` | 函数级白名单（只允许预声明的包+函数）+ 黑名单兜底 | 单细胞、自定义流程 |

技能作者在 frontmatter 声明 `risk_level`；未声明默认 `low`。Skill Manager 启动时对 medium/high 技能校验白名单完整性（dependencies 非空、high 技能必须有 `allowed_functions` 清单）。

#### 11.2.2 黑名单（所有级别共用）

正则静态扫描，命中即拒绝：

```
system\(          system2\(         shell\(
setwd\(           unlink\(          file\.remove\(
file\.rename\(    install\.packages\(   BiocManager::install\(
q\(               quit\(            .libPaths\(.*<-
options\(warn\s*=\s*-1\)            suppressWarnings\(.*\{[\s\S]*\}\)
```

最后两条防静默吞错。合法使用 `suppressWarnings` 包裹单行表达式允许，包裹代码块拒绝。

#### 11.2.3 白名单（medium/high）

- **包白名单**：脚本中 `library(X)` / `require(X)` / `X::f()` 的 X 必须在 `dependencies` 或 base R 列表中。
- **函数白名单（high only）**：脚本中所有顶层函数调用必须在 `allowed_functions` 清单内（格式 `pkg::fun` 或 `base::fun`）。清单由技能作者在 frontmatter 或独立 `allowed_functions.yaml` 中维护。
- 白名单检查在 AST 层面做（用 R 的 `parse()` 或 Python 的 rpy2/tree-sitter-r），**不在正则层面**——避免字符串字面量误杀。

#### 11.2.4 其他守卫

1. **超时**：默认 600s；技能 frontmatter `timeout_hint` 可覆盖；超时 kill 子进程并归为资源类错误。
2. **路径白名单**：静态检查脚本中的读写路径，只允许 `workspace/<project_id>/` 内；出现工作区外绝对路径 → 拒绝执行，退回 LLM 修正。
3. **资源限制**（可选，Linux）：`ulimit -v` 或 R 内 `options(expressions=)`；大对象技能（单细胞）建议在 frontmatter 声明 `memory_hint_mb`。
4. **执行快照**：每次执行记录到 `logs/<script>.exec.json`：

```json
{
  "script": "scripts/02_de_analysis.R",
  "script_sha256": "a3f9c2...",
  "command": ["Rscript", "--vanilla", "--no-echo", "scripts/02_de_analysis.R"],
  "started_at": "2026-11-04T14:31:24+08:00",
  "finished_at": "2026-11-04T14:32:11+08:00",
  "elapsed_sec": 47.3,
  "exit_code": 0,
  "guard_mode": "blacklist",
  "guard_checks_passed": 7,
  "guard_checks_failed": 0
}
```

守卫本身也要可审计。

#### 11.2.5 守卫拒绝治理（v3 新增，修复 A4 反馈环）

守卫拒绝不是终点，是**改进规则的起点**：

1. 每次拒绝追加一行 JSONL 到 `logs/guard_reject.log`：

```json
{"ts":"...","script":"...","rule":"blacklist:setwd","line":12,"snippet":"setwd('/tmp')","risk_level":"low","user_override":false}
```

2. CLI 提供元命令 `查看守卫拒绝` 列出最近 N 条。
3. 用户确认某次拒绝是误杀 → 元命令 `放行 <log_id> <原因>` → 该条标记 `user_override: true` + 原因签名；同时**自动追加**一条豁免规则到 `agent/guard_overrides.yaml`（带注释注明来源 log_id）。
4. **定期复盘**（人工或自动化）：扫描 `guard_reject.log` 中高频 rule → 考虑调整黑名单/白名单；扫描 `user_override: true` 条目 → 评估是否应加入正式豁免或修改规则。
5. 豁免规则与正式规则同等审计，不允许无限累积；超过 50 条豁免时强制复盘。

### 11.3 断点续跑

- 中断（失败/超时/用户 Ctrl+C）后，Agent 依据 `manifest.json`（哪些产物已成功且未 stale）+ `session.json`（completed_steps / next_step / pending_checkpoint）判断续跑起点。
- 已成功的产物**不重跑**；上游参数变更导致下游 stale 的，只重跑 stale 分支（§5.4）。
- 续跑前向用户回显"将从 XX 步继续，跳过已完成的 YY"，确认后执行。
- **pending_checkpoint 优先**：若 session 中有待决检查点，`继续` 命令直接进入检查点交互，不重新走澄清。

### 11.4 进度回显机制（v3 新增，修复 B5）

**问题**：R stdout 有 buffer，流式回显不可靠；让 LLM 解析 stdout 更不可靠（原则 6）。

**方案**：统一进度文件 `work/.progress.json`，由 `ra_runtime.R` 提供写入 API，Agent 侧轮询。

`agent/runtime/ra_runtime.R`（节选）：

```r
# 所有生成的脚本第一行 source 本文件
RA_WORKSPACE <- Sys.getenv("RA_WORKSPACE")
RA_SCRIPT_NAME <- Sys.getenv("RA_SCRIPT_NAME")

ra_progress <- function(step, total = NULL, message = NULL) {
  p <- list(step = step, total = total, message = message,
            ts = format(Sys.time(), "%Y-%m-%dT%H:%M:%S%z"))
  writeLines(jsonlite::toJSON(p, auto_unbox = TRUE),
             file.path(RA_WORKSPACE, "work", ".progress.json"))
}

ra_log <- function(category, event, ...) {
  # 结构化日志写入 logs/<script>.log（JSONL）
}

ra_session_info <- function() {
  # 执行结束时落盘 sessionInfo() 到 logs/<script>.sessionInfo.txt
}
```

Agent 侧（executor.py）：

- 启动 Rscript 后开一个后台线程，每 5s 读 `work/.progress.json`，有新内容则刷新 CLI 进度行。
- R 脚本在关键节点调用 `ra_progress("filtering", total=18544, message="过滤低表达基因")`。
- 脚本模板（§7.2、技能 templates/）**统一注入**进度调用点，技能作者无需手写。
- stdout 只用于最终摘要（短文本），不承载进度信息。

### 11.5 R 运行时公共层（v3 新增）

为避免每个脚本重复实现路径解析、日志、进度、sessionInfo，所有生成的 R 脚本**第一行必须**：

```r
source("/abs/path/to/r_agent/agent/runtime/ra_runtime.R")
```

`ra_runtime.R` 提供：

| 函数 | 用途 |
|---|---|
| `ra_read_matrix(path, sep)` | 统一读取矩阵，自动探测 sep/encoding，失败时给出诊断 |
| `ra_write_csv(df, path)` | 统一写出，保证 UTF-8 + 无 row.names |
| `ra_progress(step, total, message)` | 写进度文件（§11.4） |
| `ra_log(category, event, ...)` | 结构化日志 |
| `ra_session_info()` | 落盘 sessionInfo |
| `ra_report_init/write()` | 体检报告构造（§7.2） |
| `ra_check_*()` | 体检检查函数族 |
| `ra_resolve_path(rel)` | 基于 RA_WORKSPACE 解析相对路径，禁止 setwd |

规则：

- `ra_runtime.R` 属于 Agent 主体代码，随版本管理，改动需跑测试。
- 技能作者**不需要**重写这些能力，只需在模板/脚本中调用。
- 生成的脚本若缺少 `source(ra_runtime.R)` → 守卫拒绝（视为不符合契约）。

---

## 12. CLI 交互设计

### 12.1 对话式 REPL

```
R> 差异分析
[Agent] 好的，做差异表达分析。你的 counts 文件在哪？
R> inputs/counts.csv，分组是 control vs treated
[Agent] 收到，建议 DESeq2，对比方向 treated vs control，确认吗？
R> 确认
[Agent] ✓ 体检通过（18544 基因 × 8 样本，整数 counts，组内 n≥3）
        ✓ 已生成 scripts/02_de_analysis.R 并执行 [进度: filtering → modeling → 45s]
        ✓ 显著差异基因：上调 128，下调 96（padj<0.05）
        ✓ 火山图已存至 outputs/volcano.png
```

支持的交互风格：

- **命令式**：`差异分析` / `富集分析` / `画火山图` / `WGCNA` / `单细胞聚类`
- **追问式**：`阈值改成 padj<0.01` / `对比方向反过来` / `再画个热图`（路由规则见 §10.3）
- **元命令**：`当前进度` / `列出技能` / `切换项目` / `继续` / `忽略过期 <artifact_id>` / `查看守卫拒绝` / `放行 <log_id> <原因>`

### 12.2 长任务体验

- **进度回显**：按 §11.4 轮询 `.progress.json`，每 5s 刷新一行进度，避免"跑 10 分钟像死机"。
- **Ctrl+C 优雅中断**：捕获 SIGINT → kill R 子进程 → 保存 session（next_step 指向未完成步骤）→ 提示"已中断，输入『继续』可断点续跑"。禁止直接丢弃状态。
- 脚本内用 `ra_progress()` / `ra_log()` 输出进度与日志，**不用 `cat()`/`print()` 做进度**（那些走 stdout，buffer 不可控）。

### 12.3 输出规范

- 成功摘要控制在 3–5 行，关键数字 + 文件路径。
- 失败报告包含：错误类别、诊断信息、已尝试的修复、下一步建议。
- 文件路径一律用**相对于工作区的路径**（`outputs/volcano.png`），不用绝对路径。
- **禁止**在 CLI 输出中粘贴 manifest 全文或 session.json 原文；用元命令按需查看。

---

## 13. 代码目录结构（工程落地）

```
r_agent/
├── agent/
│   ├── __init__.py
│   ├── cli.py                    # REPL、SIGINT、进度回显、元命令
│   ├── skill_manager.py          # L0 索引 / 拓扑 / 版本校验 / 路由 / L1-L2 加载
│   ├── executor.py               # 模板填参 → 守卫 → Rscript → manifest 登记
│   ├── guard.py                  # 双模检查、拒绝日志、豁免管理
│   ├── preflight.py              # 体检模板填参、报告解析
│   ├── state_manager.py          # session / manifest 读写（含事务）
│   ├── recovery.py               # 错误模式匹配、有限重试、降级
│   ├── runtime/
│   │   └── ra_runtime.R          # R 公共层（§11.5）
│   ├── preflight_templates/      # 体检模板库（§7.2）
│   │   ├── _common.R
│   │   ├── counts_matrix.R.tmpl
│   │   ├── sample_group.R.tmpl
│   │   ├── generic_table.R.tmpl
│   │   ├── seurat_object.R.tmpl
│   │   ├── sce_object.R.tmpl
│   │   ├── gmt_file.R.tmpl
│   │   └── fasta_gtf.R.tmpl
│   ├── error_patterns.yaml       # 全局错误模式（§11.1）
│   └── guard_overrides.yaml      # 守卫豁免（§11.2.5）
├── skills/                       # 技能库
│   ├── differential_expression/
│   │   ├── skill.md
│   │   ├── user_guide.zh.md
│   │   ├── templates/
│   │   │   └── de_deseq2.R.tmpl
│   │   ├── examples/
│   │   │   ├── deseq2_input_expected.R
│   │   │   ├── limma_voom_chat.md
│   │   │   └── edgeR_result_interpret.md
│   │   └── error_patterns.yaml   # 技能专属错误模式（可选）
│   └── ...
├── tests/                        # 技能验收（§14）
│   ├── golden/
│   │   ├── differential_expression/
│   │   │   ├── input/
│   │   │   ├── expected/
│   │   │   └── assertions.yaml
│   │   └── ...
│   ├── test_skill_manager.py
│   ├── test_guard.py
│   ├── test_manifest.py
│   ├── test_preflight.py
│   └── test_recovery.py
├── workspace/                    # 运行时工作区（gitignore）
├── config.yaml                   # 全局配置（附录 B）
├── requirements.txt              # Python 依赖
└── README.md                     # 安装与快速开始
```

技术选型：

- R 执行：`subprocess` 调 `Rscript --vanilla --no-echo <script>.R`，捕获 stdout/stderr 和退出码。
- 包管理：renv 或固定 conda R 环境；技能入库时跑依赖检查。
- 文件格式中间态：`.rds`（R 原生）+ `.csv`（人可读、Agent 易读）；大对象只用 `.rds`/`.h5seurat`。
- Python 依赖：`pyyaml`、`jsonschema`、`pytest`（测试）、`rich`（CLI 美化，可选）。

---

## 14. 扩展新技能的步骤（含验收）

### 14.1 六步流程

1. 在 `skills/` 下建 `新技能/` 目录。
2. 写 `skill.md`（按 §3.2 frontmatter + 八区块模板，空白模板见附录 A）。
3. 写 `user_guide.zh.md`（可选 `user_guide.en.md`）。
4. 在 `examples/` 放 1–2 段对话 + 1 段 R 代码片段，并在 `examples_index` 中登记 trigger。
5. 在 R 环境里装好依赖包；若有专属错误模式，写 `error_patterns.yaml`。
6. **验收**（§14.2）。

**无需改 Agent 主体代码**——技能库是纯数据驱动。但"纯数据驱动"的前提是契约严格：**验收不过的技能不进库**。

### 14.2 验收标准（DoD，修复 B4）

每个技能入库前必须通过以下全部检查：

| 检查项 | 方式 | 通过条件 |
|---|---|---|
| frontmatter 完整性 | Skill Manager 启动自检 | 必填字段齐全，examples_index 引用有效 |
| 版本约束可满足 | 启动自检 | requires 中所有依赖存在且版本满足 |
| 依赖拓扑无环 | 启动自检 | DFS 无环 |
| golden dataset 跑通 | `pytest tests/golden/<skill>/` | 全流程无阻断错误 |
| 产物 schema 精确匹配 | assertions.yaml | 列名、行数、数据类型完全一致 |
| 数值结果容差内 | assertions.yaml | logFC/pvalue 等浮点列相对误差 < 1e-6 |
| 集合结果容差内 | assertions.yaml | 显著基因 Jaccard > 0.95（或技能自定义阈值） |
| 澄清覆盖度 | 人工审查 | inputs_required 全部条目在 §2 中有对应问题 |
| 错误处理覆盖 | 人工审查 | §6 至少覆盖 2 个已知坑；专属 error_patterns.yaml 非空（除非该技能无已知 R 报错） |
| 体检模板可用 | preflight 跑通 | 模板填参后能生成有效 validation_report.json |
| 文档语言声明 | frontmatter | doc_lang 非空，对应 user_guide 文件存在 |

**assertions.yaml 模板**（标准化容差，修复 B4）：

```yaml
# tests/golden/differential_expression/assertions.yaml
artifacts:
  de_result:
    exact:
      columns: [gene, logFC, pvalue, padj]
      min_rows: 100
    numeric_tolerance:
      columns: [logFC, pvalue, padj]
      rel_tol: 1.0e-6
      abs_tol: 1.0e-12
    set_tolerance:
      key_column: gene
      filter: "padj < 0.05 & abs(logFC) > 1"
      metric: jaccard
      threshold: 0.95
```

验收脚本（`tests/test_golden.py`）读此 YAML，自动执行三类断言。新技能只需填阈值，不需写断言代码。

### 14.3 技能版本发布清单

每次 bump 版本时核对：

- [ ] `changelog` 已填写
- [ ] 若 MAJOR bump：`breaking: true`，下游技能已逐个复核
- [ ] golden dataset 已更新（若产物 schema 变化）
- [ ] assertions.yaml 阈值已调整（若数值精度变化）
- [ ] user_guide 已同步更新
- [ ] error_patterns.yaml 已补充新发现的坑

---

## 15. 示例（可复制的第一个技能：差异分析 skill.md 完整版）

```markdown
---
name: differential_expression
description: 差异表达分析（limma/edgeR/DESeq2）
keywords: [差异分析, DE, limma, edger, deseq2, 差异表达, DEG, 火山图]
version: 1.1.0
changelog:
  - version: 1.1.0
    date: 2026-11-04
    changes: "outputs_contract 增加 meta.contrast；体检增加整数性与 replicate 检查"
    breaking: false
dependencies: [limma, edgeR, DESeq2]
requires: []
risk_level: low
doc_lang: [zh]
inputs_required:
  - name: counts_matrix
    type: file
    template: counts_matrix
    schema: "行=基因，列=样本，整数矩阵"
  - name: sample_group
    type: file
    template: sample_group
    schema: "列: sample, group"
outputs_contract:
  - artifact: de_result
    file: work/DE_result.csv
    schema:
      columns: [gene, logFC, pvalue, padj]
      types: {gene: str, logFC: float, pvalue: float, padj: float}
    meta:
      contrast: "treated_vs_control"
      method: DESeq2
timeout_hint: 600
memory_hint_mb: 4096
interactive_checkpoints: []
examples_index:
  - file: examples/limma_voom_chat.md
    trigger: clarify
    note: 澄清对话节奏
  - file: examples/deseq2_input_expected.R
    trigger: generate_code
    note: 代码风格与落盘写法基准
  - file: examples/edgeR_result_interpret.md
    trigger: interpret
    note: 结果解读话术
---

## 1. 何时启动
用户提出"找差异基因 / DE / 差异分析 / 哪些基因变了 / 火山图"时启动。

## 2. 必须澄清的问题
- 数据文件路径 + 类型（counts 整数 / 连续值）
- 分组设计（哪几个组、样本如何对应、对照组是谁）
- 对比方向（谁 vs 谁，logFC 的正负含义）
- 方法选择（limma / edgeR / DESeq2 / 帮我推荐）
（项目级已确认参数自动继承，只问缺失项）

## 3. 执行步骤
1. 确认 inputs/ 有 counts 文件与分组信息（查 manifest）。
2. 跑 pre-flight 体检：整数性、样本名匹配、组内 replicate。
3. 按决策树定方法，回显参数等用户确认。
4. 写 scripts/02_de_analysis.R（优先 templates/de_deseq2.R.tmpl 填参）。
5. 守卫检查 → Rscript 执行。
6. 读 work/DE_result.csv，校验列（gene/logFC/pvalue/padj），登记 manifest。
7. 输出到 outputs/（火山图 + 结果表 + 摘要）。

## 4. 决策树
- counts + replicate → DESeq2（多级） / edgeR（强稳健）
- 连续表达 + replicate → limma-voom
- 无 replicate → 提示用户结果不可靠，谨慎

## 5. 产出
以 frontmatter outputs_contract 为准。

## 6. 错误处理
- "design not full rank" → 检查空组/共线分组
- padj 全 NA → 样本太少或过滤过严
- 无 counts 矩阵 → 引导用户提供
（机器可匹配模式见本技能 error_patterns.yaml）

## 7. 解读话术
显著阈值默认 padj<0.05 且 |logFC|>1，可调。

## 8. 补充说明
- 大矩阵（>5 万基因）建议 memory_hint_mb 提到 8192。
- 火山图默认由 visualization 辅助技能生成，也可用本技能 templates/volcano.R.tmpl。
```

---

## 16. 路线图（分阶段落地，每阶段有验收标准）

| 阶段 | 目标 | 交付 | 验收标准（DoD） |
|---|---|---|---|
| **P0（最小可用）** | 跑通「差异分析」一个技能 | 单技能：澄清 → 体检 → 执行 → 摘要 → 火山图；ra_runtime.R 公共层；manifest 原子写入 | 用一份真实 counts 从零跑出 DE 结果；对比方向回显正确；产物进 manifest；kill 进程后 manifest 不损坏（.bak 可恢复） |
| **P1（可扩展）** | Skill Manager + 工作区契约 + session + 守卫 | artifact 契约打通 DE→富集链路；黑名单守卫；error_patterns.yaml；stale 传播 | 富集技能直接消费 de_result artifact，无需用户重新指路；守卫拦截一次人为注入的危险脚本并落 guard_reject.log；重跑 DE（改参数）后富集产物被正确标 stale |
| **P2（沉淀）** | 补齐 WGCNA / 单细胞 | 复杂多步技能；交互式检查点；断点续跑；medium/high 守卫模式 | WGCNA 在 power 检查点正确暂停/续跑；检查点改参数后旧产物标 stale 且文件保留；中途 kill 后『继续』能跳过已完成产物；单细胞技能走函数白名单 |
| **P3（健壮性）** | 错误恢复、报告生成、技能验收体系 | golden dataset 验收框架；guard 豁免治理；日志轮转；可交付团队使用的稳定版 | golden 验收脚本全绿（三类容差断言）；自动修复上限生效（构造坏脚本验证 2 次后降级）；report.md 含完整血缘；guard_reject.log 轮转生效 |

**P0 精简建议**：守卫可先只做超时 + `setwd`/`system` 检查这两条最便宜的；stale 传播可推迟到 P1；但 **manifest 原子写入和 ra_runtime.R 必须在 P0 做对**——它们是后续一切的地基，返工成本最高。

---

## 17. 风险与已知的坑

1. **R 包环境不一致**：用 renv/固定 conda 环境锁死；技能入库时跑依赖检查；manifest 记录 key_packages 版本，复现时可比对。
2. **对比方向静默反转**：靠澄清访谈的"回显确认" + manifest 的 contrast 留痕 + 富集等下游从 artifact meta 继承（§5.5 级别 2）三重兜底。
3. **LLM 生成 R 代码质量不稳定**：examples few-shot 收敛风格；**优先模板填参而非自由生成**（原则 6）；守卫拦危险写法。
4. **长流程断点**：靠 manifest + session 判断"跑到哪了"，支持断点续跑。
5. **大单细胞对象吃内存**：大对象统一存 `.rds`/`.h5seurat`；frontmatter 声明 memory_hint_mb；禁止把大矩阵读进 LLM 上下文。
6. **上下文膨胀**：严格执行 §10.1 三层加载与 L1 驻留上限（≤2 技能）。
7. **无限修复循环**：§11.1 的 2 次上限是红线，config 中 `max_auto_fix` 不建议调大。
8. **技能质量漂移**：golden dataset 验收是入库门禁（§14.2），不达标不进库。
9. **守卫误杀/漏杀**：双模检查（§11.2.1）+ 豁免治理反馈环（§11.2.5）+ 定期复盘；high 技能用 AST 级白名单而非正则。
10. **manifest 损坏**（v3 新增）：原子写入 + 锁 + .bak 恢复（§5.3）；启动自检 schema_version。
11. **stale 误标/漏标**（v3 新增）：严格按 §5.4 的 params_hash + BFS 算法；幂等重跑不传播；用户可 `忽略过期` 但审计留痕。
12. **体检拖慢流程**（v3 新增）：体检目标 <10s，大文件抽样；同输入不重复体检（哈希判定）。
13. **技能版本漂移**（v3 新增）：语义化版本 + requires 版本约束 + breaking 复核流程（§3.5）；compat_unverified 技能命中时提示风险。
14. **进度回显失效**（v3 新增）：统一走 .progress.json（§11.4），不依赖 R stdout buffer 行为。

---

## 附录 A：`skill.md` 空白模板（复制即用）

```markdown
---
name: <技能唯一ID，小写下划线>
description: <一行，供意图匹配>
keywords: [<中文触发词>, <英文触发词>, <包名>]
version: 0.1.0
changelog:
  - version: 0.1.0
    date: <YYYY-MM-DD>
    changes: "初版"
    breaking: false
dependencies: [<R包>]
requires: []                # 或 [{name: <技能>, version: ">=x.y.z"}]
risk_level: low             # low | medium | high
doc_lang: [zh]
inputs_required:
  - name: <输入逻辑名>
    type: file              # file | artifact
    template: <体检模板名>   # counts_matrix | sample_group | generic_table | seurat_object | sce_object | gmt_file | fasta_gtf
    schema: "<结构描述>"
outputs_contract:
  - artifact: <产物逻辑名>
    file: work/<文件名>
    schema:
      columns: [<列名>]
      types: {<列>: <类型>}
    meta:
      <关键语义键值对>
timeout_hint: 600
memory_hint_mb: 4096
interactive_checkpoints: []
  # 或：
  # - name: <检查点名>
  #   after_step: <N>
  #   output: outputs/<图路径>
  #   suggest_from: work/<数据文件>
  #   suggest_rule: "<建议值规则>"
  #   prompt_template: "<话术模板>"
  #   param_key: <参数名>
examples_index:
  - file: examples/<文件>
    trigger: clarify        # clarify | generate_code | interpret | recover
    note: <内容说明>
---

## 1. 何时启动
<触发意图描述>

## 2. 必须澄清的问题
- <问题1>
- <问题2>

## 3. 执行步骤
1. <步骤>

## 4. 方法选择决策树
- <条件> → <方法>

## 5. 产出规范
以 frontmatter outputs_contract 为准，补充人读说明。

## 6. 错误处理
- <报错特征> → <诊断动作>

## 7. 结果解读话术
- <默认阈值与话术>

## 8. 补充说明
- <本技能特有的坑、性能提示、衔接注意事项>
```

## 附录 B：`config.yaml` 完整 Schema

```yaml
r_agent:
  r_executable: "Rscript"          # 或绝对路径；可被环境变量 R_AGENT_R_EXECUTABLE 覆盖
  r_flags: ["--vanilla", "--no-echo"]
  workspace_root: "./workspace"
  skills_root: "./skills"

execution:
  default_timeout_sec: 600         # 全局默认超时，技能 timeout_hint 可覆盖
  max_auto_fix: 2                  # 代码类错误自动修复上限（红线，勿调大）
  max_clarify_rounds: 2            # 澄清访谈轮次上限
  path_whitelist: ["workspace/"]   # 脚本读写路径白名单（相对 r_agent 根）
  dangerous_patterns_file: "agent/dangerous_patterns.yaml"   # 黑名单外置，便于维护
  memory_limit_mb: null            # 可选全局资源上限
  guard_reject_log_max_lines: 1000 # 超出截断保留最近 500 行

context:
  l1_max_active_skills: 2          # 同时驻留的技能正文上限
  l2_max_examples_per_skill: 2     # 单任务单技能加载示例上限
  history_max_turns: 20            # session history 保留条数

preflight:
  templates_dir: "agent/preflight_templates"
  timeout_sec: 30                  # 体检自身超时
  max_sample_elements: 1000000     # 大文件抽样上限
  cache_by_hash: true              # 同输入不重复体检

manifest:
  schema_version: 3
  backup_on_write: true            # 写前备份 .bak
  keep_logs_last_n: 50             # 工作区日志保留最近 N 次执行

logging:
  agent_log: "~/.r_agent/agent.log"
  agent_log_max_mb: 10
  agent_log_backup_count: 5
  save_session_info: true          # 每次执行落盘 sessionInfo()

ui:
  language: zh                     # user_guide 语言选择（§3.7）
  progress_poll_sec: 5             # 进度文件轮询间隔
```

**环境变量覆盖（v3 新增，修复 C4）**：所有 config 项支持 `R_AGENT_<SECTION>_<KEY>` 形式的环境变量覆盖（大写、点转下划线），如：

```bash
export R_AGENT_R_AGENT_R_EXECUTABLE=/opt/R/4.3.2/bin/Rscript
export R_AGENT_EXECUTION_DEFAULT_TIMEOUT_SEC=1800
```

优先级：环境变量 > config.yaml > 代码默认值。生产部署无需改配置文件。

## 附录 C：术语表

| 术语 | 定义 |
|---|---|
| **skill / 技能** | `skills/` 下一个目录，含 skill.md、user_guide、examples/，是一套分析方法的完整封装 |
| **frontmatter** | skill.md 顶部 YAML 区块，机器可读的技能元数据，L0 索引的来源 |
| **artifact / 产物** | 技能输出的逻辑名（如 `de_result`），跨技能引用用它而非文件名 |
| **artifact id** | `<artifact>@<params_hash前6位>`，manifest DAG 的节点标识 |
| **manifest** | 工作区内 `manifest.json`，登记每个产物的生产者、参数、环境、血缘 |
| **params_hash** | 技能+版本+参数+上游 id 的规范化 JSON 的 sha256，stale 传播判定依据 |
| **stale** | 产物因上游参数变更而过期的标记；消费前必须提示用户 |
| **superseded_by** | 同 artifact 旧记录被新 id 取代的指针；旧文件保留不删 |
| **pre-flight / 体检** | 分析执行前的确定性数据校验，输出 validation_report.json |
| **体检模板** | `agent/preflight_templates/*.R.tmpl`，填参生成体检脚本，不由 LLM 自由生成 |
| **守卫 / guard** | Rscript 执行前的确定性检查：超时、路径白名单、黑名单/白名单 |
| **risk_level** | 技能风险级别（low/medium/high），决定守卫检查模式 |
| **guard_overrides** | 用户放行的守卫豁免规则，带来源 log_id 与原因签名 |
| **澄清访谈** | 执行前的参数问诊闭环：问 → 回显 → 确认 |
| **参数继承** | 四级优先级（当轮显式 > artifact meta > skill 级 > project 级）自动沿用已确认参数 |
| **交互式检查点** | Agent 暂停出图、等用户看图决策后续跑的机制（WGCNA power、单细胞 QC） |
| **断点续跑** | 中断后依据 manifest + session 判断起点，跳过已完成产物 |
| **golden dataset** | 技能验收用的固定小数据集 + 期望产物断言 |
| **三类容差断言** | 精确匹配（列名/行数）、数值容差（rel_tol）、集合容差（Jaccard） |
| **L0/L1/L2** | 技能三层加载：frontmatter 索引 / skill.md 正文 / examples 片段 |
| **trigger** | examples_index 中的加载时机标签（clarify/generate_code/interpret/recover） |
| **ra_runtime.R** | R 公共层：路径解析、日志、进度、sessionInfo、体检函数族 |
| **compat_unverified** | 上游 breaking 变更后未复核适配的下游技能标记 |

## 附录 D：`error_patterns.yaml` 编写指南（v3 新增）

**位置**：全局 `agent/error_patterns.yaml` + 技能级 `skills/<skill>/error_patterns.yaml`（启动时合并，技能级优先）。

**条目结构**：

```yaml
patterns:
  - regex: "<Python 正则，匹配 stderr 单行或多行>"
    category: env | data | code | resource
    message: "<用户可读诊断，支持 {1} {2} 引用捕获组>"
    extract_group: 1            # 可选：单捕获组快捷引用
    extract_groups: [1, 2]      # 可选：多捕获组
    hint_for_llm: "<可选：喂给 LLM 修复时的额外上下文>"
    auto_action: null           # 可选：suggest_install | back_to_clarify | retry_with_smaller_data
```

**编写规则**：

1. 正则针对 **R stderr 的稳定部分**（报错消息主体），不要匹配含随机地址/时间戳的片段。
2. `category` 决定处理路径（§11.1），拿不准时归 `code`（交给 LLM 修，最安全）。
3. `message` 面向用户，说"是什么 + 常见原因 + 怎么办"，不贴原始 traceback。
4. `hint_for_llm` 面向修复环节，可包含"该错误通常由 X 引起，修复方向是 Y"。
5. 新技能入库时，把开发/验收中遇到的每个 R 报错沉淀为一条 pattern——**错误知识库是技能资产的一部分**。
6. 定期复盘 recovery 日志中"无 pattern 命中、兜底归 code"的案例，补充规则。

## 附录 E：`ra_runtime.R` 接口清单（v3 新增）

| 函数 | 签名 | 用途 |
|---|---|---|
| `ra_resolve_path` | `(rel) -> abs` | 基于 `RA_WORKSPACE` 解析相对路径；检测到工作区外路径直接 `stop()` |
| `ra_read_matrix` | `(path, sep="auto") -> matrix/df` | 自动探测分隔符与编码；失败时 stop 并附诊断（尝试过的组合） |
| `ra_read_table` | `(path, ...) -> data.frame` | 通用表读取，UTF-8 保证 |
| `ra_write_csv` | `(df, path)` | UTF-8、无 row.names、原子写（先 .tmp 再 rename） |
| `ra_save_rds` | `(obj, path)` | 压缩 rds 原子写 |
| `ra_progress` | `(step, total=NULL, message=NULL)` | 写 `work/.progress.json`（§11.4） |
| `ra_log` | `(category, event, ...)` | JSONL 追加到 `logs/<script>.log` |
| `ra_session_info` | `()` | 落盘 sessionInfo 到 `logs/<script>.sessionInfo.txt`，脚本结尾自动调用 |
| `ra_report_init` | `(skill) -> report list` | 体检报告初始化 |
| `ra_check_integer` | `(m, rep, tol) -> rep` | 整数性检查 |
| `ra_check_dim` | `(m, rep, min_rows, min_cols) -> rep` | 维度检查 |
| `ra_check_dup_rownames` | `(m, rep) -> rep` | 行名重复 |
| `ra_check_na` | `(m, rep, max_ratio) -> rep` | NA 比例 |
| `ra_check_negative` | `(m, rep) -> rep` | 负值 |
| `ra_check_colnames_match` | `(m, group_file, rep) -> rep` | 样本名对齐（含拼写变体提示） |
| `ra_check_replicates` | `(m, group_file, rep, min_n) -> rep` | 组内重复数 |
| `ra_report_write` | `(rep, path)` | 写 validation_report.json |

**契约**：所有生成脚本第一行 `source(ra_runtime.R)`；缺失则守卫拒绝。runtime 改动需跑 `tests/test_runtime.R`。

## 附录 F：版本变更对照（v1 → v2 → v3）

| 主题 | v1.0 | v2.0 | v3.0 |
|---|---|---|---|
| 核心原则 | 3 条 | 5 条 | **6 条**（新增"确定性优先"） |
| skill.md frontmatter | 4 字段 | 9 字段 | **13 字段**（+risk_level/doc_lang/changelog/breaking；requires 带版本约束；examples_index 结构化） |
| skill.md 正文区块 | 7 区块 | 8 区块（示例索引） | 8 区块（示例索引移入 frontmatter，第 8 区块改为补充说明） |
| 技能间协作 | 未定义 | artifact 契约 + manifest | + **原子写入/锁/备份**、**stale BFS 算法与清除规则**、**artifact id 体系** |
| 参数继承 | 无 | project/skill 两级 | **四级优先级**（当轮 > artifact meta > skill > project），冲突提示 |
| 澄清访谈 | 无边界 | 继承 + 2 轮上限 | + 阻断体检不计轮次、继承值计入 params_hash |
| 交互式检查点 | 无 | 暂停/续跑/建议值 | + **检查点参数变更一致性**（stale 传播、superseded_by、旧产物保留） |
| 数据体检 | 无 | 7 项检查、阻断/警告分级 | + **模板库**（7 个模板 + _common.R）、报告 schema、缓存去重、10s 目标 |
| 执行守卫 | 无 | 超时/路径/黑名单 | + **双模检查**（risk_level 分流）、**AST 级白名单**、**拒绝日志与豁免治理反馈环**、执行快照 |
| 错误恢复 | 零散条目 | 四分类 + 2 次上限 | + **error_patterns.yaml 配置化**（全局+技能级合并）、hint_for_llm、auto_action |
| 上下文管理 | 全量加载 | 三层加载 | + **L2 确定性 trigger 索引**（不走 LLM 选示例）、未登记示例不加载 |
| 技能管理 | 扫描加载 | L0 索引 + 路由规则 | + **启动六项校验**、**版本兼容性**、**依赖拓扑/循环检测**、compat_unverified |
| 进度/中断 | 无 | 流式回显 + SIGINT | + **.progress.json 轮询机制**（不依赖 stdout buffer）、ra_runtime.R 公共层 |
| 验收 | 无 | golden dataset 概念 | + **11 项 DoD 清单**、**三类容差断言**（assertions.yaml 标准化）、版本发布清单 |
| 日志 | 无 | logs/ 目录 | + **轮转策略**（主日志 10MB×5、guard_reject 截断、manifest 引用日志永不删） |
| 配置 | 提及 config.yaml | 完整 schema | + **环境变量覆盖**、外置 dangerous_patterns、preflight/manifest/ui 分节 |
| 文档语言 | 中文 | 中文 | + **多语言 user_guide**（doc_lang 声明、回退链） |
| 附录 | 无 | A 模板 / B config / C 术语 | + **D 错误模式指南 / E ra_runtime 接口 / F 版本对照** |

