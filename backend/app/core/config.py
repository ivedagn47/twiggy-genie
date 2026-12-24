from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy"
    access_token_ttl_minutes: int = 60 * 24 * 7
    cors_origins: list[str] = ["http://localhost:3000"]
    # Web app session cookie. In production set COOKIE_SECURE=true.
    cookie_name: str = "twiggy_token"
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    # Host headers /mcp accepts (DNS-rebinding protection). Add the deployed host, e.g. "api.example.com".
    mcp_allowed_hosts: list[str] = [
        "localhost",
        "localhost:*",
        "127.0.0.1",
        "127.0.0.1:*",
        "[::1]:*",
    ]

    confirmation_ttl_seconds: int = 300
    high_value_threshold: int = 2000
    sim_step_seconds: int = 15  # time between lifecycle stages
    travel_speed_kmh: float = 20.0
    pickup_buffer_minutes: int = 5
    enable_eval_token: bool = True

    # Genie's LLM: any OpenAI-compatible endpoint with tool calling (default: Gemini's).
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_api_key: str = ""
    llm_model: str = ""
    # USD per million tokens, for the run log's cost column. 0 for free models.
    llm_input_cost_per_mtok: float = 0.0
    llm_output_cost_per_mtok: float = 0.0
    # The MCP endpoint Genie calls as a client (this same server).
    genie_mcp_url: str = "http://127.0.0.1:8000/mcp"
    genie_max_tool_rounds: int = 8

    dataset_dir: Path = REPO_DIR / "data" / "twiggy_genie_v1"


@lru_cache
def get_settings() -> Settings:
    return Settings()
