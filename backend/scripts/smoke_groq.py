"""Live smoke check for the Groq provider. Uses GROQ_API_KEY from backend/.env (or the
environment) and REAL Groq calls; each call is logged in llm_calls with provider='groq'.

Run from the backend folder:
    python scripts/smoke_groq.py
    python scripts/smoke_groq.py --model qwen/qwen3.8-27b --no-fallback

Checks (each one runs even if an earlier one failed):
  1. text call
  2. image extraction on scripts/sample.jpg (catalog EXTRACT prompt -> AttributeExtraction)
  3. JSON-schema call (small Pydantic schema)
  4. tool call (the model must call a pricing tool; arguments and result are printed)
"""

import argparse
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from pydantic import BaseModel, Field  # noqa: E402

from app import llm  # noqa: E402
from app.catalog import prompts as catalog_prompts  # noqa: E402
from app.catalog.graph import resize_image  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.schemas import AttributeExtraction  # noqa: E402

SAMPLE = Path(__file__).with_name("sample.jpg")


class Quote(BaseModel):
    item: str = Field(description="What is being sold")
    price_rupees: int = Field(description="Price per piece in rupees")
    in_stock: bool


def check_text() -> None:
    out = llm.generate_text("Reply with exactly the word: pong", node="smoke_groq_text", variant="smoke")
    print(f"reply: {out!r}")
    assert "pong" in out.lower(), "expected 'pong'"


def check_image() -> None:
    image = resize_image(SAMPLE.read_bytes())  # same resize as the app: max 1024 px JPEG
    out = llm.generate_json(catalog_prompts.EXTRACT, AttributeExtraction, [llm.ImageInput(image, "image/jpeg")],
                            node="smoke_groq_image", variant="smoke")
    for a in out.attributes:
        print(f"  {a.name:<18} {a.provenance:<9} {a.confidence:.2f}  {a.value}")
    print(f"  questions: {out.questions_for_artisan}")
    assert out.attributes, "no attributes returned"


def check_json() -> None:
    out = llm.generate_json(
        "A seller offers a hand-painted terracotta pot for 650 rupees per piece and has some in stock. "
        "Fill in the quote.", Quote, node="smoke_groq_json", variant="smoke")
    print(f"parsed: {out.model_dump()}")
    assert out.price_rupees == 650, "expected price 650"


def check_tools() -> None:
    def pricing_policy(offered_price: float | None = None, qty: int | None = None) -> dict:
        return {"decision": "counter", "counter_price": 680, "seen_offer": offered_price, "seen_qty": qty}

    tool = llm.Tool(
        "pricing_policy", "The ONLY source of prices. Call it for any price question.",
        {"type": "object", "properties": {"offered_price": {"type": "number"}, "qty": {"type": "integer"}}},
        pricing_policy,
    )
    calls = llm.run_tool_agent(
        "A buyer offers 500 rupees per piece for 2 pots. Call pricing_policy with the offer and quantity, "
        "then answer DONE.", [tool], node="smoke_groq_tools", variant="smoke",
        stop_when=lambda cs: any(c.name == "pricing_policy" for c in cs))
    for c in calls:
        print(f"  called {c.name}({c.args}) -> {c.result}")
    assert any(c.name == "pricing_policy" for c in calls), "the model did not call pricing_policy"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", help="Groq model (default: GROQ_MODEL)")
    parser.add_argument("--no-fallback", action="store_true", help="disable the fallback model")
    args = parser.parse_args()

    s = get_settings()
    if not s.GROQ_API_KEY:
        print("GROQ_API_KEY is not set (backend/.env or environment).")
        return 2
    failures = 0
    with llm.overrides(provider="groq", model=args.model, allow_fallback=False if args.no_fallback else None):
        cfg = llm.current_config()
        print(f"provider={cfg.provider} model={cfg.model} fallback={cfg.fallback_model or '-'} "
              f"allow_fallback={cfg.allow_fallback}")
        for name, fn in [("text", check_text), ("image extraction", check_image),
                         ("JSON schema", check_json), ("tool call", check_tools)]:
            print(f"\n== {name}")
            t0 = time.perf_counter()
            try:
                fn()
                print(f"PASS ({time.perf_counter() - t0:.1f} s)")
            except Exception as e:  # noqa: BLE001 - report every failure
                failures += 1
                kind = f" [kind={e.kind}]" if isinstance(e, llm.LLMError) else ""
                print(f"FAIL{kind}: {e}")
                traceback.print_exc(limit=1)
    print(f"\n{4 - failures}/4 checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
