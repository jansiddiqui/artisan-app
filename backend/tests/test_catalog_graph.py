"""Catalog workflow unit tests (fake LLM + fake DB, no real API calls)."""

import io

import pytest
from PIL import Image
from pydantic import ValidationError

from app.catalog import graph
from app.schemas import ArtisanFacts, AttributeExtraction, Listing
from tests.conftest import (
    INFERRED_MATERIAL,
    UNKNOWN_VALUE,
    VISIBLE_COLOR,
    default_extraction,
    default_listing,
    verify_with,
)

FACTS = ArtisanFacts(
    artisan_facts={"material": "terracotta", "size": "20 cm tall", "region": ""},
    list_price=500, floor_price=400,
)
KHURJA = "Made in Khurja by a fifth-generation potter"


def analyze_and_generate(fake_db, jpeg: bytes, variant: str, analyze_variant: str | None = None) -> dict:
    seller = fake_db.insert_user({"name": "Asha", "role": "seller", "preferred_lang": "hi"})
    product = graph.run_analyze(jpeg, seller["id"], analyze_variant or variant)
    return graph.run_generate(product, FACTS, variant)


# ----------------------------------------------------------- extraction


def test_extraction_parses_valid_json() -> None:
    raw = default_extraction().model_dump_json()
    parsed = AttributeExtraction.model_validate_json(raw)
    assert parsed.attributes[2].value == VISIBLE_COLOR
    assert len(parsed.questions_for_artisan) == 2


@pytest.mark.parametrize("bad", [{"provenance": "guessed"}, {"confidence": 1.5}, {"confidence": -0.1}])
def test_extraction_rejects_bad_values(bad: dict) -> None:
    attr = {"name": "colors", "value": "red", "provenance": "visible", "confidence": 0.5, **bad}
    with pytest.raises(ValidationError):
        AttributeExtraction.model_validate({"attributes": [attr], "questions_for_artisan": []})


def test_analyze_resizes_uploads_and_saves_draft(fake_db, fake_llm, jpeg_bytes) -> None:
    seller = fake_db.insert_user({"name": "Asha", "role": "seller"})
    product = graph.run_analyze(jpeg_bytes, seller["id"], "full")

    assert product["status"] == "draft"
    assert product["attributes"]["variant"] == "full"
    assert product["attributes"]["questions_for_artisan"]
    stored = Image.open(io.BytesIO(fake_db.images[product["image_url"]]))
    assert max(stored.size) == 1024 and stored.format == "JPEG"
    assert fake_llm.calls[0]["images"][0].mime_type == "image/jpeg"


def test_resize_rejects_non_image() -> None:
    with pytest.raises(ValueError):
        graph.resize_image(b"definitely not an image")


# ---------------------------------------------------- provenance filter


def test_full_filter_never_passes_inferred_or_unknown_as_facts() -> None:
    facts, uncertain = graph.build_generation_inputs(default_extraction().attributes, FACTS, "full")
    joined = "\n".join(facts)
    assert f"colors: {VISIBLE_COLOR}" in facts
    assert "material: terracotta" in facts
    assert INFERRED_MATERIAL not in joined and UNKNOWN_VALUE not in joined
    assert uncertain == [f"visible_materials: {INFERRED_MATERIAL}"]
    assert all("region" not in f for f in facts)  # empty artisan answers are dropped


def test_full_generate_prompt_respects_filter(fake_db, fake_llm, jpeg_bytes) -> None:
    analyze_and_generate(fake_db, jpeg_bytes, "full")
    prompt = fake_llm.prompts("generate_listing")[0]
    verified = prompt.split("VERIFIED FACTS")[1].split("UNCERTAIN OBSERVATIONS")[0]
    uncertain = prompt.split("UNCERTAIN OBSERVATIONS")[1].split("Rules:")[0]
    assert VISIBLE_COLOR in verified and "terracotta" in verified
    assert INFERRED_MATERIAL not in verified and INFERRED_MATERIAL in uncertain
    assert UNKNOWN_VALUE not in prompt
    assert fake_llm.calls[1]["images"] is None  # generation sees facts only, not the photo


