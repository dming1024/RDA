export interface Health {
  status: string;
  db: string;
  version: string;
  env: string;
}

export interface Project {
  id: string;
  name: string;
  description: string | null;
  data_root: string | null;
  created_at: string;
}

export interface SkillParam {
  name: string;
  type: string;
  required: boolean;
  default: unknown;
  enum: unknown[] | null;
  pattern: string | null;
}

export interface SkillInfo {
  name: string;
  version: string;
  language: string;
  description: string;
  params: SkillParam[];
  inputs: string[];
  outputs: string[];
}

export interface ProjectMessage {
  id: string;
  project_id: string;
  task_id: string | null;
  role: string;
  message_type: string;
  content: string;
  payload_json: Record<string, unknown> | null;
  created_at: string;
}

export interface ContextItem {
  field_key: string;
  value_json: { value?: unknown } | null;
  status: string;
  source: string | null;
  evidence_text: string | null;
  version: number;
  updated_at: string;
}

export interface RunArtifact {
  artifact: string;
  kind: string;
  path: string;
  size_bytes: number;
  sha256: string;
}

export interface ArtifactRow {
  id: string;
  task_id: string;
  kind: string;
  path: string;
  sha256: string | null;
  size_bytes: number;
  meta_json: Record<string, unknown> | null;
  created_at: string;
}

export interface TaskRow {
  id: string;
  project_id: string;
  title: string;
  analysis_type: string | null;
  state: string;
  created_at: string;
}

export interface ProjectFile {
  path: string;
  rel_path: string;
  name: string;
  suffix: string;
  size_bytes: number;
  role: string;
  columns: string[];
  file_format: string;
}

export interface Proposal {
  skill: string;
  inputs: Record<string, string>;
  params: Record<string, unknown>;
  defaults_applied: string[];
}

export interface ExecutionResponse {
  task_id: string;
  run_id: string;
  skill: string;
  ok: boolean;
  exit_code: number;
  params: Record<string, unknown>;
  inputs: Record<string, string>;
  input_hashes: Record<string, string>;
  summary: Record<string, unknown> | null;
  artifacts: RunArtifact[];
  workspace: string;
  stdout: string;
  stderr: string;
}

export interface ProjectChatResponse {
  project_id: string;
  state: string;
  intent: string;
  action: string;
  skill: string | null;
  task_id: string | null;
  assistant: ProjectMessage;
  missing_fields: string[];
  question: string | null;
  proposal: Proposal | null;
  context: ContextItem[];
  execution: ExecutionResponse | null;
  artifacts: RunArtifact[];
  degraded: boolean;
  note: string | null;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let detail = "";
    try {
      const body = await resp.json();
      detail = typeof body?.detail === "string" ? body.detail : JSON.stringify(body);
    } catch {
      detail = await resp.text();
    }
    throw new Error(`${resp.status}: ${detail}`);
  }
  return (await resp.json()) as T;
}

export async function getHealth(): Promise<Health> {
  return request<Health>("/api/v1/health");
}

export async function listSkills(): Promise<SkillInfo[]> {
  return request<SkillInfo[]>("/api/v1/skills");
}

export async function listProjects(): Promise<Project[]> {
  return request<Project[]>("/api/v1/projects");
}

export async function createProject(payload: {
  name: string;
  description?: string;
  data_root?: string;
}): Promise<Project> {
  return request<Project>("/api/v1/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function getProjectMessages(projectId: string): Promise<ProjectMessage[]> {
  return request<ProjectMessage[]>(`/api/v1/projects/${projectId}/messages`);
}

export async function getProjectContext(projectId: string): Promise<ContextItem[]> {
  return request<ContextItem[]>(`/api/v1/projects/${projectId}/context`);
}

export async function getProjectArtifacts(projectId: string): Promise<ArtifactRow[]> {
  return request<ArtifactRow[]>(`/api/v1/projects/${projectId}/artifacts`);
}

export async function getProjectTasks(projectId: string): Promise<TaskRow[]> {
  return request<TaskRow[]>(`/api/v1/projects/${projectId}/tasks`);
}

export async function getProjectFiles(projectId: string): Promise<ProjectFile[]> {
  return request<ProjectFile[]>(`/api/v1/projects/${projectId}/files`);
}

export async function projectChat(
  projectId: string,
  payload: {
    content?: string | null;
    action?: "message" | "confirm" | "cancel";
    attachments?: Record<string, string>;
    skill?: string | null;
  },
): Promise<ProjectChatResponse> {
  return request<ProjectChatResponse>(`/api/v1/projects/${projectId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function artifactDownloadUrl(taskId: string, artifactId: string): string {
  return `/api/v1/tasks/${taskId}/artifacts/${artifactId}/download`;
}
