"""Shared fakes: an in-memory DB and a scripted LLM. Unit tests never touch real APIs."""

import io
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

import pytest
from PIL import Image

from app import db, llm
from app.schemas import Attribute, AttributeExtraction, ClaimCheck, Listing, VerifyOutput

# ------------------------------------------------------------------ fake DB


class FakeDB:
    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.products: dict[str, dict] = {}
        self.images: dict[str, bytes] = {}

    @staticmethod
    def _new(row: dict) -> dict:
        return {"id": str(uuid.uuid4()), "created_at": datetime.now(timezone.utc).isoformat(), **row}

    def insert_user(self, row: dict) -> dict:
        user = self._new(row)
        self.users[user["id"]] = user
        return user

    def get_user(self, user_id: str) -> dict | None:
        return self.users.get(user_id)

    def insert_product(self, row: dict) -> dict:
        product = self._new(
            {"max_discount_pct": 0, "bulk_tiers": [], "allow_customization": False, **row}
        )
        self.products[product["id"]] = product
        return product

    def get_product(self, product_id: str) -> dict | None:
        return self.products.get(product_id)

    def update_product(self, product_id: str, fields: dict) -> dict:
        self.products[product_id].update(fields)
        return self.products[product_id]

    def list_products(self, *, status: str | None = None, seller_id: str | None = None) -> list[dict]:
        return [
            p for p in self.products.values()
            if (status is None or p["status"] == status)
            and (seller_id is None or p["seller_id"] == seller_id)
        ]

    def upload_image(self, data: bytes, filename: str, content_type: str) -> str:
        url = f"https://fake.storage/{uuid.uuid4().hex}.jpg"
        self.images[url] = data
        return url

    def download_image(self, url: str) -> bytes:
        return self.images[url]


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> FakeDB:
    fake = FakeDB()
    for name in ("insert_user", "get_user", "insert_product", "get_product", "update_product",
                 "list_products", "upload_image", "download_image"):
        monkeypatch.setattr(db, name, getattr(fake, name))
    monkeypatch.setattr(db, "log_llm_call", lambda row: None)
    return fake


# ------------------------------------------------------------------ fake LLM

Handler = Callable[[str, Any, Any], Any]

# Distinctive values so tests can check what reaches each prompt.
VISIBLE_COLOR = "orange-brown with white dots"
INFERRED_MATERIAL = "INFERRED_CLAY_GUESS"
UNKNOWN_VALUE = "UNKNOWN_SIZE_GUESS"


def default_extraction() -> AttributeExtraction:
    return AttributeExtraction(
        attributes=[
            Attribute(name="category", value="home decor", provenance="visible", confidence=0.9),
            Attribute(name="product_type", value="vase", provenance="visible", confidence=0.95),
            Attribute(name="colors", value=VISIBLE_COLOR, provenance="visible", confidence=0.9),
            Attribute(name="visible_materials", value=INFERRED_MATERIAL, provenance="inferred",
                      confidence=0.5),
            Attribute(name="design_features", value=UNKNOWN_VALUE, provenance="unknown",
                      confidence=0.1),
        ],
        questions_for_artisan=["What material is it made of?", "How tall is it?"],
    )


def default_listing() -> Listing:
    return Listing(
        title="Hand-painted vase",
        description="A round vase in orange-brown. It has white dots. "
                    "It was made in Khurja by a fifth-generation potter.",
        specifications=["Material: terracotta"],
        features=["Hand-painted white dots"],
        tags=["vase"],
        category="home decor",
        claims=["The vase is orange-brown", "The vase has white dots",
                "Made in Khurja by a fifth-generation potter"],
    )


def claims_in_verify_prompt(prompt: str) -> list[str]:
    section = prompt.split("CLAIMS TO CHECK")[1].split("For each claim")[0]
    return [line[2:] for line in section.splitlines() if line.startswith("- ")]


def verify_with(unsupported: set[str]) -> Handler:
    """Verifier that marks the given claims unsupported and everything else supported."""

    def handler(prompt: str, schema: Any, images: Any) -> VerifyOutput:
        return VerifyOutput(checks=[
            ClaimCheck(claim=c, supported=c not in unsupported,
                       source="none" if c in unsupported else "artisan_fact", reason="test")
            for c in claims_in_verify_prompt(prompt)
        ])

    return handler


all_supported = verify_with(set())


def translated(prompt: str, schema: Any, images: Any) -> Listing:
    lang = "hi" if "Hindi" in prompt else "pa"
    return default_listing().model_copy(update={"title": f"[{lang}] Hand-painted vase"})




class FakeLLM:
    """Dispatches by node name. A handler may be a function, a fixed value, or a list
    (one item per call). Records every call for assertions."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.handlers: dict[str, Any] = {
            "extract_attributes": lambda p, s, i: default_extraction(),
            "generate_listing": lambda p, s, i: default_listing(),
            "verify_grounding": all_supported,
            "translate": translated,
            "b0_generate": "TITLE: Pretty pot\nDESCRIPTION: A lovely clay pot from Jaipur.\nTAGS: pot, decor",
        }

    def _run(self, node: str, prompt: str, schema: Any, images: Any, variant: str | None) -> Any:
        self.calls.append({"node": node, "variant": variant, "prompt": prompt, "images": images})
        h = self.handlers[node]
        if isinstance(h, list):
            h = h.pop(0)
        out = h(prompt, schema, images) if callable(h) else h
        if isinstance(out, Exception):
            raise out
        return out

    def generate_json(self, prompt, schema, images=None, *, node, variant=None):
        return self._run(node, prompt, schema, images, variant)

    def generate_text(self, prompt, images=None, *, node, variant=None):
        return self._run(node, prompt, None, images, variant)

    def nodes(self) -> list[str]:
        return [c["node"] for c in self.calls]

    def prompts(self, node: str) -> list[str]:
        return [c["prompt"] for c in self.calls if c["node"] == node]


@pytest.fixture
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    fake = FakeLLM()
    monkeypatch.setattr(llm, "generate_json", fake.generate_json)
    monkeypatch.setattr(llm, "generate_text", fake.generate_text)
    return fake


# ------------------------------------------------------------------ helpers


def make_jpeg(size: tuple[int, int] = (1600, 1200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (190, 110, 60)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def jpeg_bytes() -> bytes:
    return make_jpeg()
