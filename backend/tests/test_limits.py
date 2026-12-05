"""Deployment protection: daily Gemini cap, per-IP rate limit, upload limits."""

import io
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import db, limits, llm
from app.config import Settings
from app.main import app
from tests.conftest import make_jpeg

client = TestClient(app)


def use_settings(monkeypatch: pytest.MonkeyPatch, **kw) -> Settings:
    s = Settings(_env_file=None, GEMINI_API_KEY="test", **kw)
    for module in (llm, limits):
        monkeypatch.setattr(module, "get_settings", lambda: s)
    return s


# ================================================================ daily cap


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch):
    """Fake Gemini client that always answers 'ok' and counts calls."""
    calls: list = []

    def generate_content(**kw):
        calls.append(kw)
        return SimpleNamespace(text="ok", usage_metadata=None)

    monkeypatch.setattr(llm, "get_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    monkeypatch.setattr(db, "log_llm_call", lambda row: None)
    return calls


def test_cap_blocks_before_calling_gemini(monkeypatch, gemini) -> None:
    use_settings(monkeypatch, DAILY_LLM_CALL_LIMIT=300)
    monkeypatch.setattr(db, "count_live_llm_calls_since", lambda iso: 300)
    with pytest.raises(limits.DailyLimitError, match="Daily AI limit reached"):
        llm.generate_text("hi", node="test")
    assert gemini == []  # Gemini never called


def test_cap_counts_local_calls_between_syncs(monkeypatch, gemini) -> None:
    use_settings(monkeypatch, DAILY_LLM_CALL_LIMIT=3)
    queries: list[str] = []
    monkeypatch.setattr(db, "count_live_llm_calls_since", lambda iso: queries.append(iso) or 1)
    assert llm.generate_text("a", node="t") == "ok"
    assert llm.generate_text("b", node="t") == "ok"
    with pytest.raises(limits.DailyLimitError):
        llm.generate_text("c", node="t")  # 1 in the DB + 2 made here = 3
    assert len(queries) == 1 and len(gemini) == 2  # the DB was asked once, not per call


def test_cap_counts_from_midnight_india_time(monkeypatch) -> None:
    start = limits.start_of_today(datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc))  # 01:30 IST next day
    assert start.isoformat() == "2026-12-02T00:00:00+05:30"


def test_cap_resyncs_after_a_minute(monkeypatch) -> None:
    use_settings(monkeypatch, DAILY_LLM_CALL_LIMIT=10)
    now = [0.0]
    budget = limits.DailyBudget(clock=lambda: now[0])
    counts = iter([2, 7])
    monkeypatch.setattr(db, "count_live_llm_calls_since", lambda iso: next(counts))
    assert budget.used() == 2
    budget.record()
    assert budget.used() == 3
    now[0] = 61
    assert budget.used() == 7  # fresh DB count replaces the local estimate


def test_cap_fails_open_if_counting_fails(monkeypatch, gemini) -> None:
    use_settings(monkeypatch, DAILY_LLM_CALL_LIMIT=1)

    def broken(iso):
        raise RuntimeError("supabase down")

    monkeypatch.setattr(db, "count_live_llm_calls_since", broken)
    assert llm.generate_text("hi", node="t") == "ok"


def test_cap_zero_means_unlimited(monkeypatch, gemini) -> None:
    use_settings(monkeypatch, DAILY_LLM_CALL_LIMIT=0)
    monkeypatch.setattr(db, "count_live_llm_calls_since", lambda iso: 10**6)
    assert llm.generate_text("hi", node="t") == "ok"


def test_fake_mode_is_never_capped(monkeypatch) -> None:
    use_settings(monkeypatch, LLM_MODE="fake", FAKE_DELAY_S=0, DAILY_LLM_CALL_LIMIT=1)
    monkeypatch.setattr(db, "count_live_llm_calls_since", lambda iso: 999)
    monkeypatch.setattr(db, "log_llm_call", lambda row: None)
    assert llm.generate_text("x", node="b0_generate").startswith("TITLE:")


