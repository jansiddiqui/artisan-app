"""Endpoint tests for users / catalog / products (fake LLM + fake DB)."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.llm import LLMError
from app.main import app
from tests.conftest import make_jpeg

client = TestClient(app)

FACTS = {
    "artisan_facts": {"material": "terracotta", "size": "20 cm tall"},
    "list_price": 500,
    "floor_price": 400,
    "max_discount_pct": 10,
    "bulk_tiers": [{"min_qty": 10, "discount_pct": 5}],
    "allow_customization": True,
    "delivery_days": "5-7 days",
}


def create_user(role: str = "seller") -> dict:
    resp = client.post("/users", json={"name": "Asha", "role": role, "preferred_lang": "hi"})
    assert resp.status_code == 201, resp.text
    return resp.json()


def analyze(seller_id: str, variant: str = "full", data: bytes | None = None,
            content_type: str = "image/jpeg"):
    return client.post(
        f"/catalog/analyze?variant={variant}",
        files={"image": ("pot.jpg", data if data is not None else make_jpeg(), content_type)},
        data={"seller_id": seller_id},
    )


@pytest.fixture(autouse=True)
def _fakes(fake_db, fake_llm):
    """Every test in this file runs against the fakes."""


# ------------------------------------------------------------- happy path


def test_full_happy_path(fake_db) -> None:
    seller = create_user()

    a = analyze(seller["id"])
    assert a.status_code == 201, a.text
    body = a.json()
    assert body["variant"] == "full" and body["attributes"] and body["questions_for_artisan"]
    pid = body["product_id"]

    g = client.post(f"/catalog/{pid}/generate", json=FACTS)
    assert g.status_code == 200, g.text
    gen = g.json()
    assert set(gen["listing"]) == {"en", "hi", "pa"}
    assert gen["verification"]["mode"] == "enforce"

    # Not published yet: hidden from buyers, visible to the seller.
    assert client.get("/products").json() == []
    assert len(client.get(f"/sellers/{seller['id']}/products").json()) == 1

    edited = client.put(f"/products/{pid}", json={
        "listing": {"en": {**gen["listing"]["en"], "title": "My own title"}},
        "list_price": 550,
    })
    assert edited.status_code == 200, edited.text
    p = edited.json()
    assert p["listing"]["en"]["title"] == "My own title"
    assert set(p["listing"]) == {"en", "hi", "pa"}  # other languages kept
    assert p["list_price"] == 550 and p["floor_price"] == 400

    pub = client.post(f"/products/{pid}/publish")
    assert pub.status_code == 200 and pub.json()["status"] == "published"
    assert [x["id"] for x in client.get("/products").json()] == [pid]
    assert client.get(f"/products/{pid}").json()["bulk_tiers"] == [{"min_qty": 10, "discount_pct": 5.0}]


def test_b0_analyze_then_generate() -> None:
    seller = create_user()
    a = analyze(seller["id"], "b0").json()
    assert a["attributes"] == [] and a["questions_for_artisan"] == []
    g = client.post(f"/catalog/{a['product_id']}/generate?variant=b0", json=FACTS)
    assert g.status_code == 200 and g.json()["verification"]["mode"] == "report_only"


# ------------------------------------------------------------------- 404s


@pytest.mark.parametrize("method,path", [
    ("get", "/products/{id}"),
    ("put", "/products/{id}"),
    ("post", "/products/{id}/publish"),
    ("post", "/catalog/{id}/generate"),
    ("get", "/sellers/{id}/products"),
])
def test_missing_ids_return_404(method: str, path: str) -> None:
    kwargs = {"json": FACTS} if "generate" in path else ({"json": {}} if method == "put" else {})
    resp = getattr(client, method)(path.format(id=uuid.uuid4()), **kwargs)
    assert resp.status_code == 404


def test_analyze_unknown_seller_is_404() -> None:
    assert analyze(str(uuid.uuid4())).status_code == 404


# ------------------------------------------------------------ validation


@pytest.mark.parametrize("change", [
    {"floor_price": 600},                                  # floor > list
    {"max_discount_pct": 120},                             # > 100
    {"bulk_tiers": [{"min_qty": 5, "discount_pct": -1}]},  # < 0
    {"list_price": 0},
])
def test_generate_rejects_bad_pricing(change: dict) -> None:
    seller = create_user()
    pid = analyze(seller["id"]).json()["product_id"]
    assert client.post(f"/catalog/{pid}/generate", json={**FACTS, **change}).status_code == 422


def test_put_rechecks_floor_against_existing_list_price() -> None:
    seller = create_user()
    pid = analyze(seller["id"]).json()["product_id"]
    client.post(f"/catalog/{pid}/generate", json=FACTS)
    assert client.put(f"/products/{pid}", json={"floor_price": 900}).status_code == 422


def test_bad_user_and_upload_inputs() -> None:
    assert client.post("/users", json={"name": "X", "role": "admin"}).status_code == 422
    buyer = create_user("buyer")
    assert analyze(buyer["id"]).status_code == 422                       # not a seller
    seller = create_user()
    assert analyze(seller["id"], content_type="text/plain").status_code == 422
    assert analyze(seller["id"], data=b"not really a jpeg").status_code == 422
    assert analyze(seller["id"], variant="b9").status_code == 422


def test_publish_requires_listing_and_generate_blocked_after_publish() -> None:
    seller = create_user()
    pid = analyze(seller["id"]).json()["product_id"]
    assert client.post(f"/products/{pid}/publish").status_code == 409
    client.post(f"/catalog/{pid}/generate", json=FACTS)
    assert client.post(f"/products/{pid}/publish").status_code == 200
    assert client.post(f"/catalog/{pid}/generate", json=FACTS).status_code == 409


def test_b0_product_cannot_generate_with_full() -> None:
    seller = create_user()
    pid = analyze(seller["id"], "b0").json()["product_id"]
    assert client.post(f"/catalog/{pid}/generate?variant=full", json=FACTS).status_code == 409


# ------------------------------------------------------------------- 502


def test_gemini_failure_returns_502(fake_llm) -> None:
    fake_llm.handlers["extract_attributes"] = lambda p, s, i: LLMError("503 after retries")
    seller = create_user()
    resp = analyze(seller["id"])
    assert resp.status_code == 502 and "AI service failed" in resp.json()["detail"]
