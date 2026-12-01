"""FastAPI entry point. Run with:  uvicorn app.main:app --reload  (from backend/)."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.llm import LLMError
from app.routers import ALL_ROUTERS
from app.schemas import HealthResponse

app = FastAPI(title="Artisan Market Linkage API", version="0.2.0")


@app.exception_handler(LLMError)
def llm_error_handler(request: Request, exc: LLMError) -> JSONResponse:
    """Gemini failed after all retries (and fallback): upstream error, not our bug."""
    return JSONResponse(status_code=502, content={"detail": f"AI service failed: {exc}"})

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in ALL_ROUTERS:
    app.include_router(router)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")