def test_b1_passes_all_attributes_as_facts() -> None:
    facts, uncertain = graph.build_generation_inputs(default_extraction().attributes, FACTS, "b1")
    joined = "\n".join(facts)
    assert INFERRED_MATERIAL in joined and UNKNOWN_VALUE in joined
    assert uncertain == []


# ------------------------------------------------------- verifier loop


def test_verifier_retry_loop_stops_at_two_then_removes(fake_db, fake_llm, jpeg_bytes) -> None:
    fake_llm.handlers["verify_grounding"] = verify_with({KHURJA})  # never fixed
    product = analyze_and_generate(fake_db, jpeg_bytes, "full")

    assert fake_llm.nodes().count("generate_listing") == 3  # first + 2 retries
    assert fake_llm.nodes().count("verify_grounding") == 3
    v = product["verification"]
    assert v["retries_used"] == 2 and v["unsupported_count"] == 1 and v["mode"] == "enforce"
    assert v["removed_sentences"] == ["It was made in Khurja by a fifth-generation potter."]
    en = product["listing"]["en"]
    assert "Khurja" not in en["description"] and KHURJA not in en["claims"]
    # Regeneration prompts carry the unsupported claim as feedback.
    regen = fake_llm.prompts("generate_listing")
    assert KHURJA not in regen[0] and KHURJA in regen[1] and KHURJA in regen[2]


def test_verifier_loop_stops_early_when_fixed(fake_db, fake_llm, jpeg_bytes) -> None:
    fixed = default_listing().model_copy(update={
        "description": "A round vase in orange-brown. It has white dots.",
        "claims": ["The vase is orange-brown", "The vase has white dots"],
    })
    fake_llm.handlers["generate_listing"] = [lambda p, s, i: default_listing(), lambda p, s, i: fixed]
    fake_llm.handlers["verify_grounding"] = verify_with({KHURJA})
    product = analyze_and_generate(fake_db, jpeg_bytes, "full")

    assert fake_llm.nodes().count("generate_listing") == 2
    v = product["verification"]
    assert v["retries_used"] == 1 and v["unsupported_count"] == 0 and v["removed_sentences"] == []


def test_all_supported_needs_no_retry(fake_db, fake_llm, jpeg_bytes) -> None:
    product = analyze_and_generate(fake_db, jpeg_bytes, "full")
    assert fake_llm.nodes().count("generate_listing") == 1
    assert product["verification"]["retries_used"] == 0
    assert set(product["listing"]) == {"en", "hi", "pa"}
    assert product["listing"]["hi"]["title"].startswith("[hi]")
    assert product["list_price"] == 500 and product["artisan_facts"]["material"] == "terracotta"


# --------------------------------------------------------- removal


def test_remove_unsupported_drops_matching_sentences_specs_features() -> None:
    listing = Listing(
        title="Blue vase",
        description="This vase is blue. It is made of pure brass. Great for flowers!",
        specifications=["Colour: blue", "Material: pure brass"],
        features=["Glossy finish", "Pure brass body"],
        claims=["The vase is blue", "made of pure brass"],
    )
    cleaned, removed = graph.remove_unsupported(listing, ["made of pure brass"])
    assert cleaned.description == "This vase is blue. Great for flowers!"
    assert cleaned.specifications == ["Colour: blue"]
    assert cleaned.features == ["Glossy finish"]
    assert cleaned.claims == ["The vase is blue"]
    assert removed == ["It is made of pure brass.", "Material: pure brass", "Pure brass body"]


def test_remove_unsupported_is_conservative_on_weak_overlap() -> None:
    # Only half of the claim's content words match: keep the text rather than over-delete.
    listing = Listing(title="t", description="A solid brass body.", claims=[])
    cleaned, removed = graph.remove_unsupported(listing, ["made of pure brass"])
    assert removed == [] and cleaned.description == "A solid brass body."


