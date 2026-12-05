"""Every error reaches the browser as JSON with a code, and with the CORS header."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.genai import errors

from app import db, llm
from app.config import Settings, get_settings
from app.main import app
from tests.conftest import make_jpeg

client = TestClient(app)
ORIGIN = get_settings().cors_origins_list[0]  # an origin the app allows

CREDITS_402 = errors.ClientError(402, {"error": {
    "code": 402, "status": "RESOURCE_EXHAUSTED",
    "message": "Your prepayment credits are depleted. Please go to AI Studio to manage your billing."}})
QUOTA_429 = errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded"}})
OVERLOADED_503 = errors.ServerError(503, {"error": {"code": 503, "message": "The model is overloaded."}})


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch, fake_db):
    """Live-mode llm with a fake Gemini client that raises the queued errors."""
    settings = Settings(_env_file=None, GEMINI_API_KEY="test", GEMINI_MODEL="main",
                        GEMINI_FALLBACK_MODEL="fallback", ALLOW_FALLBACK=True)
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    monkeypatch.setattr(llm, "_sleep", lambda s: None)
    state = {"errors": [], "models": []}

    def generate_content(**kw):
        state["models"].append(kw["model"])
        raise state["errors"].pop(0) if len(state["errors"]) > 1 else state["errors"][0]

    monkeypatch.setattr(llm, "get_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    return state


def analyze(fake_db):
    seller = fake_db.insert_user({"name": "S", "role": "seller"})
    return client.post("/catalog/analyze", headers={"Origin": ORIGIN}, data={"seller_id": seller["id"]},
                       files={"image": ("p.jpg", make_jpeg((60, 60)), "image/jpeg")})


def test_402_credits_returns_503_with_code_and_cors(gemini, fake_db) -> None:
    gemini["errors"] = [CREDITS_402]
    r = analyze(fake_db)
    assert r.status_code == 503
    assert r.json()["code"] == "ai_credits_exhausted"
    assert r.json()["message"] == "AI credits are used up. Please contact the admin."
    assert r.headers.get("access-control-allow-origin") == ORIGIN
    assert gemini["models"] == ["main"]  # never retried, never sent to the fallback model


def test_429_quota_returns_503_ai_quota(gemini, fake_db) -> None:
    gemini["errors"] = [QUOTA_429]
    r = analyze(fake_db)
    assert r.status_code == 503 and r.json()["code"] == "ai_quota"
    assert r.headers.get("access-control-allow-origin") == ORIGIN


def test_overloaded_returns_502_ai_busy_after_fallback(gemini, fake_db) -> None:
    gemini["errors"] = [OVERLOADED_503]
    r = analyze(fake_db)
    assert r.status_code == 502 and r.json()["code"] == "ai_busy"
    assert r.headers.get("access-control-allow-origin") == ORIGIN
    assert gemini["models"] == ["main", "main", "main", "fallback"]  # retried, then fallback once


def test_classification_uses_status_first() -> None:
    # explicit credits wording on another status is credits; "billing" alone is not
    assert llm.error_kind(errors.ClientError(400, {"error": {"message": "Your prepayment credits are depleted"}})) == "credits"
    assert llm.error_kind(errors.ClientError(400, {"error": {"message": "Billing account disabled"}})) == "other"
    assert llm.error_kind(errors.ClientError(429, {"error": {"message": "Quota exceeded, see billing page"}})) == "quota"
    assert llm.error_kind(CREDITS_402) == "credits"
    assert llm.error_kind(QUOTA_429) == "quota"
    assert llm.error_kind(OVERLOADED_503) == "busy"


def test_unhandled_exception_is_json_500_with_cors(monkeypatch, fake_db) -> None:
    def boom(*a, **kw):
        raise RuntimeError("unexpected bug")

    monkeypatch.setattr(db, "list_products", boom)
    r = TestClient(app, raise_server_exceptions=False).get("/products", headers={"Origin": ORIGIN})
    assert r.status_code == 500
    assert r.json()["code"] == "internal_error"
    assert "unexpected bug" not in r.text  # internals are logged, not sent
    assert r.headers.get("access-control-allow-origin") == ORIGIN


def test_http_errors_keep_cors_header(fake_db) -> None:
    r = client.get("/products/00000000-0000-0000-0000-000000000000", headers={"Origin": ORIGIN})
    assert r.status_code == 404 and r.headers.get("access-control-allow-origin") == ORIGIN
