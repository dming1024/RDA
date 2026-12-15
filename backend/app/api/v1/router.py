from fastapi import APIRouter

from app.api.v1 import (
    chat,
    context,
    execute,
    health,
    messages,
    project_chat,
    projects,
    skills,
    tasks,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(projects.router)
api_router.include_router(tasks.router)
api_router.include_router(messages.router)
api_router.include_router(context.router)
api_router.include_router(skills.router)
api_router.include_router(execute.router)
api_router.include_router(chat.router)
api_router.include_router(project_chat.router)
