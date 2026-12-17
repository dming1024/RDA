from datetime import datetime
from typing import Any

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


class ParamInfo(BaseModel):
    name: str
    type: str
    required: bool
    default: Any = None
    enum: list[Any] | None = None
    pattern: str | None = None


class SkillInfo(BaseModel):
    name: str
    version: str
    language: str
    description: str
    params: list[ParamInfo]
    inputs: list[str]
    outputs: list[str]


class ExecuteRequest(BaseModel):
    skill: str
    inputs: dict[str, str] = {}
    params: dict[str, Any] = {}


class RunArtifactOut(BaseModel):
    artifact: str
    kind: str
    path: str
    size_bytes: int
    sha256: str


class ExecuteResponse(BaseModel):
    task_id: str
    run_id: str
    skill: str
    ok: bool
    exit_code: int
    params: dict[str, Any]
    inputs: dict[str, str]
    input_hashes: dict[str, str]
    summary: dict[str, Any] | None
    artifacts: list[RunArtifactOut]
    workspace: str
    stdout: str
    stderr: str


class ArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    task_id: str
    kind: str
    path: str
    sha256: str | None
    size_bytes: int
    inference_type: str | None
    meta_json: dict | None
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


class ChatRequest(BaseModel):
    content: str | None = None
    action: str = "message"  # message | confirm_run
    attachments: dict[str, str] = {}
    skill: str | None = None


class ProposalOut(BaseModel):
    skill: str
    inputs: dict[str, str]
    params: dict[str, Any]
    defaults_applied: list[str] = []
    adaptation: list[dict[str, Any]] = []


class ChatResponse(BaseModel):
    task_id: str
    state: str
    action: str
    assistant: MessageOut
    missing_fields: list[str]
    question: str | None
    proposal: ProposalOut | None
    context: list[ContextItemOut]
    execution: ExecuteResponse | None
    degraded: bool
    note: str | None


class ProjectChatRequest(BaseModel):
    content: str | None = None
    action: str = "message"  # message | confirm | cancel
    attachments: dict[str, str] = {}
    skill: str | None = None


class ProjectMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    project_id: str
    task_id: str | None
    role: str
    message_type: str
    content: str
    payload_json: dict | None = None
    created_at: datetime


class ProjectContextOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    field_key: str
    value_json: dict | None
    status: str
    source: str | None
    evidence_text: str | None
    version: int
    updated_at: datetime


class ProjectFileOut(BaseModel):
    path: str
    rel_path: str
    name: str
    suffix: str
    size_bytes: int
    role: str
    columns: list[str] = []
    file_format: str


class ProjectChatResponse(BaseModel):
    project_id: str
    state: str
    intent: str
    action: str
    skill: str | None
    task_id: str | None
    assistant: ProjectMessageOut
    missing_fields: list[str] = []
    question: str | None = None
    proposal: ProposalOut | None = None
    context: list[ProjectContextOut] = []
    execution: ExecuteResponse | None = None
    artifacts: list[RunArtifactOut] = []
    degraded: bool = False
    note: str | None = None