def test_claim_in_text_uses_word_overlap() -> None:
    assert graph.claim_in_text("The vase is made of terracotta", "Crafted from terracotta, this vase...")
    assert not graph.claim_in_text("The vase is made of terracotta", "It has white dots.")


# ------------------------------------------------------ variant routing


def test_b0_routing(fake_db, fake_llm, jpeg_bytes) -> None:
    product = analyze_and_generate(fake_db, jpeg_bytes, "b0")
    # No extraction in analyze; plain prompt with the image; verifier report-only.
    assert fake_llm.nodes() == ["b0_generate", "verify_grounding", "translate", "translate"]
    assert fake_llm.calls[0]["images"] is not None
    assert all(c["variant"] == "b0" for c in fake_llm.calls)
    assert product["listing"]["en"]["title"] == "Pretty pot"
    assert product["verification"]["mode"] == "report_only"
    assert "NONE" in fake_llm.prompts("verify_grounding")[0]  # verifier splits claims itself


def test_b1_routing_is_report_only(fake_db, fake_llm, jpeg_bytes) -> None:
    fake_llm.handlers["verify_grounding"] = verify_with({KHURJA})
    product = analyze_and_generate(fake_db, jpeg_bytes, "b1")
    assert fake_llm.nodes() == ["extract_attributes", "generate_listing", "verify_grounding",
                                "translate", "translate"]
    v = product["verification"]
    assert v["mode"] == "report_only" and v["unsupported_count"] == 1
    assert v["retries_used"] == 0 and v["removed_sentences"] == []
    assert "Khurja" in product["listing"]["en"]["description"]  # text unchanged


def test_full_routing(fake_db, fake_llm, jpeg_bytes) -> None:
    analyze_and_generate(fake_db, jpeg_bytes, "full")
    assert fake_llm.nodes() == ["extract_attributes", "generate_listing", "verify_grounding",
                                "translate", "translate"]
    assert all(c["variant"] == "full" for c in fake_llm.calls)


def test_parse_b0_output_handles_format_and_fallback() -> None:
    ok = graph.parse_b0_output("**TITLE:** Clay pot\nDESCRIPTION: Nice pot.\nMore text.\nTAGS: pot, clay")
    assert ok.title == "Clay pot" and ok.description == "Nice pot.\nMore text."
    assert ok.tags == ["pot", "clay"]
    loose = graph.parse_b0_output("Just a paragraph about a pot.")
    assert loose.description == "Just a paragraph about a pot." and loose.title


def test_verifier_sends_photo_only_for_b0(fake_db, fake_llm, jpeg_bytes) -> None:
    # full/b1 have the extracted attributes as evidence: text-only call (Groq: text model)
    analyze_and_generate(fake_db, jpeg_bytes, "full")
    verify = [c for c in fake_llm.calls if c["node"] == "verify_grounding"][0]
    assert verify["images"] is None and "No photo is attached" in verify["prompt"]
    # b0 has no extraction: the photo is the only evidence of what is visible
    fake_llm.calls.clear()
    analyze_and_generate(fake_db, jpeg_bytes, "b0")
    verify = [c for c in fake_llm.calls if c["node"] == "verify_grounding"][0]
    assert verify["images"] is not None and "photo is attached" in verify["prompt"]


def test_translate_is_compact(fake_db, fake_llm, jpeg_bytes) -> None:
    product = analyze_and_generate(fake_db, jpeg_bytes, "full")
    prompt = fake_llm.prompts("translate")[0]
    source = prompt.split("LISTING JSON:", 1)[1]
    assert '"claims"' not in source and '"seo_keywords"' not in source and '"title"' in source
    assert product["listing"]["hi"]["claims"] == [] and product["listing"]["hi"]["seo_keywords"] == []