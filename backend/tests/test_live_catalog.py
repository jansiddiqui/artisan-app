"""Live end-to-end catalog test: real Gemini + Supabase. Skipped by default.

Run with:  pytest -m live
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

SAMPLE = Path(__file__).resolve().parent.parent / "scripts" / "sample.jpg"


@pytest.mark.live
def test_full_pipeline_on_sample_image() -> None:
    client = TestClient(app)
    seller = client.post("/users", json={"name": "Live Test", "role": "seller"}).json()

    a = client.post(
        "/catalog/analyze?variant=full",
        files={"image": ("sample.jpg", SAMPLE.read_bytes(), "image/jpeg")},
        data={"seller_id": seller["id"]},
    )
    assert a.status_code == 201, a.text
    body = a.json()
    assert body["attributes"] and body["questions_for_artisan"]

    g = client.post(f"/catalog/{body['product_id']}/generate?variant=full", json={
        "artisan_facts": {"material": "terracotta clay", "size": "22 cm tall"},
        "list_price": 650, "floor_price": 500,
    })
    assert g.status_code == 200, g.text
    gen = g.json()
    assert set(gen["listing"]) == {"en", "hi", "pa"}
    assert gen["listing"]["en"]["title"]
    assert gen["verification"]["mode"] == "enforce"
