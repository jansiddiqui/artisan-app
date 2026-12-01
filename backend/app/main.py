"""FastAPI entry point. Run with:  uvicorn app.main:app --reload  (from backend/)."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.limits import DAILY_LIMIT_MESSAGE, DailyLimitError
from app.llm import LLMError
from app.routers import ALL_ROUTERS
from app.schemas import HealthResponse

app = FastAPI(title="Artisan Market Linkage API", version="0.3.0")


@app.exception_handler(LLMError)
def llm_error_handler(request: Request, exc: LLMError) -> JSONResponse:
    """Gemini failed after all retries (and fallback): upstream error, not our bug."""
    return JSONResponse(status_code=502, content={"detail": f"AI service failed: {exc}"})


@app.exception_handler(DailyLimitError)
def daily_limit_handler(request: Request, exc: DailyLimitError) -> JSONResponse:
    """The day's live Gemini budget is used up; no Gemini call was made."""
    return JSONResponse(status_code=503, content={"detail": DAILY_LIMIT_MESSAGE})


_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origins_list,              # e.g. https://kaarigar.vercel.app
    allow_origin_regex=_settings.CORS_ORIGIN_REGEX or None,  # e.g. Vercel preview URLs
    allow_credentials=False,  # no cookies: the app sends ids, not sessions
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in ALL_ROUTERS:
    app.include_router(router)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")