def test_cap_returns_503_from_the_api(monkeypatch, fake_db) -> None:
    from app.catalog import graph

    def capped(*a, **kw):
        raise limits.DailyLimitError(limits.DAILY_LIMIT_MESSAGE)

    monkeypatch.setattr(graph, "run_analyze", capped)
    seller = fake_db.insert_user({"name": "S", "role": "seller"})
    r = client.post("/catalog/analyze", data={"seller_id": seller["id"]},
                    files={"image": ("p.jpg", make_jpeg((50, 50)), "image/jpeg")})
    assert r.status_code == 503
    assert r.json()["code"] == "daily_limit"
    assert r.json()["detail"] == "Daily AI limit reached, try tomorrow"


# ================================================================ rate limiter


def test_limiter_sliding_window() -> None:
    now = [0.0]
    rl = limits.RateLimiter(clock=lambda: now[0])
    assert all(rl.hit("ip1", 10) is None for _ in range(10))
    assert rl.hit("ip1", 10) == pytest.approx(60)
    assert rl.hit("ip2", 10) is None  # other IPs unaffected
    now[0] = 30
    assert rl.hit("ip1", 10) == pytest.approx(30)
    now[0] = 60.1
    assert rl.hit("ip1", 10) is None  # the oldest hits expired


def test_ai_endpoints_return_429_after_limit(monkeypatch, fake_db) -> None:
    use_settings(monkeypatch, AI_RATE_LIMIT_PER_MIN=3)
    missing = "00000000-0000-0000-0000-000000000000"
    codes = [client.post(f"/conversations/{missing}/messages", json={"text": "hi"}).status_code
             for _ in range(4)]
    assert codes == [404, 404, 404, 429]  # counted even when the request then fails
    r = client.post(f"/catalog/{missing}/generate", json={"list_price": 1, "floor_price": 1})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    assert "wait a minute" in r.json()["detail"]
    assert client.get("/products").status_code == 200  # non-AI endpoints are not limited


def test_approve_is_limited_only_with_an_edit(monkeypatch, fake_db) -> None:
    use_settings(monkeypatch, AI_RATE_LIMIT_PER_MIN=1)
    missing = "00000000-0000-0000-0000-000000000000"
    for _ in range(3):  # plain approvals never count
        assert client.post(f"/messages/{missing}/approve", json={"chosen_option": 0}).status_code == 404
    edit = {"chosen_option": 0, "edited_text": "Rs 700"}
    assert client.post(f"/messages/{missing}/approve", json=edit).status_code == 404
    assert client.post(f"/messages/{missing}/approve", json=edit).status_code == 429


def test_client_ip_uses_forwarded_header_only_when_trusted(monkeypatch) -> None:
    request = SimpleNamespace(headers={"x-forwarded-for": "203.0.113.7, 10.0.0.1"},
                              client=SimpleNamespace(host="10.0.0.1"))
    use_settings(monkeypatch, TRUST_PROXY_HEADERS=False)
    assert limits.client_ip(request) == "10.0.0.1"
    use_settings(monkeypatch, TRUST_PROXY_HEADERS=True)
    assert limits.client_ip(request) == "203.0.113.7"


# ================================================================ uploads


def image_bytes(fmt: str, size=(40, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 100, 50)).save(buf, format=fmt)
    return buf.getvalue()


@pytest.mark.parametrize("name,ctype,data,code", [
    ("p.gif", "image/gif", image_bytes("GIF"), 422),
    ("p.svg", "image/svg+xml", b"<svg/>", 422),
    ("p.pdf", "application/pdf", b"%PDF-1.4", 422),
    ("p.png", "image/png", image_bytes("PNG"), 201),
    ("p.webp", "image/webp", image_bytes("WEBP"), 201),
])
def test_upload_types(fake_db, fake_llm, name, ctype, data, code) -> None:
    seller = fake_db.insert_user({"name": "S", "role": "seller"})
    r = client.post("/catalog/analyze", data={"seller_id": seller["id"]}, files={"image": (name, data, ctype)})
    assert r.status_code == code, r.text


def test_upload_over_8_mb_is_rejected(fake_db, fake_llm) -> None:
    seller = fake_db.insert_user({"name": "S", "role": "seller"})
    big = make_jpeg((64, 64)) + b"\0" * (8 * 1024 * 1024)
    r = client.post("/catalog/analyze", data={"seller_id": seller["id"]},
                    files={"image": ("big.jpg", big, "image/jpeg")})
    assert r.status_code == 413 and "8 MB" in r.json()["detail"]
    assert fake_llm.calls == []  # nothing sent to the AI
