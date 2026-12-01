"""LLM_MODE=fake: the whole app runs without Gemini, every llm_calls row says model='fake'."""

import pytest
from fastapi.testclient import TestClient

from app import db, fake_llm, llm
from app.config import Settings
from app.main import app
from tests.conftest import make_jpeg

client = TestClient(app)
FACTS = {
    "artisan_facts": {"material": "terracotta clay", "size": "22 cm tall", "region": "Khurja"},
    "list_price": 800, "floor_price": 650, "max_discount_pct": 15,
    "bulk_tiers": [{"min_qty": 10, "discount_pct": 10}], "delivery_days": "5-7 days",
}


@pytest.fixture
def fake_mode(fake_db, monkeypatch: pytest.MonkeyPatch):
    settings = Settings(_env_file=None, LLM_MODE="fake", FAKE_DELAY_S=0)
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    rows: list[dict] = []
    monkeypatch.setattr(db, "log_llm_call", rows.append)
    return rows


def seller_product(variant: str = "full") -> tuple[dict, dict]:
    seller = client.post("/users", json={"name": "S", "role": "seller", "preferred_lang": "en"}).json()
    a = client.post(f"/catalog/analyze?variant={variant}", data={"seller_id": seller["id"]},
                    files={"image": ("p.jpg", make_jpeg(), "image/jpeg")})
    assert a.status_code == 201, a.text
    return seller, a.json()


def test_catalog_full_pipeline(fake_mode) -> None:
    _, analyzed = seller_product()
    attrs = {x["name"]: x for x in analyzed["attributes"]}
    assert attrs["colors"]["provenance"] == "visible"
    assert attrs["colors"]["value"] == "terracotta orange-brown"  # from the photo's pixels
    assert attrs["visible_materials"]["provenance"] == "unknown"
    assert len(analyzed["questions_for_artisan"]) == 5

    g = client.post(f"/catalog/{analyzed['product_id']}/generate", json=FACTS).json()
    en = g["listing"]["en"]
    assert "terracotta clay" in en["description"] and "Khurja" in en["description"]
    assert "Material: terracotta clay" in en["specifications"]
    assert g["listing"]["hi"]["title"].startswith("[हिन्दी]")
    assert g["listing"]["pa"]["title"].startswith("[ਪੰਜਾਬੀ]")
    v = g["verification"]
    assert v["unsupported_count"] == 0 and len(v["checks"]) >= 4
    # visible facts pass, the unknown material attribute never reached the listing
    assert "unknown" not in en["description"].lower()

    assert fake_mode and {r["model"] for r in fake_mode} == {"fake"}
    assert [r["node"] for r in fake_mode] == ["extract_attributes", "generate_listing",
                                              "verify_grounding", "translate", "translate"]


def test_b0_baseline_makes_unsupported_claims(fake_mode) -> None:
    _, analyzed = seller_product("b0")
    g = client.post(f"/catalog/{analyzed['product_id']}/generate?variant=b0", json=FACTS).json()
    assert g["verification"]["mode"] == "report_only"
    assert g["verification"]["unsupported_count"] >= 2  # "Rajasthani artisans", "centuries-old"


@pytest.mark.parametrize("text,intent,lang,slots", [
    ("Bhaiya 500 mein de do na", "price_reduction", "hi-Latn", {"offered_price": 500}),
    ("Price for 10 pieces?", "bulk_quote", "en", {"qty": 10}),
    ("Can you reduce the price?", "price_reduction", "en", {}),
    ("Delivery time?", "delivery_query", "en", {}),
    ("अगर मैं 12 पीस लूँ तो क्या रेट लगेगा?", "bulk_quote", "hi", {"qty": 12}),
    ("ਕੀ ਤੁਸੀਂ ਇਹ ਨੀਲੇ ਰੰਗ ਵਿੱਚ ਬਣਾ ਸਕਦੇ ਹੋ?", "customization", "pa", {"color": "blue"}),
    ("Is it available?", "availability", "en", {}),
    ("मैं ७०० रुपये दूँगा", "price_reduction", "hi", {"offered_price": 700}),
])
def test_fake_analysis_rules(text: str, intent: str, lang: str, slots: dict) -> None:
    a = fake_llm._analyse(text, "en")
    assert (a.intent, a.detected_lang) == (intent, lang)
    for k, v in slots.items():
        assert getattr(a.slots, k) == v


def test_negotiation_all_variants(fake_mode, fake_db) -> None:
    seller, analyzed = seller_product()
    pid = analyzed["product_id"]
    client.post(f"/catalog/{pid}/generate", json=FACTS)
    client.post(f"/products/{pid}/publish")

    for variant in ("n0", "n1", "n2"):
        buyer = client.post("/users", json={"name": variant, "role": "buyer"}).json()
        conv = client.post("/conversations", json={"product_id": pid, "buyer_id": buyer["id"]}).json()
        r = client.post(f"/conversations/{conv['id']}/messages?variant={variant}",
                        json={"text": "Bhaiya 500 mein de do na"})
        assert r.status_code == 201, r.text
        draft = fake_db.messages[r.json()["draft_id"]]
        meta = draft["policy_decision"]
        assert meta["policy"]["decision"] == "counter" and meta["policy"]["counter_price"] == 680
        if variant == "n0":
            assert "650" in draft["draft_options"][0]["buyer_lang_text"]
        else:
            assert "680" in draft["draft_options"][0]["buyer_lang_text"]
            assert meta["guard"]["ok"] and meta["tool_calls"] == ["get_conversation_state", "pricing_policy"]

    # approve with an edit -> one fake translation call
    before = len(fake_mode)
    ok = client.post(f"/messages/{draft['id']}/approve",
                     json={"chosen_option": 0, "edited_text": "Rs 700 is fine."})
    assert ok.status_code == 200
    assert fake_db.messages[draft["id"]]["translated_text"].startswith("[fake translation")
    assert [r["node"] for r in fake_mode[before:]] == ["translate_reply"]
    assert {r["model"] for r in fake_mode} == {"fake"}


def test_fake_mode_uses_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []
    settings = Settings(_env_file=None, LLM_MODE="fake", FAKE_DELAY_S=1.5)
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    monkeypatch.setattr(llm, "_sleep", slept.append)
    monkeypatch.setattr(db, "log_llm_call", lambda row: None)
    llm.generate_text("x", node="b0_generate")
    assert slept == [1.5]


def test_fake_errors_become_llm_errors(fake_mode) -> None:
    with pytest.raises(llm.LLMError):
        llm.generate_text("x", node="no_such_node")
    assert fake_mode[-1]["ok"] is False and fake_mode[-1]["model"] == "fake"
