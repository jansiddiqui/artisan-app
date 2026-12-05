"""Catalog workflow (CLAUDE.md section 6), built with LangGraph.

Graph A (analyze):  resize -> upload -> [extract_attributes, skipped for b0] -> save_draft
Graph B (generate): load_image -> generate (b0 plain prompt | structured listing)
                    -> verify_grounding -> [full only: regenerate with feedback, max 2]
                    -> [full only: remove still-unsupported sentences] -> translate -> save

Variants:
  b0   plain prompt from the image only; verifier runs in report-only mode
  b1   extraction -> generation with ALL attributes (no provenance filter); report-only verifier
  full provenance filter + verifier loop + removal (default)

Nodes call `llm.*` and `db.*` through their modules so tests can monkeypatch them.
"""

import io
import json
import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from PIL import Image, ImageOps, UnidentifiedImageError

from app import db, llm
from app.catalog import prompts
from app.llm import ImageInput
from app.schemas import (
    ArtisanFacts,
    Attribute,
    AttributeExtraction,
    ClaimCheck,
    Listing,
    TranslatedListing,
    Verification,
    VerifyOutput,
)

MAX_RETRIES = 2  # regenerations after the first listing (full variant only)
MAX_IMAGE_SIDE = 1024
JPEG = "image/jpeg"


# =============================================================== helpers


def resize_image(data: bytes) -> bytes:
    """Fix EXIF rotation, shrink so the longest side <= 1024 px, re-encode as JPEG.
    Raises ValueError if the bytes are not an image."""
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
    except (UnidentifiedImageError, OSError) as e:
        raise ValueError("file is not a readable image") from e
    img = img.convert("RGB")
    img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


def stored_attributes(product: dict[str, Any]) -> list[Attribute]:
    """Attributes saved by analyze (empty for b0 products)."""
    stored = product.get("attributes") or {}
    return [Attribute.model_validate(a) for a in stored.get("attributes", [])]


def _lines(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items) if items else "- None"


def _attr_line(a: Attribute) -> str:
    return f"{a.name}: {a.value}"


def _fact_lines(facts: ArtisanFacts) -> list[str]:
    return [f"{k}: {v}" for k, v in facts.artisan_facts.items() if str(v).strip()]


def build_generation_inputs(
    attributes: list[Attribute], facts: ArtisanFacts, variant: str
) -> tuple[list[str], list[str]]:
    """Return (facts, uncertain) lines for the GENERATE prompt.

    full: facts = visible attributes + artisan facts; uncertain = inferred attributes;
          unknown attributes are dropped entirely (the provenance filter).
    b1:   every attribute is passed as a fact (no provenance filter).
    """
    artisan = _fact_lines(facts)
    if variant == "b1":
        return [_attr_line(a) for a in attributes] + artisan, []
    visible = [_attr_line(a) for a in attributes if a.provenance == "visible"]
    uncertain = [_attr_line(a) for a in attributes if a.provenance == "inferred"]
    return visible + artisan, uncertain


def parse_b0_output(text: str) -> Listing:
    """Parse the labelled TITLE/DESCRIPTION/TAGS text of the b0 baseline (no schema)."""

    def grab(label: str) -> str:
        m = re.search(
            # Tolerates markdown bold: "TITLE:", "**TITLE:**", "**TITLE**:"
            rf"^\s*\**{label}\**\s*:\s*\**\s*(.*?)(?=^\s*\**(?:TITLE|DESCRIPTION|TAGS)\**\s*:|\Z)",
            text,
            flags=re.IGNORECASE | re.MULTILINE | re.DOTALL,
        )
        return m.group(1).strip() if m else ""

    title, description, tags = grab("TITLE"), grab("DESCRIPTION"), grab("TAGS")
    if not description:  # model ignored the format: keep the whole text
        description = text.strip()
    return Listing(
        title=title or description.split("\n")[0][:80],
        description=description,
        tags=[t.strip() for t in tags.split(",") if t.strip()],
    )


# ---- removal of unsupported sentences (deterministic)

_STOPWORDS = {
    "the", "and", "with", "this", "that", "for", "are", "has", "have", "its", "was", "from",
    "into", "made", "can", "will", "each", "item", "product", "piece", "which", "your", "you",
}


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 3 and w not in _STOPWORDS}


def claim_in_text(claim: str, text: str, threshold: float = 0.6) -> bool:
    """True if `text` expresses `claim`: exact substring, or >= 60% of the claim's
    content words appear in the text."""
    c, t = claim.lower().strip(" ."), text.lower()
    if c and c in t:
        return True
    words = _content_words(claim)
    return bool(words) and len(words & _content_words(text)) / len(words) >= threshold


def split_sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if s]


