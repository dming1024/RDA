import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

import app.db.models  # noqa: F401  register all tables
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.base import Base, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if s.env != "test":
        setup_logging(s.log_level, os.path.join(s.data_dir, "logs"))
        os.makedirs(s.data_dir, exist_ok=True)
        Base.metadata.create_all(engine)
    yield


app = FastAPI(title="R-Discovery Agent", version="0.1.0", lifespan=lifespan)
app.include_router(api_router, prefix="/api/v1")
