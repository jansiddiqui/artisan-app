"""CORS settings for the Vercel deployment."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.config import Settings


def test_origin_list_parsing() -> None:
    s = Settings(_env_file=None, CORS_ORIGINS=" https://kaarigar.vercel.app/ ,http://localhost:5173,, ")
    assert s.cors_origins_list == ["https://kaarigar.vercel.app", "http://localhost:5173"]


def make_app(settings: Settings) -> TestClient:
    """Same middleware setup as app/main.py."""
    app = FastAPI()
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins_list,
                       allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
                       allow_methods=["*"], allow_headers=["*"])
    app.get("/health")(lambda: {"status": "ok"})
    return TestClient(app)


def preflight(client: TestClient, origin: str) -> str | None:
    r = client.options("/health", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
    return r.headers.get("access-control-allow-origin")


def test_vercel_origin_allowed_and_others_refused() -> None:
    client = make_app(Settings(
        _env_file=None, CORS_ORIGINS="https://kaarigar-connect.vercel.app/",
        CORS_ORIGIN_REGEX=r"^https://kaarigar-connect-[a-z0-9-]+\.vercel\.app$"))
    assert preflight(client, "https://kaarigar-connect.vercel.app") == "https://kaarigar-connect.vercel.app"
    assert preflight(client, "https://kaarigar-connect-git-main-team.vercel.app") is not None  # preview URL
    assert preflight(client, "https://evil.example.com") is None
    assert preflight(client, "https://kaarigar-connect.vercel.app.evil.com") is None