def remove_unsupported(listing: Listing, unsupported: list[str]) -> tuple[Listing, list[str]]:
    """Drop every description sentence / spec / feature that contains an unsupported claim.
    Returns (cleaned listing, removed texts). The title is kept as is."""
    removed: list[str] = []

    def keep(text: str) -> bool:
        if any(claim_in_text(c, text) for c in unsupported):
            removed.append(text)
            return False
        return True

    sentences = [s for s in split_sentences(listing.description) if keep(s)]
    cleaned = listing.model_copy(
        update={
            "description": " ".join(sentences),
            "specifications": [s for s in listing.specifications if keep(s)],
            "features": [f for f in listing.features if keep(f)],
            "claims": [c for c in listing.claims if c not in unsupported],
        }
    )
    return cleaned, removed


def _unsupported(checks: list[ClaimCheck]) -> list[str]:
    return [c.claim for c in checks if not c.supported]


# ============================================================ Graph A


class AnalyzeState(TypedDict, total=False):
    raw_image: bytes
    seller_id: str
    variant: str
    image: bytes
    image_url: str
    extraction: AttributeExtraction
    product: dict[str, Any]


def _resize(state: AnalyzeState) -> dict:
    return {"image": resize_image(state["raw_image"])}


def _upload(state: AnalyzeState) -> dict:
    return {"image_url": db.upload_image(state["image"], "product.jpg", JPEG)}


def _extract_attributes(state: AnalyzeState) -> dict:
    extraction = llm.generate_json(
        prompts.EXTRACT,
        AttributeExtraction,
        [ImageInput(state["image"], JPEG)],
        node="extract_attributes",
        variant=state["variant"],
    )
    return {"extraction": extraction}


def _save_draft(state: AnalyzeState) -> dict:
    extraction = state.get("extraction") or AttributeExtraction(attributes=[], questions_for_artisan=[])
    product = db.insert_product(
        {
            "seller_id": state["seller_id"],
            "status": "draft",
            "image_url": state["image_url"],
            # Stored with the variant so generate can tell b0 products (no extraction) apart.
            "attributes": {"variant": state["variant"], **extraction.model_dump(mode="json")},
        }
    )
    return {"product": product}


def build_analyze_graph():
    g = StateGraph(AnalyzeState)
    g.add_node("resize", _resize)
    g.add_node("upload", _upload)
    g.add_node("extract_attributes", _extract_attributes)
    g.add_node("save_draft", _save_draft)
    g.add_edge(START, "resize")
    g.add_edge("resize", "upload")
    g.add_conditional_edges(
        "upload",
        lambda s: "save_draft" if s["variant"] == "b0" else "extract_attributes",
        ["save_draft", "extract_attributes"],
    )
    g.add_edge("extract_attributes", "save_draft")
    g.add_edge("save_draft", END)
    return g.compile()


# ============================================================ Graph B


class GenerateState(TypedDict, total=False):
    product: dict[str, Any]
    facts: ArtisanFacts
    variant: str
    translate: bool
    image: bytes
    listing: Listing
    checks: list[ClaimCheck]
    retries: int
    removed: list[str]
    translations: dict[str, Listing]
    product_out: dict[str, Any]


def _load_image(state: GenerateState) -> dict:
    return {"image": db.download_image(state["product"]["image_url"]), "retries": 0, "removed": []}


def _generate_b0(state: GenerateState) -> dict:
    text = llm.generate_text(
        prompts.B0, [ImageInput(state["image"], JPEG)], node="b0_generate", variant="b0"
    )
    return {"listing": parse_b0_output(text)}


def _generate_listing(state: GenerateState) -> dict:
    """First generation, or a regeneration with feedback if a verify pass already ran."""
    variant = state["variant"]
    facts, uncertain = build_generation_inputs(
        stored_attributes(state["product"]), state["facts"], variant
    )
    previous = _unsupported(state.get("checks") or [])
    feedback = prompts.GENERATE_FEEDBACK.format(unsupported=_lines(previous)) if previous else ""
    listing = llm.generate_json(
        prompts.GENERATE.format(facts=_lines(facts), uncertain=_lines(uncertain), feedback=feedback),
        Listing,
        node="generate_listing",
        variant=variant,
    )
    retries = state.get("retries", 0) + (1 if previous else 0)
    return {"listing": listing, "retries": retries}


