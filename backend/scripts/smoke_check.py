"""Live smoke check for Gemini + Supabase. Uses real keys from backend/.env.

Run from the backend folder:   python scripts/smoke_check.py

Checks, in order (each one runs even if an earlier one failed):
  1. one tiny Gemini text call through app/llm.py
  2. insert + read back one row in llm_calls
  3. upload a small test image to the 'product-images' bucket and print its public URL
"""

import io
import sys
import traceback
from pathlib import Path

# Make `app` importable when run as a plain script.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from app import db, llm  # noqa: E402
from app.config import get_settings  # noqa: E402

SMOKE_NODE = "smoke_check"


def check_env() -> None:
    s = get_settings()
    missing = [
        name
        for name in ("GEMINI_API_KEY", "SUPABASE_URL", "SUPABASE_SERVICE_KEY")
        if not getattr(s, name)
    ]
    print(f"Model: {s.GEMINI_MODEL}")
    if missing:
        print(f"WARNING: empty in backend/.env: {', '.join(missing)}")


def check_gemini() -> None:
    text = llm.generate_text("Reply with exactly the word: pong", node=SMOKE_NODE, variant="smoke")
    print(f"Gemini replied: {text.strip()!r}")


def check_llm_calls_table() -> None:
    client = db.get_supabase()
    row = {"node": SMOKE_NODE, "variant": "smoke-db", "model": "none", "latency_ms": 0,
           "input_tokens": 0, "output_tokens": 0, "ok": True, "error": None}
    inserted = client.table("llm_calls").insert(row).execute().data[0]
    fetched = client.table("llm_calls").select("*").eq("id", inserted["id"]).execute().data
    assert fetched and fetched[0]["node"] == SMOKE_NODE, "row not found after insert"
    print(f"llm_calls insert+read OK (id={inserted['id']})")
    recent = (client.table("llm_calls").select("node,variant,ok,latency_ms,input_tokens,output_tokens")
              .eq("node", SMOKE_NODE).order("id", desc=True).limit(3).execute().data)
    print(f"Latest smoke rows: {recent}")


def check_storage() -> None:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 120, 60)).save(buf, format="JPEG")
    url = db.upload_image(buf.getvalue(), "smoke.jpg", "image/jpeg")
    print(f"Uploaded test image: {url}")


def main() -> int:
    check_env()
    failures = 0
    for name, fn in [("Gemini call", check_gemini), ("llm_calls table", check_llm_calls_table),
                     ("Storage upload", check_storage)]:
        print(f"\n== {name}")
        try:
            fn()
            print("PASS")
        except Exception as e:  # noqa: BLE001 - report every failure
            failures += 1
            print(f"FAIL: {e!r}")
            traceback.print_exc(limit=1)
    print(f"\n{3 - failures}/3 checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
