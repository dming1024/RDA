from app.core.config import Settings


def test_allowed_roots_default_empty():
    s = Settings()
    assert s.allowed_root_list() == []


def test_allowed_roots_from_colon(monkeypatch):
    monkeypatch.setenv("RDA_ALLOWED_DATA_ROOTS", "/home/user/data:/mnt/data")
    s = Settings()
    assert s.allowed_root_list() == ["/home/user/data", "/mnt/data"]


def test_llm_defaults_disabled():
    s = Settings()
    assert s.llm_provider == "disabled"


def test_api_defaults_localhost():
    s = Settings()
    assert s.api_host == "127.0.0.1"
