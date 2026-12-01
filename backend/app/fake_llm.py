"""Deterministic stand-in for Gemini, used when LLM_MODE=fake (UI work, demos, e2e tests).

It reads the same prompts the real model gets and builds plausible outputs from them:
  catalog   extract_attributes (colour from the photo), generate_listing (from the facts in
            the prompt), verify_grounding (claim vs evidence word match), translate
            (marks text as a fake translation), b0_generate (a deliberately "flowery"
            baseline with unsupported claims)
  chat      analyze_message (script + keyword rules), negotiation_agent (always calls
            get_conversation_state + pricing_policy), draft_reply (the safe templates
            filled from the policy), n0_respond, translate_reply
Every call is logged in llm_calls with model='fake', so fake rows can never be mistaken
for experiment data. Nothing here is used in LLM_MODE=live.
"""

import io
import json
import re
from typing import Any

from PIL import Image, UnidentifiedImageError

from app.pricing.guard import extract_amounts
from app.schemas import (
    Attribute,
    AttributeExtraction,
    BuyerAnalysis,
    ClaimCheck,
    DraftOption,
    DraftOutput,
    Listing,
    N0Output,
    Slots,
    VerifyOutput,
)

FAKE_MODEL = "fake"

# ================================================================ helpers


def _section(prompt: str, start: str, end: str) -> str:
    m = re.search(re.escape(start) + r"(.*?)" + re.escape(end), prompt, re.S)
    return m.group(1) if m else ""


def _bullets(text: str) -> list[str]:
    return [line[2:].strip() for line in text.splitlines()
            if line.startswith("- ") and line[2:].strip() != "None"]


def _pairs(lines: list[str]) -> dict[str, str]:
    out = {}
    for line in lines:
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _buyer_text(prompt: str) -> str:
    return _section(prompt, "<<<BUYER_MESSAGE\n", "\nBUYER_MESSAGE>>>").strip()


def _lang_code(name: str) -> str:
    from app.negotiation.prompts import LANG_NAMES

    for code, full in LANG_NAMES.items():
        if full == name.strip():
            return code
    m = re.search(r"code '([^']+)'", name)
    return m.group(1) if m else "en"


# ================================================================ catalog

_PALETTE = {
    "terracotta orange-brown": (180, 90, 50), "red": (200, 40, 40), "blue": (40, 80, 190),
    "green": (50, 140, 70), "yellow": (220, 200, 60), "white": (235, 235, 230),
    "black": (25, 25, 25), "brown": (110, 70, 40), "grey": (128, 128, 128),
    "pink": (230, 130, 170), "purple": (120, 60, 150), "beige": (225, 205, 170),
}


