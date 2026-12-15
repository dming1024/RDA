from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_PROJECT_ROOT = _BACKEND_DIR.parent


def _env_files() -> tuple[str, ...]:
    """Load .env from repo root or backend/, independent of cwd.

    Precedence (low -> high): repo root <.env>, backend/.env, then a .env in
    the current working directory if it is a different file. Real process
    environment variables still take precedence over all dotenv files.
    """
    candidates = [_PROJECT_ROOT / ".env", _BACKEND_DIR / ".env"]
    seen = {p.resolve() for p in candidates}
    cwd_env = Path.cwd() / ".env"
    if cwd_env.resolve() not in seen:
        candidates.append(cwd_env)
    return tuple(str(p) for p in candidates)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RDA_", env_file=_env_files(), extra="ignore"
    )

    env: str = "dev"
    database_url: str = "sqlite:///./data/rda.db"
    data_dir: str = "./data"
    skills_dir: str = "./skills"
    # Deprecated compatibility field; data roots are now confirmed in chat.
    allowed_data_roots: str = ""
    llm_provider: str = "disabled"  # ollama | openai | disabled
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    llm_timeout_sec: float = 60.0
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    def allowed_root_list(self) -> list[str]:
        return [p for p in self.allowed_data_roots.split(":") if p]


@lru_cache
def get_settings() -> Settings:
    return Settings()
