# RDA 后续开发计划（Backlog）

> 记录已确认要做、但暂缓实施的特性。每条包含背景、现状限制、目标设计、兼容性与验收要点，
> 便于后续直接拆成实现计划（`docs/superpowers/plans/`）。

---

## 1. 多步骤工作流 / DAG 编排（Planner 多 tool call + Workflow 状态机）

- **状态**：待排期（2026-12-17 确认方向，晚些开发）
- **优先级**：P2（现有单技能 + 多轮对话可覆盖常规分析流程）
- **提出背景**：用户希望一句话描述多步分析（例如“先做差异分析，再对差异基因做富集分析，
  最后画图”），由 RDA 自动按顺序/依赖编排并执行，而不是每步都要用户再发一轮消息。

### 现状限制

- 规划器每轮只产出一个技能：原生 tool calling 的系统提示要求
  “Call exactly ONE tool per turn”（`backend/app/agent/tooling.py`），
  `_plan_with_tools` 只取 `calls[0]`、忽略多余调用（`backend/app/agent/planner.py`）；
  JSON 规划路径同样只返回一个 `skill`。
- 数据模型是“一个 Task = 一个 skill”：`Task.analysis_type` 为单个技能名，
  一次 `confirm` 只执行一个 skill（`_execute_task`，`backend/app/agent/project_chat.py`）。
- 执行完成后的续接只有特例：`geo_series_matrix_extract` 通过 `_prepare_geo_followup`
  预建一个 `differential_expression` 的 interview 任务；其它技能执行完不会自动产生下一步。
- 现有的多步能力靠“多轮对话 + 项目记忆/产物继承”实现：下一轮用户发消息后，
  `_inherit_project_context` 按 input key 自动绑定上游 artifact（如 `de_result` →
  `latest:de_result`）。**不需要 pipeline 模式即可支持多轮串接，本条目标是“单次规划、自动串行执行多步”。**

### 目标设计

#### 1) Planner：一次返回步骤列表 / DAG

- 原生 tool calling：
  - 方案 A（推荐）：新增编排工具 `plan_workflow`，参数为 `steps: [{step_id, skill, inputs, params, depends_on}]`；
  - 方案 B：允许模型同轮返回多个 skill tool call，由编排器组装成步骤列表。
- JSON 规划降级：`intent` 增加 `workflow`，输出 `steps` 数组与 `depends_on`。
- 每步 args 继续走确定性契约校验（`contract.py` 的 inputs/params 校验、显式/推断接地判定）。
- 校验规则：
  - skill 必须存在于 registry；
  - `depends_on` 必须是已声明 step_id，拒绝环（拓扑排序校验）；
  - 上游产物引用显式化：支持 `step:<step_id>.<artifact>`（或沿用 `latest:<artifact>`
    但限定在 workflow 内解析）；
  - 单步 workflow 退化为现有单技能路径，保持完全兼容。
- 提示词：更新 `TOOL_SYSTEM_PROMPT` / JSON 规划提示，说明多步拆分、产物绑定和“不确定时仍单步 + 追问”。

#### 2) 持久化：Workflow 状态机

- 新增表（或扩展现有 Task 模型）：
  - `Workflow`：`id`、`project_id`、`status`、`plan_json`、`created_at`、`updated_at`；
  - `WorkflowStep`：`id`、`workflow_id`、`step_id`、`skill`、`inputs_json`、`params_json`、
    `depends_on`、`status`、`task_id`（对应既有 Task）、`error`；
  - 或给 `Task` 增加 `workflow_id` / `step_id` / `parent_step_id`，复用任务列表与产物逻辑。
- 状态机：
  - Workflow：`draft → awaiting_approval → running → completed | failed | partially_completed | cancelled`
  - Step：`pending → ready → running → completed | failed | skipped | cancelled`
- 支持重启恢复：服务重启后按持久化状态继续/标记中断步骤。

#### 3) 执行编排

- 用户确认整条 workflow（或可配置为逐步骤确认）后，按依赖拓扑序执行：
  - 每个 ready step 创建一个 Task，复用 `execute_and_record`、产物记录与项目记忆更新；
  - 在执行前解析输入的产物引用（上游 step 产出的 artifact 路径）；
  - 某步失败时停止下游步骤，保留已成功步骤产物，支持 retry / skip / 修改参数后继续；
  - 重跑某一步时，下游依赖步骤标记为 stale 需要重跑。
- 复用现有 `_execute_task` 中的结果解读/产物 payload 逻辑，把“执行一个 Task”提取为可复用的步骤执行函数。

#### 4) API / 前端 / CLI

- 提案 payload 增加 `workflow` 结构（steps + depends_on + 状态），保留现有 `skill` 字段兼容单步。
- 前端工作台：展示步骤列表/拓扑关系、每步状态与产物，支持整条确认、单步重试/取消。
- CLI：交互模式展示多步提案并确认；保持单步输入行为不变。

