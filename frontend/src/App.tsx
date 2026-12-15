import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  artifactDownloadUrl,
  createProject,
  getHealth,
  getProjectArtifacts,
  getProjectContext,
  getProjectFiles,
  getProjectMessages,
  getProjectTasks,
  listProjects,
  listSkills,
  projectChat,
  type ArtifactRow,
  type ContextItem,
  type Health,
  type Project,
  type ProjectChatResponse,
  type ProjectFile,
  type ProjectMessage,
  type SkillInfo,
  type TaskRow,
} from "./lib/api";
import "./App.css";

function parseAttachments(raw: string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const part of raw.split(/[;\n,]+/)) {
    const trimmed = part.trim();
    if (!trimmed) continue;
    const idx = trimmed.indexOf("=");
    if (idx <= 0) continue;
    const key = trimmed.slice(0, idx).trim();
    const value = trimmed.slice(idx + 1).trim();
    if (key && value) result[key] = value;
  }
  return result;
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function truncate(text: string, max = 200): string {
  if (text.length <= max) return text;
  return text.slice(0, max) + "…";
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ProjectMessage[]>([]);
  const [context, setContext] = useState<ContextItem[]>([]);
  const [artifacts, setArtifacts] = useState<ArtifactRow[]>([]);
  const [files, setFiles] = useState<ProjectFile[]>([]);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [lastResponse, setLastResponse] = useState<ProjectChatResponse | null>(null);
  const [input, setInput] = useState("");
  const [attachmentsRaw, setAttachmentsRaw] = useState("");
  const [selectedSkill, setSelectedSkill] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [newName, setNewName] = useState("");
  const [newDataRoot, setNewDataRoot] = useState("");
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const selectedProject = useMemo(
    () => projects.find((p) => p.id === selectedId) ?? null,
    [projects, selectedId],
  );
  const pendingProposal =
    lastResponse?.state === "awaiting_execution_approval" ? lastResponse.proposal : null;

  useEffect(() => {
    getHealth().then(setHealth).catch((e) => setHealthError(String(e)));
    listSkills().then(setSkills).catch(() => setSkills([]));
    listProjects().then(setProjects).catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  async function refreshProject(projectId: string) {
    const [msgs, ctx, arts, fls, tks] = await Promise.all([
      getProjectMessages(projectId),
      getProjectContext(projectId),
      getProjectArtifacts(projectId),
      getProjectFiles(projectId),
      getProjectTasks(projectId),
    ]);
    setMessages(msgs);
    setContext(ctx);
    setArtifacts(arts);
    setFiles(fls);
    setTasks(tks);
  }

  async function selectProject(projectId: string) {
    setSelectedId(projectId);
    setLastResponse(null);
    setError(null);
    try {
      await refreshProject(projectId);
    } catch (e) {
      setError(String(e));
    }
  }

  async function handleCreateProject(e: FormEvent) {
    e.preventDefault();
    if (!newName.trim()) return;
    setError(null);
    try {
      const project = await createProject({
        name: newName.trim(),
        data_root: newDataRoot.trim() || undefined,
      });
      setProjects((prev) => [...prev, project]);
      setNewName("");
      setNewDataRoot("");
      await selectProject(project.id);
    } catch (err) {
      setError(String(err));
    }
  }

  async function sendChat(action: "message" | "confirm" | "cancel", content?: string) {
    if (!selectedId || busy) return;
    setBusy(true);
    setError(null);
    try {
      const attachments = action === "message" ? parseAttachments(attachmentsRaw) : {};
      const resp = await projectChat(selectedId, {
        action,
        content: action === "message" ? (content ?? input) : content ?? null,
        attachments,
        skill: action === "message" && selectedSkill ? selectedSkill : undefined,
      });
      setLastResponse(resp);
      if (action === "message") setInput("");
      await refreshProject(selectedId);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!input.trim() || busy) return;
    void sendChat("message");
  }

  return (
    <div className="workspace">
      <header className="topbar">
        <span className="brand">R-Discovery Agent</span>
        <span
          className={"dot " + (health ? "ok" : healthError ? "err" : "wait")}
        />
        <span className="status">
          {health
            ? `service online · db ${health.db} · v${health.version}`
            : healthError
              ? "service offline"
              : "connecting…"}
        </span>
      </header>
      <main className="panels">
        <aside className="panel left">
          <h3>Projects</h3>
          <form className="stack" onSubmit={handleCreateProject}>
            <input
              placeholder="项目名称"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
            />
            <input
              placeholder="数据目录（可选，绝对路径）"
              value={newDataRoot}
              onChange={(e) => setNewDataRoot(e.target.value)}
            />
            <button type="submit">新建项目</button>
          </form>
          <ul className="list">
            {projects.map((p) => (
              <li key={p.id}>
                <button
                  className={"link " + (p.id === selectedId ? "active" : "")}
                  onClick={() => void selectProject(p.id)}
                >
                  <span>{p.name}</span>
                  <small>{p.data_root || "无数据目录"}</small>
                </button>
              </li>
            ))}
            {projects.length === 0 && <li className="muted">暂无项目</li>}
          </ul>
          <h3>Skills</h3>
          <ul className="list small">
            {skills.map((s) => (
              <li key={s.name} title={s.description}>
                <strong>{s.name}</strong>
                <small>{s.description}</small>
              </li>
            ))}
          </ul>
        </aside>

        <section className="panel center">
          <h3>
            Conversation
            {selectedProject ? ` · ${selectedProject.name}` : ""}
          </h3>
          {!selectedProject && (
            <p className="muted">请选择或新建一个项目开始分析。</p>
          )}
          {selectedProject && (
            <>
              <div className="messages">
                {messages.map((m) => (
                  <div key={m.id} className={`message ${m.role}`}>
                    <div className="meta">
                      {m.role} · {m.message_type}
                      {m.task_id ? ` · task ${m.task_id.slice(0, 8)}` : ""}
                    </div>
                    <div className="content">{m.content}</div>
                  </div>
                ))}
                {messages.length === 0 && (
                  <p className="muted">
                    用自然语言描述你的分析需求，例如“先做数据质控探索”或“比较 treated
                    和 control 做差异分析，用 edger”。数据可放在项目数据目录中自动发现。
                  </p>
                )}
                {pendingProposal && (
                  <div className="proposal">
                    <div className="proposal-title">待确认方案</div>
                    <pre>{formatValue(pendingProposal)}</pre>
                    <div className="row">
                      <button
                        disabled={busy}
                        onClick={() => void sendChat("confirm")}
                      >
                        确认并运行
                      </button>
                      <button
                        className="secondary"
                        disabled={busy}
                        onClick={() => void sendChat("cancel")}
                      >
                        取消
                      </button>
                    </div>
                  </div>
                )}
                <div ref={messagesEndRef} />
              </div>
              {error && <div className="error">{error}</div>}
              <form className="composer" onSubmit={handleSubmit}>
                <div className="row">
                  <select
                    value={selectedSkill}
                    onChange={(e) => setSelectedSkill(e.target.value)}
                  >
                    <option value="">自动选择技能 (LLM)</option>
                    {skills.map((s) => (
                      <option key={s.name} value={s.name}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                  <input
                    className="grow"
                    placeholder="可选附件，如 counts=/abs/counts.csv; group=/abs/group.csv"
                    value={attachmentsRaw}
                    onChange={(e) => setAttachmentsRaw(e.target.value)}
                  />
                </div>
                <div className="row">
                  <textarea
                    rows={2}
                    placeholder="描述分析需求，或回复“确认/取消”…"
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        if (input.trim() && !busy) void sendChat("message");
                      }
                    }}
                  />
                  <button type="submit" disabled={busy || !input.trim()}>
                    {busy ? "处理中…" : "发送"}
                  </button>
                </div>
              </form>
            </>
          )}
        </section>

        <aside className="panel right">
          <h3>Project Context</h3>
          {lastResponse && (
            <div className="badges">
              <span>state: {lastResponse.state}</span>
              <span>intent: {lastResponse.intent}</span>
              {lastResponse.skill && <span>skill: {lastResponse.skill}</span>}
              {lastResponse.degraded && <span className="warn">degraded</span>}
            </div>
          )}
          {lastResponse?.note && <p className="note">{lastResponse.note}</p>}
          {!selectedProject && <p className="muted">未选择项目</p>}
          {selectedProject && (
            <>
              <h4>发现的数据文件</h4>
              <ul className="list small">
                {files.map((f) => (
                  <li key={f.path} title={f.path}>
                    <strong>{f.rel_path}</strong>
                    <small>
                      {f.role} · {f.columns.length ? f.columns.slice(0, 5).join(", ") : f.suffix}
                    </small>
                  </li>
                ))}
                {files.length === 0 && (
                  <li className="muted">数据目录为空或未授权</li>
                )}
              </ul>

              <h4>记忆 / 上下文</h4>
              <ul className="list small">
                {context
                  .filter((c) => !c.field_key.startsWith("last_artifacts"))
                  .map((c) => (
                    <li key={c.field_key}>
                      <strong>{c.field_key}</strong>
                      <small>{truncate(formatValue(c.value_json?.value), 160)}</small>
                    </li>
                  ))}
                {context.length === 0 && <li className="muted">尚无上下文</li>}
              </ul>

              <h4>产物</h4>
              <ul className="list small">
                {artifacts.map((a) => (
                  <li key={a.id}>
                    <a href={artifactDownloadUrl(a.task_id, a.id)} target="_blank" rel="noreferrer">
                      {String(a.meta_json?.artifact ?? a.kind)} ({a.kind})
                    </a>
                    <small title={a.path}>{truncate(a.path, 80)}</small>
                  </li>
                ))}
                {artifacts.length === 0 && <li className="muted">尚无产物</li>}
              </ul>

              <h4>任务</h4>
              <ul className="list small">
                {tasks.map((t) => (
                  <li key={t.id}>
                    <strong>
                      {t.analysis_type ?? "task"} · {t.state}
                    </strong>
                    <small>{truncate(t.title, 80)}</small>
                  </li>
                ))}
                {tasks.length === 0 && <li className="muted">尚无任务</li>}
              </ul>
            </>
          )}
        </aside>
      </main>
    </div>
  );
}
