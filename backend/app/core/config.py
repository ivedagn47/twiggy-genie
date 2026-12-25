from functools import lru_cache
from pathlib import Path

from pydantic import Field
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
    # Order simulator: stages follow each order's own times (accepted ~1 min, preparing ~2 min,
    # out for delivery when the prep time is done, delivered at the ETA). SIM_SPEEDUP divides
    # every offset, e.g. 60 turns a 42-minute order into 42 seconds for a demo.
    sim_speedup: float = Field(1.0, gt=0)
    travel_speed_kmh: float = 20.0
    pickup_buffer_minutes: int = 5
    enable_eval_token: bool = True

    # Genie's LLM: any OpenAI-compatible endpoint with tool calling (default: Gemini's;
    # OpenRouter is https://openrouter.ai/api/v1).
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_api_key: str = ""
    llm_model: str = ""
    # Price table: model id -> [USD per million input tokens, USD per million output tokens].
    # Used for the run log's cost and the eval report. Models not listed fall back to the two
    # LLM_*_COST_PER_MTOK values. Free models cost 0.
    model_prices: dict[str, tuple[float, float]] = {
        "z-ai/glm-5.3:free": (0.0, 0.0),
        "google/gemma-4-31b-it:free": (0.0, 0.0),
        "nvidia/nemotron-3-ultra-550b-a55b:free": (0.0, 0.0),
    }
    llm_input_cost_per_mtok: float = 0.0
    llm_output_cost_per_mtok: float = 0.0
    # Eval LLM judge (reply quality only; evals/judge.py). Any OpenAI-compatible endpoint; the
    # key falls back to LLM_API_KEY. Use a different model from Genie's to avoid self-grading.
    eval_judge_base_url: str = "https://openrouter.ai/api/v1"
    eval_judge_api_key: str = ""
    eval_judge_model: str = ""
    # The MCP endpoint Genie calls as a client (this same server).
    genie_mcp_url: str = "http://127.0.0.1:8000/mcp"
    genie_max_tool_rounds: int = 8

    dataset_dir: Path = REPO_DIR / "data" / "twiggy_genie_v1"


def cost_usd(settings: "Settings", model: str, input_tokens: int, output_tokens: int) -> float:
    """Token counts x the price table (USD)."""
    price_in, price_out = settings.model_prices.get(
        model, (settings.llm_input_cost_per_mtok, settings.llm_output_cost_per_mtok)
    )
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


@lru_cache
def get_settings() -> Settings:
    return Settings()
