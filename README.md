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
cd backend && uv sync && uv run pytest
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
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
- R 运行时镜像构建在当前环境因无法访问 Docker Hub 而**未通过**（见 `runtime/README.md`）。
- 健康检查只表示服务在线，**不代表分析结果可信**。
