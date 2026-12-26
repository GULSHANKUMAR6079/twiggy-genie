"""Application settings loaded from environment variables (never hardcoded)."""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(str(_ROOT_ENV), ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy"

    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_thinking_budget: int | None = 128
    groq_api_key: str = ""
    groq_model: str = ""

    llm_fallback_enabled: bool = True
    llm_request_timeout_seconds: float = 25.0
    llm_turn_deadline_seconds: float = 75.0
    llm_max_retries: int = 2
    llm_retry_base_delay_seconds: float = 0.75
    llm_retry_max_delay_seconds: float = 4.0

    access_token_ttl_minutes: int = 1440
    eval_token_ttl_minutes: int = 1440

    confirmation_ttl_seconds: int = 300
    high_value_order_threshold: Decimal = Decimal("2000")
    delivery_fee_inr: Decimal = Decimal("0.00")

    sim_placed_seconds: int = 30
    sim_accepted_seconds: int = 60
    sim_preparing_seconds: int = 300
    sim_out_for_delivery_seconds: int = 600

    eta_avg_speed_kmph: float = 20.0
    eta_handoff_minutes: int = 5

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        origins: list[str] = []
        for raw in self.cors_origins.split(","):
            origin = raw.strip().rstrip("/")
            if origin and origin != "*" and origin not in origins:
                origins.append(origin)
        return origins


@lru_cache
def get_settings() -> Settings:
    return Settings()
