from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy"
    auth_secret: str = "dev-secret-change-me"
    access_token_ttl_minutes: int = 60 * 24 * 7
    cors_origins: list[str] = ["http://localhost:3000"]

    confirmation_ttl_seconds: int = 300
    high_value_threshold: int = 2000
    sim_step_seconds: int = 15
    enable_eval_token: bool = True

    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_api_key: str = ""
    llm_model: str = ""

    dataset_dir: Path = REPO_DIR / "data" / "twiggy_genie_v1"


@lru_cache
def get_settings() -> Settings:
    return Settings()