#### 5) 兼容与迁移

- 现有单技能对话、规则回退（`rules.py`）、项目记忆与 artifact 继承保持稳定（单步即 1-step workflow）。
- `_prepare_geo_followup` 的 GEO 拆分 → 差异分析续接可在后续迁移为两步 workflow 的特例/模板。

### 非目标（本次不做）

- 任意循环/条件分支/运行时动态改图（首版只支持静态 DAG）；
- 自动跳过所有人工确认（审批策略单独设计）；
- 并行执行相互独立的步骤（首版串行拓扑序即可，后续再考虑并发）。

### 验收要点

- 一句话给出两步/三步需求（如“差异分析 → 富集分析 → 可视化”）时，planner 产出
  DAG 步骤列表并正确绑定 `de_result` 等上游产物，单次确认后自动依次执行。
- 非法计划被拒绝：未知 skill、未声明依赖、循环依赖、上游产物缺失。
- 中间步骤失败：下游不执行，状态可查，支持重试或跳过；重启后可恢复状态。
- 现有单技能对话、规则回退、项目记忆继承、GEO 续接相关测试全部保持通过。
- 新增测试：planner 多步规划、DAG 校验、DE → 富集端到端自动执行、失败恢复、重启恢复、向后兼容。

---

## 2. 输入自适配层（契约 schema + 数据体检 + 声明式预处理 / LLM 诊断与受控代码生成）

- **状态**：**部分实现（2026-12-17）**：P1a（输入 `format` 契约/profile）、P1b（确定性 pre-flight 体检 + 声明式适配器库 + 对话集成 + 测试）与 P1c 的受控声明式 LLM 计划（受限算子 + 复检校验）已落地；Tier 2 的沙箱代码生成兜底与全量算子扩展仍待排期。
- **优先级**：P1（直接影响技能能否被真实用户数据触发；与 #1 DAG 编排天然衔接）
- **提出背景**：用户数据可能不符合 skill 约定格式（如表达矩阵转置、分组表宽表、
  样本名不一致、列名不标准、分隔符/编码不同），RDA 目前能识别需求并选中差异分析 skill，
  但执行会失败或静态错误。期望 RDA 能自动诊断并预处理成 skill 要求的输入后成功分析。

### 现状限制

- `contract.py` 的 `InputSpec` 只有 `key/required/description`，输入格式只写在自然语言
  `description` 里，没有机器可读的表单 schema（对比：outputs 已有 `kind/path/schema`）。
- `context.py` 的 `compute_readiness` 只校验输入文件存在且在允许路径内，不做内容体检。
- `runner.py` 的 `_resolve_inputs` 只做文件拷贝并调用 R 入口；格式不符会在 R 运行时报错
  （或静默产生错误结果），且已经消耗一次执行。
- `discovery.py` 只读表头做粗粒度角色猜测（header 前 50 列），无方向/类型/样本匹配检查。
- `project.md` v3 已设计 pre-flight 数据体检（§7）与执行守卫，但未实现，且只覆盖校验，
  不包含自动适配/预处理。
- （2026-12-17 更新）上述限制已在 `app/skills/contract.py`（InputSpec.format/schema）、
  `app/execution/preflight.py` / `adapters.py` 与 `app/agent/project_chat.py` 中实现；
  原列表保留作为设计背景。
- 违反原则风险：必须坚持“核心统计来自技能库、LLM 不生成分析代码”；
  预处理代码生成必须受限、可审计、可复现。

### 目标设计

#### 1) 输入契约 schema 化

- 在 `skill.md` frontmatter 的 inputs 增加机器可读约束，例如：
  ```yaml
  counts:
    type: file
    format: profile:counts_matrix   # 或内联 schema
  ```
- 内置输入档（profile）库，例如 `profiles.yaml`：
  - `counts_matrix`：表格、行=基因、第一列为 gene id、其余列=sample、数值型、默认需非负整数；
  - `sample_group_table`：列 `sample`、`group`（或别名映射），样本唯一，与 counts 列名可对齐；
  - `de_result_table`：列 `gene, logFC, pvalue, padj`；
  - `gmt` / `series_matrix` 等。
- 支持约束：必需列/角色、dtype、唯一性、NA 规则、样本名对齐规则、方向（长/宽/转置）。
- 与 outputs schema 对称，作为适配层的“目标规范”。

#### 2) Pre-flight 数据体检（确定性）

- 新增 `execution/preflight.py` + 模板库（复用 project.md §7 设计）：
  - 读表头 + 抽样前 N 行，检测分隔符/编码/引号/跳过行、行列数、方向猜测、重复基因/样本、
    数值解析率、整数性、NA、组内样本数、样本名差异（只在矩阵/只在分组表/疑似大小写或后缀变体）、
    分组标签、宽表/长表结构；
  - 输出 `validation_report.json`（`observed_schema`、`issues[]`、严重级别
    `block/warn/info`、建议变换），按文件 sha256 缓存，同文件不重复体检；
  - 体检目标 < 10s（大文件抽样），纯确定性、无 LLM。

