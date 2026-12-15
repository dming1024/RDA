import os

os.environ.setdefault("RDA_ENV", "test")
# Keep tests hermetic even when a developer has a local backend/.env.
os.environ.setdefault("RDA_LLM_PROVIDER", "disabled")
os.environ.setdefault("RDA_LLM_BASE_URL", "")
os.environ.setdefault("RDA_LLM_MODEL", "")
os.environ.setdefault("RDA_LLM_API_KEY", "")
os.environ.setdefault("RDA_ALLOWED_DATA_ROOTS", "")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.db.models  # noqa: E402,F401
from app.db.base import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
