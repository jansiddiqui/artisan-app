"""Application settings, loaded from environment variables / backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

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
    # Per-attempt timeout for an LLM request (used for Gemini AND Groq).
    GEMINI_TIMEOUT_S: float = 60.0

    # ---- provider switch: "gemini" (default) or "groq" (OpenAI-compatible API)
    LLM_PROVIDER: Literal["gemini", "groq"] = "gemini"
    GROQ_API_KEY: str = ""
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    # Default: the generally available Groq model that reads images and supports
    # json_schema output and tool calls (Groq docs, Dec 2026: Preview tier).
    GROQ_MODEL: str = "qwen/qwen3.8-27b"
    # Production text model; used for text/JSON/tool calls only (it cannot read images).
    GROQ_FALLBACK_MODEL: str = "openai/gpt-oss-120b"
    # Capabilities per Groq's docs; extend if Groq adds models.
    GROQ_VISION_MODELS: str = "qwen/qwen3.8-27b,meta-models/muse-spark-open"
    GROQ_JSON_SCHEMA_MODELS: str = (
        "openai/gpt-oss-20b,openai/gpt-oss-120b,openai/gpt-oss-safeguard-20b,"
        "qwen/qwen3.8-27b,meta-models/muse-spark-open"
    )
    # "fake" = deterministic fake LLM for UI work/demos/e2e (no Gemini calls, model='fake'
    # in llm_calls). Never use fake for experiments.
    LLM_MODE: Literal["live", "fake"] = "live"
    FAKE_DELAY_S: float = 1.5  # simulated latency per fake call

    # ---- protection for the public deployment (0 disables a limit)
    DAILY_LLM_CALL_LIMIT: int = 300      # live Gemini calls per day (India time), across all users
    AI_RATE_LIMIT_PER_MIN: int = 10      # AI requests per minute per IP
    MAX_UPLOAD_MB: float = 8.0
    # Render/Vercel sit behind proxies: read the client IP from X-Forwarded-For.
    TRUST_PROXY_HEADERS: bool = False
    # Optional regex for extra allowed origins, e.g. Vercel preview URLs:
    # ^https://kaarigar-[a-z0-9-]+\.vercel\.app$
    CORS_ORIGIN_REGEX: str = ""
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_KEY: str = ""
    CORS_ORIGINS: str = "http://localhost:5173"

    @property
    def cors_origins_list(self) -> list[str]:
        """CORS_ORIGINS is a comma-separated string; split it into a list."""
        # Browsers send origins without a trailing slash; tolerate one pasted from the address bar.
        return [o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