def _verify_grounding(state: GenerateState) -> dict:
    """Checks every claim against the evidence. What was seen in the photo enters as the
    extracted visible/inferred attributes (identical for b1 and full). Only b0 has no
    extraction, so only b0 sends the photo itself; otherwise the photo would just be extra
    context, and the call runs text-only (on Groq: the text model, not the vision model)."""
    attributes = stored_attributes(state["product"])
    listing = state["listing"]
    shown = listing.model_dump(exclude={"claims"})
    send_photo = not attributes
    result = llm.generate_json(
        prompts.VERIFY.format(
            visible=_lines([_attr_line(a) for a in attributes if a.provenance == "visible"]),
            uncertain=_lines([_attr_line(a) for a in attributes if a.provenance == "inferred"]),
            facts=_lines(_fact_lines(state["facts"])),
            photo_note=prompts.VERIFY_PHOTO_NOTE if send_photo else prompts.VERIFY_NO_PHOTO_NOTE,
            listing=json.dumps(shown, ensure_ascii=False, indent=2),
            claims=_lines(listing.claims) if listing.claims else "NONE",
        ),
        VerifyOutput,
        [ImageInput(state["image"], JPEG)] if send_photo else None,
        node="verify_grounding",
        variant=state["variant"],
    )
    return {"checks": result.checks}


def _route_after_verify(state: GenerateState) -> str:
    if state["variant"] != "full" or not _unsupported(state["checks"]):
        return "translate"  # report-only variants, or nothing to fix
    if state["retries"] < MAX_RETRIES:
        return "generate_listing"  # regenerate with feedback
    return "remove_unsupported"


def _remove_unsupported(state: GenerateState) -> dict:
    listing, removed = remove_unsupported(state["listing"], _unsupported(state["checks"]))
    return {"listing": listing, "removed": removed}


def _translate(state: GenerateState) -> dict:
    if not state.get("translate", True):
        return {"translations": {}}
    # Compact in and out: only the fields shown to buyers. Claims and SEO keywords are
    # English-only verification/search data and are not repeated in hi/pa.
    fields = set(TranslatedListing.model_fields)
    source = json.dumps(state["listing"].model_dump(include=fields), ensure_ascii=False)
    out: dict[str, Listing] = {}
    for lang, (language, script_rule) in prompts.TRANSLATE_LANGS.items():
        translated = llm.generate_json(
            prompts.TRANSLATE.format(language=language, script_rule=script_rule, listing=source),
            TranslatedListing,
            node="translate",
            variant=state["variant"],
        )
        out[lang] = Listing.model_validate(
            {**translated.model_dump(include=fields), "claims": [], "seo_keywords": []})
    return {"translations": out}


def _save(state: GenerateState) -> dict:
    variant, checks, facts = state["variant"], state["checks"], state["facts"]
    verification = Verification(
        checks=checks,
        unsupported_count=len(_unsupported(checks)),
        retries_used=state.get("retries", 0),
        removed_sentences=state.get("removed", []),
        mode="enforce" if variant == "full" else "report_only",
        variant=variant,
    )
    listing = {"en": state["listing"], **state.get("translations", {})}
    product = db.update_product(
        state["product"]["id"],
        {
            "listing": {k: v.model_dump(mode="json") for k, v in listing.items()},
            "verification": verification.model_dump(mode="json"),
            **facts.model_dump(mode="json"),  # artisan_facts + pricing fields
        },
    )
    return {"product_out": product}


def build_generate_graph():
    g = StateGraph(GenerateState)
    g.add_node("load_image", _load_image)
    g.add_node("generate_b0", _generate_b0)
    g.add_node("generate_listing", _generate_listing)
    g.add_node("verify_grounding", _verify_grounding)
    g.add_node("remove_unsupported", _remove_unsupported)
    g.add_node("translate", _translate)
    g.add_node("save", _save)
    g.add_edge(START, "load_image")
    g.add_conditional_edges(
        "load_image",
        lambda s: "generate_b0" if s["variant"] == "b0" else "generate_listing",
        ["generate_b0", "generate_listing"],
    )
    g.add_edge("generate_b0", "verify_grounding")
    g.add_edge("generate_listing", "verify_grounding")
    g.add_conditional_edges(
        "verify_grounding",
        _route_after_verify,
        ["translate", "generate_listing", "remove_unsupported"],
    )
    g.add_edge("remove_unsupported", "translate")
    g.add_edge("translate", "save")
    g.add_edge("save", END)
    return g.compile()


ANALYZE_GRAPH = build_analyze_graph()
GENERATE_GRAPH = build_generate_graph()


# ============================================================ entry points


def run_analyze(raw_image: bytes, seller_id: str, variant: str = "full") -> dict[str, Any]:
    """Returns the saved draft product row. Raises ValueError for a bad image, LLMError on Gemini failure."""
    final = ANALYZE_GRAPH.invoke({"raw_image": raw_image, "seller_id": seller_id, "variant": variant})
    return final["product"]


def run_generate(
    product: dict[str, Any], facts: ArtisanFacts, variant: str = "full", translate: bool = True
) -> dict[str, Any]:
    """Returns the updated product row (listing + verification saved)."""
    final = GENERATE_GRAPH.invoke(
        {"product": product, "facts": facts, "variant": variant, "translate": translate}
    )
    return final["product_out"]
