"""FastAPI entry point. Run with:  uvicorn app.main:app --reload  (from backend/).

Error responses always reach the browser:
  - known errors (Gemini, daily limit, HTTPException) are turned into JSON by exception
    handlers, which run inside the CORS middleware;
  - any other exception is caught by CatchAllErrors, which is also INSIDE the CORS
    middleware (Starlette's own 500 handler sits outside CORS, so its responses had no
    Access-Control-Allow-Origin header and the browser reported a "CORS/network" error).
Every error body is {"code": ..., "message": ..., "detail": ...}.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings
from app.limits import DAILY_LIMIT_MESSAGE, DailyLimitError
from app.llm import LLMError
from app.routers import ALL_ROUTERS
from app.schemas import HealthResponse

logger = logging.getLogger("app")

app = FastAPI(title="Artisan Market Linkage API", version="0.4.0")


def error_response(status: int, code: str, message: str) -> JSONResponse:
    # `detail` repeats the message for clients that read FastAPI's usual field.
    return JSONResponse(status_code=status, content={"code": code, "message": message, "detail": message})


# Gemini failures -> (HTTP status, code, user-facing message). Raw provider text is only logged.
LLM_ERRORS: dict[str, tuple[int, str, str]] = {
    "credits": (503, "ai_credits_exhausted", "AI credits are used up. Please contact the admin."),
    "quota": (503, "ai_quota", "The AI usage limit has been reached. Please try again later."),
    "busy": (502, "ai_busy", "AI is busy, please try again."),
    "other": (502, "ai_error", "The AI service failed. Please try again."),
}


@app.exception_handler(LLMError)
def llm_error_handler(request: Request, exc: LLMError) -> JSONResponse:
    """Gemini failed after all retries (and fallback, where allowed)."""
    status, code, message = LLM_ERRORS.get(exc.kind, LLM_ERRORS["other"])
    logger.warning("LLM error on %s %s -> %s: %s", request.method, request.url.path, code, exc)
    return error_response(status, code, message)


@app.exception_handler(DailyLimitError)
def daily_limit_handler(request: Request, exc: DailyLimitError) -> JSONResponse:
    """The day's live Gemini budget is used up; no Gemini call was made."""
    return error_response(503, "daily_limit", DAILY_LIMIT_MESSAGE)


class CatchAllErrors:
    """Turns any unhandled exception into a JSON 500 *inside* the CORS layer."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_tracking(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_tracking)
        except Exception:
            logger.exception("Unhandled error on %s %s", scope.get("method"), scope.get("path"))
            if started:  # headers already sent: nothing better we can do
                raise
            response = error_response(500, "internal_error", "Something went wrong on the server. Please try again.")
            await response(scope, receive, send)


# Order matters: the middleware added LAST is the OUTERMOST. CORS must wrap everything,
# including CatchAllErrors, so every response (2xx, 4xx, 5xx) gets the CORS headers.
app.add_middleware(CatchAllErrors)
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