#### 3) 声明式数据适配器库（核心）

- 新增 `execution/adapters/`，提供一组确定性、可组合、可测试的变换算子（JSON DSL 描述计划，
  由宿主/脚本执行，不让 LLM 写自由代码）：
  - 读取类：sep/encoding/header 行/跳过行/指定 sheet；
  - 结构调整：转置、选择/重命名列、设置 gene id 列、行列旋转；
  - 分组表：宽表转长表、列重命名、sample 列提取、样本名规范化（trim/大小写/去后缀）、
    counts 与 group 样本对齐（交集/并集策略显式声明）；
  - 数据清洗：NA 策略、min_count 过滤、重复基因聚合策略、类型转换、log/非 counts 标记提示；
  - 基因 ID 转换（仅在提供注释文件 artifact 时）、分组标签/contrast 名称映射；
  - 每个算子声明输入/输出 schema、前置条件，执行后输出预览与差异报告。
- 适配产物写入项目工作区 `normalized/<key>.*`，登记为 artifact（如 `normalized:counts` /
  `normalized:group`），保留原文件只读不改，记录父文件 sha256 + 变换计划 provenance。
- 下游技能/后续任务可直接继承 normalized artifact（复用现有 project memory/artifact 继承）。

#### 4) 对话与状态机集成

- 就绪度新增状态（或步骤）：绑定输入 → 体检 → `ready | needs_adaptation | blocked`。
- `needs_adaptation` 时自动生成“适配提案”（展示识别到的问题 + 拟执行的变换步骤 + 预览），
  用户确认后先执行适配任务/步骤，再复检（必须通过目标 schema 才允许进入技能执行）；
  纯机械且低风险变换可配置自动执行，涉及语义映射（分组标签、基因 ID、样本取舍、
  contrast 方向）必须用户确认。
- `blocked`（如缺重复、无分组信息）给出诊断与可选项，回到追问。
- 与 #1 工作流/DAG 对接：适配作为工作流的前置 step，产物自动绑定到下游 skill 输入。

#### 5) LLM 的两种使用边界

- **Tier 1（默认推荐）**：LLM 只做诊断与选配——输入精简的 `validation_report` + 表头/样本行
  + 适配算子目录，输出受 schema 校验的声明式计划 JSON（ops + params + 置信度 + 证据），
  不接触全量数据、不生成代码；计划可重放。
- **Tier 2（受控兜底，可选开关）**：算子库 insufficient 时，LLM 生成一次性预处理脚本：
  - 在隔离暂存工作区执行（副本输入、超时、禁用网络、静态检查禁止删除/系统调用/越界读写）；
  - 脚本输出必须通过目标输入 schema 校验与体检，且需用户确认；
  - 脚本/参数/输入哈希落 provenance；验证通过后可沉淀为新的适配器模板；
  - 仍不得修改用户原文件、不得生成/修改分析统计代码（仅做 I/O 整形）。

#### 6) 效率与测试

- 确定性优先：格式正常时零额外 LLM 调用；仅体检不通过时触发诊断；结果按文件指纹缓存；
  常见格式复用适配模板。
- 不把大文件原文发给 LLM：仅表头、抽样行、统计摘要与诊断；隐私敏感可走本地 LLM。
- 测试与 fixture：转置矩阵、宽表分组、样本名后缀/大小写差异、CSV 索引列、Excel 多 sheet、
  重复基因/NA/非数值、log 转换标记、基因 symbol/Ensembl、无重复组（阻断）等。
- 新增测试：schema 校验、体检模板、每个适配算子、适配→复检→技能端到端
  （如把转置 counts + 宽表 group 自动整理后成功跑 differential_expression）、
  不可修复回到追问、原文件不变与 provenance 完整性。

### 非目标

- 不让 LLM 直接编写或修改差异分析等核心统计代码；
- 不自动猜测分组语义/基因 ID 映射并静默执行（需确认或明确标注）；
- 不做在线数据下载/外部数据库补全（首版仅本地文件与本地注释 artifact）。

### 验收要点

- 上传/指定一个与 skill 约定不一致的 counts（如样本×基因转置）与 group（如宽表或列名不同），
  对话中能识别差异分析需求，给出清晰的输入体检诊断与适配提案，确认后生成 normalized artifact
  并成功执行 differential_expression。
- 体检报告、适配计划、父文件哈希与变换步骤可追溯，原文件未被修改。
- 不可自动修复的输入回到追问并给出可操作建议，而不是直接执行失败或静默错误。
