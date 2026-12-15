# RDA M3 — 多轮参数确认与 LLM 抽取（设计）

- 状态：已批准（2026-11-30）
- 范围：M3 子集——结构化上下文抽取 + 科学访谈 + 会话内最终确认后执行
- 上游：规格 §3.3 / §4 / §7 / §17（M3）；已完成的 Skill-as-Library 与 `/execute` 引擎

## 1. 目标

用户在对话里自然语言描述分析需求并提供数据后，Agent：
1. 把自由文本抽取为结构化 `ScientificContext`，带显式溯源三态；
2. 仅追问缺失/未确认的字段，支持一句话抽多字段、更正；
3. 字段齐备后给出"待确认执行"提案；
4. 用户明确确认后调用既有执行引擎运行 skill，返回结果。

核心分析代码仍 100% 来自技能库；LLM 只负责"自由文本 → JSON 补丁"。

## 2. 非目标（本增量不做）

- 全量任务理解/意图分类、`AnalysisPlan` 生成与审批记录（`ApprovalRecord`）。
- 双重审批审计、执行取消、多 LLM 路由、前端。
- Python 技能、Docker 隔离。

## 3. 架构与组件

| 文件 | 职责 |
|------|------|
| `app/agent/llm.py` | Provider 抽象：`OpenAICompatProvider`（stdlib `urllib`，OpenAI/DeepSeek 兼容）、`DisabledProvider`；`get_llm_provider(settings)` 可被依赖覆盖 |
| `app/agent/extract.py` | `extract_turn(...) -> ExtractionResult`；LLM 严格 JSON 抽取，失败/无 key 降级 `rule_extract` |
| `app/agent/context.py` | `ScientificContext`/`ContextRevision` 读写、必填项计算、proposal 组装 |
| `app/agent/interview.py` | 问句模板、肯定判断、状态迁移守卫 |
| `app/execution/service.py` | **新增共享执行服务**：工作区→`run_skill`→落 `Artifact`/`ProvenanceRecord`，供 `/execute` 与 chat 复用 |
| `app/api/v1/chat.py` | `POST /api/v1/tasks/{task_id}/chat` |
| `app/api/v1/schemas.py` | `ChatRequest`/`ChatResponse` 等 |

配置复用 `RDA_LLM_PROVIDER`/`_BASE_URL`/`_MODEL`/`_API_KEY`；新增 `llm_timeout_sec`（默认 60）。

## 4. 数据契约映射

- **上下文**：`ScientificContext(task_id, field_key, value_json={"value": <raw>}, status, source, evidence_text, is_required, version)`。
  - `field_key` ∈ 技能契约的 inputs 键 ∪ params 键。
  - `status` ∈ `file_verified | user_confirmed | agent_inferred | missing`。
  - `source` ∈ `attachment | user_text | rule | llm`。
- **修订**：值或状态变化时写 `ContextRevision` 并 `version += 1`；无变化不写。
- **消息**：用户消息 `role=user/type=text`；Agent 消息 `role=agent`，`type ∈ question|approval_request|result|text|error`。
- **状态**：复用 `Task.state`，仅使用 `created → understanding → interview → awaiting_execution_approval → executing → completed|failed`。
- **执行产出**：`Artifact` + `ProvenanceRecord(record_type="skill_run")`，payload 增加 `confirmed_by="user_turn"` 与触发消息 id。
- **不写** `ApprovalRecord`/`Execution`（避免伪造审批）。

## 5. 一轮对话的数据流

```
POST chat(task_id, {content?, action, attachments?, skill?})
 1. 载入 task；终态(completed/failed/cancelled) → 409
 2. 首轮先在 created→understanding，再按结果进入 interview 或 awaiting_execution_approval
 3. 选技能：请求 `skill`/上下文已定，否则唯一技能直接采用；多技能时由 provider 选择，失败则追问
 4. 存用户消息
 5. action=confirm_run 或 (状态=待确认 且 文本为肯定词) → 确认执行分支
 6. 否则抽取分支：
    a. attachments 键必须是契约 inputs；路径过 allow-list（不过→403）标 file_verified
    b. extract_turn 产出字段补丁（LLM 或规则降级）
    c. 合并上下文（记录修订）
    d. 由契约计算缺失必填项
       缺 → state=interview，生成下一个问题，回复 question
       齐 → 组装 proposal，state=awaiting_execution_approval，回复 approval_request
 7. 单事务提交；返回 ChatResponse
```

**确认执行分支**：要求 `state=awaiting_execution_approval`；调用共享执行服务；`executing`；成功 `completed` 并落产物/溯源，失败 `failed` 并返回错误。执行层错误沿用 `/execute` 映射（参数/契约 422、超时 504）。

**更正**：在待确认或访谈状态下继续发消息即重新抽取；值变化写修订，proposal 由新结果取代。若仍齐备则重新进入待确认。

## 6. 抽取契约

LLM 必须输出严格 JSON：

```json
{"skill": "differential_expression|null",
 "fields": [{"key": "contrast", "value": "treated_vs_control",
             "status": "user_confirmed|agent_inferred", "evidence": "…"}]}
```