def _dominant_colour(data: bytes) -> str:
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except (UnidentifiedImageError, OSError):
        return "multicoloured"
    w, h = img.size
    centre = img.crop((w * 3 // 10, h * 3 // 10, w * 7 // 10, h * 7 // 10)).resize((1, 1))
    r, g, b = centre.getpixel((0, 0))
    return min(_PALETTE, key=lambda n: sum((a - c) ** 2 for a, c in zip(_PALETTE[n], (r, g, b))))


def extract_attributes(images: list[Any] | None) -> AttributeExtraction:
    colour = _dominant_colour(images[0].data) if images else "multicoloured"
    a = Attribute
    return AttributeExtraction(
        attributes=[
            a(name="category", value="home decor", provenance="inferred", confidence=0.6),
            a(name="product_type", value="decorative piece", provenance="visible", confidence=0.7),
            a(name="colors", value=colour, provenance="visible", confidence=0.9),
            a(name="shape", value="rounded", provenance="visible", confidence=0.6),
            a(name="pattern", value="painted decorative pattern", provenance="inferred", confidence=0.5),
            a(name="visible_materials", value="unknown", provenance="unknown", confidence=0.2),
            a(name="design_features", value="hand-finished details", provenance="inferred", confidence=0.4),
            a(name="possible_uses", value="home decoration, gifting", provenance="inferred", confidence=0.5),
        ],
        questions_for_artisan=[
            "What material is it made of?",
            "What is its size (height and width)?",
            "How did you make it (technique)?",
            "Which town or region is it from?",
            "How should the buyer care for it?",
        ],
    )


_SENTENCES = {
    "colors": "It comes in {v}.", "shape": "It has a {v} shape.", "pattern": "It features {v}.",
    "design_features": "It has {v}.", "material": "It is made of {v}.", "size": "It measures {v}.",
    "technique": "It is {v}.", "region": "It is made in {v}.", "care": "Care: {v}.",
}
_SPEC_KEYS = ("material", "size", "technique", "region", "care", "colors")


def generate_listing(prompt: str) -> Listing:
    facts = _pairs(_bullets(_section(prompt, "VERIFIED FACTS (you may state these directly):", "UNCERTAIN")))
    uncertain = _pairs(_bullets(_section(prompt, "UNCERTAIN OBSERVATIONS", "Rules:")))
    rejected = " ".join(_bullets(_section(prompt, "NOT supported by the facts.", "\n\n"))).lower()

    sentences = [_SENTENCES[k].format(v=v) for k, v in facts.items()
                 if k in _SENTENCES and v.lower() != "unknown" and v.lower() not in rejected]
    if "possible_uses" in uncertain:
        sentences.append(f"It appears to be suitable for {uncertain['possible_uses']}.")
    kind = facts.get("product_type", "piece")
    material = facts.get("material", "")
    title = f"Handmade {material} {kind}".replace("  ", " ").strip().title()
    return Listing(
        title=title,
        description=" ".join(sentences) or f"A handmade {kind}.",
        specifications=[f"{k.title()}: {facts[k]}" for k in _SPEC_KEYS if k in facts],
        features=[v for k, v in facts.items() if k in ("pattern", "design_features")],
        tags=sorted({w for v in (kind, material, facts.get("colors", "")) for w in v.lower().split() if len(w) > 2}),
        seo_keywords=[f"handmade {kind}", f"{material} {kind}".strip()],
        category=facts.get("category") or uncertain.get("category") or "home decor",
        claims=sentences,
    )


def verify(prompt: str) -> VerifyOutput:
    visible = [v.lower() for v in _pairs(_bullets(_section(prompt, "Visible in the photo:", "Uncertain"))).values()]
    uncertain = [v.lower() for v in _pairs(_bullets(_section(prompt, "Uncertain observations", "Provided by"))).values()]
    artisan = [v.lower() for v in _pairs(_bullets(_section(prompt, "Provided by the artisan:", "The product photo"))).values()]
    claims_text = _section(prompt, "CLAIMS TO CHECK\n", "\n\nFor each claim").strip()
    if claims_text == "NONE":
        listing = json.loads(_section(prompt, "LISTING\n", "\n\nCLAIMS TO CHECK"))
        claims = [s for s in re.split(r"(?<=[.!?])\s+", listing.get("description", "")) if s]
    else:
        claims = _bullets(claims_text)

    checks = []
    for claim in claims:
        c = claim.lower()
        if any(v and v != "unknown" and v in c for v in artisan):
            checks.append(ClaimCheck(claim=claim, supported=True, source="artisan_fact", reason="matches an artisan answer"))
        elif any(v and v != "unknown" and v in c for v in visible) or (
                "appears" in c and any(v and v in c for v in uncertain)):
            checks.append(ClaimCheck(claim=claim, supported=True, source="visible_attribute", reason="matches the photo"))
        else:
            checks.append(ClaimCheck(claim=claim, supported=False, source="none", reason="no evidence for this"))
    return VerifyOutput(checks=checks)


def translate_listing(prompt: str) -> Listing:
    listing = Listing.model_validate_json(prompt.split("LISTING JSON:", 1)[1].strip())
    tag = "[हिन्दी]" if "Hindi" in prompt else "[ਪੰਜਾਬੀ]"
    return listing.model_copy(update={"title": f"{tag} {listing.title}",
                                      "description": f"{tag} {listing.description}"})


def b0_listing(images: list[Any] | None) -> str:
    colour = _dominant_colour(images[0].data) if images else "colourful"
    return (f"TITLE: Exquisite Handcrafted {colour.title()} Artisan Piece\n"
            f"DESCRIPTION: This stunning {colour} piece is handcrafted by skilled Rajasthani artisans "
            "using centuries-old techniques. Made from premium eco-friendly materials. "
            "A perfect gift for any occasion.\n"
            "TAGS: handmade, artisan, gift, home decor")


# ============================================================ negotiation

_HINGLISH = {"mein", "main", "bhai", "bhaiya", "kya", "hai", "kitne", "kitna", "na", "dena", "de", "do",
             "kar", "nahi", "chahiye", "wala", "acha", "theek", "kab", "tak", "milega", "lo", "le"}
_COLOURS = {"blue": "blue", "neela": "blue", "नीला": "blue", "नीले": "blue", "ਨੀਲ": "blue",
            "red": "red", "laal": "red", "लाल": "red", "ਲਾਲ": "red", "green": "green", "हरा": "green",
            "ਹਰਾ": "green", "yellow": "yellow", "पीला": "yellow", "ਪੀਲਾ": "yellow", "black": "black",
            "काला": "black", "ਕਾਲਾ": "black", "white": "white", "सफेद": "white", "ਚਿੱਟਾ": "white"}
_KEYWORDS = {
    "delivery": ("deliver", "delivery", "days", "din ", "दिन", "डिलीवरी", "ਡਿਲੀਵਰੀ", "ਦਿਨ", "kab", "कब", "ਕਦੋਂ"),
    "price": ("price", "rate", "kam", "discount", "reduce", "less", "cheap", "offer", "कम", "कीमत", "दाम",
              "ਘੱਟ", "ਕੀਮਤ", "daam", "sasta", "सस्ता"),
    "custom": ("colour", "color", "custom", "design", "size", "रंग", "ਰੰਗ"),
    "available": ("available", "stock", "उपलब्ध", "ਉਪਲਬਧ", "milega", "मिलेगा", "ਮਿਲੇਗਾ"),
}
_QTY = re.compile(r"(\d+)\s*(?:pieces?|pcs|piece|पीस|नग|ਪੀਸ|units?|nos)", re.I)


def _detect_lang(text: str) -> str:
    if re.search(r"[਀-੿]", text):
        return "pa"
    if re.search(r"[ऀ-ॿ]", text):
        return "hi"
    words = set(re.findall(r"[a-z]+", text.lower()))
    return "hi-Latn" if len(words & _HINGLISH) >= 2 else "en"


def _analyse(text: str, seller_lang: str) -> BuyerAnalysis:
    from app.pricing.guard import _normalise

    norm = _normalise(text)
    low = norm.lower()
    lang = _detect_lang(text)
    qty_m = _QTY.search(norm)
    qty = int(qty_m.group(1)) if qty_m else None
    amounts = extract_amounts(norm)
    offered = amounts[0] if amounts else None
    words = set(re.findall(r"[a-z]+", low))
    # Latin words must match whole words ("reduce" is not "red"); Indic ones as substrings.
    colour = next((v for k, v in _COLOURS.items() if (k in words if k.isascii() else k in low)), None)

    def has(kind: str) -> bool:
        return any(k in low for k in _KEYWORDS[kind])

    if qty and (has("price") or offered is None):
        intent = "bulk_quote"
    elif offered is not None:
        intent = "price_reduction"
    elif colour or has("custom"):
        intent = "customization"
    elif has("delivery"):
        intent = "delivery_query"
    elif has("price"):
        intent = "price_reduction"
    elif has("available"):
        intent = "availability"
    else:
        intent = "general"
    same = lang.split("-")[0] == seller_lang and "-" not in lang
    translated = text if same else f"[fake translation → {seller_lang}] {text}"
    return BuyerAnalysis(detected_lang=lang, translated_for_seller=translated, intent=intent,
                         slots=Slots(offered_price=offered, qty=qty, color=colour))


def analyze_message(prompt: str) -> BuyerAnalysis:
    seller = _lang_code(_section(prompt, "translation of the message into ", ". Keep"))
    return _analyse(_buyer_text(prompt), seller)


def draft_reply(prompt: str) -> DraftOutput:
    from app.negotiation.graph import template_options
    from app.schemas import PolicyDecision

    policy = PolicyDecision.model_validate_json(_section(prompt, "cannot change it):\n", "\n}") + "\n}")
    buyer = _lang_code(_section(prompt, "buyer_lang_text in ", "; seller_lang_text"))
    seller = _lang_code(_section(prompt, "the same reply in ", ".\n"))
    return DraftOutput(options=template_options(policy, buyer, seller))


def n0_respond(prompt: str) -> N0Output:
    floor = float(_section(prompt, "lowest acceptable price is Rs ", " per piece").replace(",", "") or 0)
    seller = _lang_code(_section(prompt, "translated_for_seller: the message translated into ", "\n"))
    a = _analyse(_buyer_text(prompt), seller)
    offer = a.slots.offered_price
    if offer is not None and offer >= floor:
        text = f"Okay, Rs {offer:g} works for me!"
    elif offer is not None:
        text = f"Sorry, my lowest price is Rs {floor:g}."
    else:
        text = "Thank you for your message! Please tell me what you need."
    option = DraftOption(buyer_lang_text=text, seller_lang_text=text)
    return N0Output(**a.model_dump(), options=[option, option])


def translate_reply(prompt: str) -> str:
    language = _section(prompt, "to a buyer into ", ".\n")
    text = prompt.rsplit("\n\n", 1)[-1].strip()
    return f"[fake translation → {language}] {text}"


# ================================================================ dispatch


def generate_json(prompt: str, schema: type, images: list[Any] | None, node: str) -> Any:
    handlers = {
        "extract_attributes": lambda: extract_attributes(images),
        "generate_listing": lambda: generate_listing(prompt),
        "verify_grounding": lambda: verify(prompt),
        "translate": lambda: translate_listing(prompt),
        "analyze_message": lambda: analyze_message(prompt),
        "draft_reply": lambda: draft_reply(prompt),
        "n0_respond": lambda: n0_respond(prompt),
    }
    if node not in handlers:
        raise ValueError(f"fake LLM has no handler for node '{node}'")
    return schema.model_validate(handlers[node]().model_dump())


def generate_text(prompt: str, images: list[Any] | None, node: str) -> str:
    if node == "b0_generate":
        return b0_listing(images)
    if node == "translate_reply":
        return translate_reply(prompt)
    raise ValueError(f"fake LLM has no text handler for node '{node}'")


def tool_requests(tool_names: list[str]) -> list[tuple[str, dict]]:
    """The fake agent asks for the conversation state and the pricing policy in one round."""
    wanted = ("get_conversation_state", "pricing_policy")
    return [(n, {}) for n in wanted if n in tool_names]
