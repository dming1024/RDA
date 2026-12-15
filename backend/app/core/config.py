from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RDA_", env_file=".env", extra="ignore")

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
