"""Application settings, loaded from environment variables / backend/.env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/.env, regardless of the directory uvicorn/pytest is started from.
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )

    # Empty defaults so the app (and tests) can start without real keys.
    # Code that actually needs a key checks for it at call time.
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3-flash-preview"
    # Tried once if GEMINI_MODEL fails all retries with 503/timeout ("" disables).
    GEMINI_FALLBACK_MODEL: str = "gemini-3.5-flash"
    # Eval scripts set ALLOW_FALLBACK=false so each experiment uses one single model.
    ALLOW_FALLBACK: bool = True
    # Per-attempt timeout for a Gemini request.
    GEMINI_TIMEOUT_S: float = 60.0
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_KEY: str = ""
    CORS_ORIGINS: str = "http://localhost:5173"

    @property
    def cors_origins_list(self) -> list[str]:
        """CORS_ORIGINS is a comma-separated string; split it into a list."""
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
