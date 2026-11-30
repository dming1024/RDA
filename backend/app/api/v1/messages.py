from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import MessageCreate, MessageOut
from app.db.base import get_db
from app.db.models import ConversationMessage, Task

router = APIRouter(prefix="/tasks", tags=["messages"])


@router.post("/{task_id}/messages", response_model=MessageOut, status_code=201)
def post_message(task_id: str, payload: MessageCreate, db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    msg = ConversationMessage(
        task_id=task_id,
        role=payload.role,
        message_type=payload.message_type,
        content=payload.content,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


@router.get("/{task_id}/messages", response_model=list[MessageOut])
def list_messages(task_id: str, db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    stmt = (
        select(ConversationMessage)
        .where(ConversationMessage.task_id == task_id)
        .order_by(ConversationMessage.created_at)
    )
    return list(db.execute(stmt).scalars())
