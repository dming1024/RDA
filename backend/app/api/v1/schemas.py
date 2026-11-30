from datetime import datetime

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
