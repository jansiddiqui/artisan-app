"""Shared fakes: an in-memory DB and a scripted LLM. Unit tests never touch real APIs."""

import io
from typing import Any, Callable

import pytest
from PIL import Image

from app import llm
from app.schemas import Attribute, AttributeExtraction, ClaimCheck, Listing, VerifyOutput
from tests.fakes import FakeDB

# ------------------------------------------------------------------ fake DB


@pytest.fixture(autouse=True)
def _fresh_limits(monkeypatch: pytest.MonkeyPatch):
    """Every test starts with an empty rate limiter and daily budget, and the budget never
    counts rows in the real database."""
    from app import db, limits, llm

    limits.limiter.reset()
    limits.daily_budget.reset()
    llm._pacer.reset()
    monkeypatch.setattr(db, "count_live_llm_calls_since", lambda iso: 0)
    yield
    limits.limiter.reset()
    limits.daily_budget.reset()


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> FakeDB:
    return FakeDB().install(monkeypatch)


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
            # negotiation (tests usually override analyze_message / draft_reply)
            "analyze_message": lambda p, s, i: buyer_analysis("general"),
            "draft_reply": lambda p, s, i: drafts("Thank you for your message!"),
            "n0_respond": lambda p, s, i: n0_output("general", "Thank you!"),
            "translate_reply": lambda p, s, i: "[translated] " + p.strip().splitlines()[-1],
        }
        # Tool rounds the fake agent requests, in order; the loop stops early like the
        # real one (stop_when / no calls).
        self.tool_script: list[list[tuple[str, dict]]] = [
            [("get_conversation_state", {}), ("pricing_policy", {})],
        ]

    def run_tool_agent(self, prompt, tools, *, node, variant=None, max_steps=3, stop_when=None):
        by_name = {t.name: t for t in tools}
        executed: list[llm.ToolCall] = []
        for step, requested in enumerate(self.tool_script[:max_steps]):
            self.calls.append({"node": node, "variant": variant, "prompt": prompt, "images": None})
            if not requested:
                break
            for name, args in requested:
                executed.append(llm.ToolCall(name, args, llm._run_tool(by_name.get(name), name, args)))
            if stop_when is not None and stop_when(executed):
                break
        return executed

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
    monkeypatch.setattr(llm, "run_tool_agent", fake.run_tool_agent)
    return fake


# ------------------------------------------------------------ negotiation fakes


def buyer_analysis(intent: str, offered: float | None = None, qty: int | None = None,
                   lang: str = "en", translated: str = "(translated)", color: str | None = None):
    from app.schemas import BuyerAnalysis, Slots

    return BuyerAnalysis(detected_lang=lang, translated_for_seller=translated, intent=intent,
                         slots=Slots(offered_price=offered, qty=qty, color=color))


def drafts(buyer: str, seller: str | None = None, second: str | None = None):
    from app.schemas import DraftOption, DraftOutput

    return DraftOutput(options=[
        DraftOption(buyer_lang_text=buyer, seller_lang_text=seller or buyer),
        DraftOption(buyer_lang_text=second or buyer, seller_lang_text=second or seller or buyer),
    ])


def n0_output(intent: str, reply: str, offered: float | None = None, lang: str = "en"):
    from app.schemas import N0Output

    a = buyer_analysis(intent, offered, lang=lang)
    return N0Output(**a.model_dump(), options=drafts(reply).options)


# ------------------------------------------------------------------ helpers


def make_jpeg(size: tuple[int, int] = (1600, 1200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (190, 110, 60)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def jpeg_bytes() -> bytes:
    return make_jpeg()
