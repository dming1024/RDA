from fastapi import APIRouter

from app.api.v1 import context, health, messages, projects, tasks

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(projects.router)
api_router.include_router(tasks.router)
api_router.include_router(messages.router)
api_router.include_router(context.router)
