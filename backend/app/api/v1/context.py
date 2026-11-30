from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import ContextItemOut
from app.db.base import get_db
from app.db.models import ScientificContext, Task

router = APIRouter(prefix="/tasks", tags=["context"])


@router.get("/{task_id}/context", response_model=list[ContextItemOut])
def get_context(task_id: str, db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    stmt = select(ScientificContext).where(ScientificContext.task_id == task_id)
    return list(db.execute(stmt).scalars())