校验与降级：
- 去除代码围栏后 `json.loads`；结构不符 → 视为失败。
- `key` 必须在契约 inputs/params 白名单内；越界字段丢弃并记 note。
- params 值按契约类型/enum/pattern 校验；不合法丢弃并记 note。
- `status` 仅接受 `user_confirmed|agent_inferred`，其它按 `agent_inferred`。
- Provider 不可用、超时、HTTP 错误、JSON 非法 → 走规则抽取，响应 `degraded=true` 并给 note。

**规则抽取**（确定性）：识别 `A_vs_B` 对照、`edger|deseq2|limma`、`counts|tpm|fpkm|logcpm`、以及存在的绝对文件路径（按关键词/文件名归类 counts/group）。文本路径标 `user_confirmed, source=rule`。

## 7. 缺失/完成判定与 proposal

- **必填集** = 契约 `inputs.required` ∪ `{param: required 且无默认值}`。
- 输入键完成条件：上下文有值、状态 ∈ `{file_verified,user_confirmed}`、路径存在且过 allow-list。
- 参数键完成条件：状态为 `user_confirmed`、值通过契约校验。
- `agent_inferred` 不算完成：
  - 若为必填键 → 生成"请确认 X=…?"问句；
  - 若为可选键 → **不写入 proposal**（走默认值），proposal 注明默认项。
- **proposal** = `{skill, inputs:{key:abs_path}, params:{...已确认值...}, defaults_applied:[...]}`，并用 `validate_params` 复核一次；复核失败视为字段仍不齐，回到 `interview` 追问（不返回 422）。

问句优先级：缺输入的路径 → 缺必填参数 → 必填参数的推断待确认。模板由契约生成（`description/enum/pattern/default`）；有 LLM 时可润色措辞，但问题内容不变。

## 8. 肯定判断

待确认状态下，`action=confirm_run` 直接确认；若 `action=message`，用确定性肯定词表（`yes/ok/run/confirm/go/好/确认/运行/可以/是`，大小写不敏感、可带标点）判断。非肯定文本按更正/新信息重新抽取。前端可用 `action` 显式按钮，避免歧义。

## 9. 安全与诚实边界

- 附件与文本候选路径均须 `RDA_ALLOWED_DATA_ROOTS` 放行（默认全拒）。
- LLM 只产出字段补丁，不生成分析代码；核心统计恒来自技能库。
- `agent_inferred` 永不静默成为确认；最终执行前有显式用户确认。
- 残余风险：LLM 可能把用户未明说的值标成 `user_confirmed`。缓解：保存 `evidence` 原文、proposal 明确展示、执行前显式确认；该确认不是不可篡改审批。
- 会话内确认仅为轻量确认，**不**等同不可篡改审批；溯源记录触发消息 id。
- 降级必须显式标注（`degraded=true`），不冒充 LLM 结果。

## 10. API 契约

`POST /api/v1/tasks/{task_id}/chat`

```json
{"content": "比较 treated 和 control，counts 在 /abs/counts.csv",
 "action": "message",
 "attachments": {"group": "/abs/group.csv"},
 "skill": null}
```

响应 `ChatResponse`：
- `task_id, state, action`
- `assistant`：`MessageOut`
- `missing_fields: [str]`, `question: str|null`
- `proposal: {skill, inputs, params, defaults_applied}|null`
- `context: [ContextItemOut]`（最新快照）
- `execution: ExecuteResponse|null`
- `degraded: bool`, `note: str|null`

状态码：未知任务/技能 404；附件越界 403；附件键非法或文件不存在 422；非法状态迁移/终态 409；执行超时 504。抽取/复核不通过一律回到追问，不返回 422。

## 11. 共享执行服务（重构）

`app/execution/service.py`：

```python
@dataclass
class ExecutionOutcome:
    run_id: str
    result: RunResult
    summary: dict | None
    inference_type: str | None
    workspace: Path

def execute_and_record(db, task, contract, inputs, params, data_dir) -> ExecutionOutcome
```

职责：`run_id` → `TaskWorkspace.create(..., run_id)` → `run_skill` → 读 summary → `db.add(Artifact...)`/`ProvenanceRecord` → `db.flush()`。**不提交**，由调用方掌握事务。`/execute` 与 chat 共用；现有 `/execute` 行为与响应保持不变。

## 12. 测试

- 单元：规则抽取；假 Provider（合法/围栏/非法 JSON）；上下文 upsert+修订；必填计算（含 agent_inferred 分支）；状态迁移守卫；肯定词。
- 集成（依赖覆盖注入假 Provider）：
  1. 三轮完整流程：提问 → 附件+对照 → "是" → 执行成功、产物与 provenance 落库、state=completed；
  2. 无 LLM 规则降级：一句话带路径+对照即可就绪（`degraded=true`）；
  3. `agent_inferred` 必填需确认后才就绪；可选推断不入 proposal；
  4. 待确认状态下更正参数 → 新 proposal、未执行；
  5. 附件越界 403；终态 409；非法 attachment 键 422。
- 回归：现有 63 项测试在 `/execute` 重构后全绿。

## 13. 决策记录

- 采用方案 A（状态机 + 单次结构化抽取），LLM 仅做 JSON 抽取。
- 收尾方式：会话内最终确认后执行（用户选择）。
- 无 LLM：确定性降级 + 可注入 Provider（用户选择）。
- 输入引用：结构化 attachments 优先、文本路径兜底（用户选择）。
