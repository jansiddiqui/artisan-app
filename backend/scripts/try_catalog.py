"""Run analyze + generate with all 3 variants (b0, b1, full) on one image and compare.

Uses REAL Gemini + Supabase (keys from backend/.env). Runs the FastAPI app
in-process, so no server needs to be running.

Usage (from backend/):
    python scripts/try_catalog.py                      # uses scripts/sample.jpg
    python scripts/try_catalog.py path\\to\\photo.jpg
    python scripts/try_catalog.py photo.jpg --variants full b1
"""

import argparse
import sys
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")  # Hindi/Punjabi output on Windows consoles

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.main import app  # noqa: E402

# Fake artisan answers matching the sample pot. Edit freely for your own photo.
FAKE_FACTS = {
    "artisan_facts": {
        "material": "terracotta clay",
        "size": "22 cm tall, 18 cm wide",
        "technique": "hand-thrown on a potter's wheel; dots and bands hand-painted",
        "region": "Khurja, Uttar Pradesh",
        "care": "wipe with a dry cloth; not for holding water",
    },
    "list_price": 650,
    "floor_price": 500,
    "max_discount_pct": 15,
    "bulk_tiers": [{"min_qty": 10, "discount_pct": 8}],
    "allow_customization": True,
    "delivery_days": "5-7 days",
}
VARIANTS = ["b0", "b1", "full"]
COL = 34


def run_variant(client: TestClient, seller_id: str, image: bytes, variant: str) -> dict:
    t0 = time.perf_counter()
    started = datetime.now(timezone.utc).isoformat()
    a = client.post(
        f"/catalog/analyze?variant={variant}",
        files={"image": ("photo.jpg", image, "image/jpeg")},
        data={"seller_id": seller_id},
    )
    if a.status_code != 201:
        return {"variant": variant, "error": f"analyze {a.status_code}: {a.text[:300]}"}
    analyzed = a.json()
    g = client.post(f"/catalog/{analyzed['product_id']}/generate?variant={variant}", json=FAKE_FACTS)
    if g.status_code != 200:
        return {"variant": variant, "error": f"generate {g.status_code}: {g.text[:300]}"}
    out = g.json()

    # Tokens/latency for this variant's LLM calls, from llm_calls.
    rows = (db.get_supabase().table("llm_calls")
            .select("id,node,model,latency_ms,input_tokens,output_tokens,ok,error")
            .eq("variant", variant).gte("created_at", started).order("id").execute().data)
    return {
        "variant": variant,
        "seconds": time.perf_counter() - t0,
        "analyze": analyzed,
        "listing": out["listing"],
        "verification": out["verification"],
        "llm_rows": rows,
    }


def cell(text: object, width: int = COL) -> str:
    s = str(text)
    return (s[: width - 1] + "…") if len(s) > width else s.ljust(width)


def print_table(results: list[dict]) -> None:
    ok = [r for r in results if "error" not in r]
    rows: list[tuple[str, list[str]]] = [
        ("title (en)", [r["listing"]["en"]["title"] for r in ok]),
        ("attributes extracted", [len(r["analyze"]["attributes"]) for r in ok]),
        ("  visible/inferred/unknown", [
            "/".join(str(sum(a["provenance"] == p for a in r["analyze"]["attributes"]))
                     for p in ("visible", "inferred", "unknown")) for r in ok]),
        ("questions for artisan", [len(r["analyze"]["questions_for_artisan"]) for r in ok]),
        ("claims checked", [len(r["verification"]["checks"]) for r in ok]),
        ("unsupported claims", [r["verification"]["unsupported_count"] for r in ok]),
        ("verifier mode", [r["verification"]["mode"] for r in ok]),
        ("retries used", [r["verification"]["retries_used"] for r in ok]),
        ("sentences removed", [len(r["verification"]["removed_sentences"]) for r in ok]),
        ("LLM calls", [len(r["llm_rows"]) for r in ok]),
        ("models used", [",".join(sorted({x["model"] for x in r["llm_rows"]})) for r in ok]),
        ("input / output tokens", [
            f"{sum(x['input_tokens'] or 0 for x in r['llm_rows'])} / "
            f"{sum(x['output_tokens'] or 0 for x in r['llm_rows'])}" for r in ok]),
        ("wall time (s)", [f"{r['seconds']:.1f}" for r in ok]),
    ]
    print(cell("", 28) + "".join(cell(r["variant"]) for r in ok))
    print("-" * (28 + COL * len(ok)))
    for label, values in rows:
        print(cell(label, 28) + "".join(cell(v) for v in values))


def print_details(r: dict) -> None:
    print(f"\n{'=' * 20} {r['variant']} {'=' * 20}")
    if "error" in r:
        print("ERROR:", r["error"])
        return
    en = r["listing"]["en"]
    print("LLM CALLS (in order):")
    for row in r["llm_rows"]:
        note = "" if row["ok"] else f"  FAILED: {(row.get('error') or '')[:120]}"
        if row["ok"] and row.get("error"):
            note = f"  ({row['error'][:80]})"
        print(f"  {row['node']:<20} {row['model']:<24} {row['latency_ms'] / 1000:6.1f} s  "
              f"in {row['input_tokens'] or 0:>5}  out {row['output_tokens'] or 0:>5}{note}")
    print("TITLE:", en["title"])
    print(textwrap.fill("DESCRIPTION: " + en["description"], 100))
    if en["specifications"]:
        print("SPECS:", "; ".join(en["specifications"]))
    if en["tags"]:
        print("TAGS:", ", ".join(en["tags"]))
    bad = [c for c in r["verification"]["checks"] if not c["supported"]]
    print(f"UNSUPPORTED ({len(bad)}):")
    for c in bad:
        print(f"  - {c['claim']}  [{c['reason']}]")
    for s in r["verification"]["removed_sentences"]:
        print(f"  removed: {s}")
    for lang in ("hi", "pa"):
        if lang in r["listing"]:
            print(f"TITLE ({lang}):", r["listing"][lang]["title"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", nargs="?", default=str(Path(__file__).with_name("sample.jpg")))
    parser.add_argument("--variants", nargs="+", default=VARIANTS, choices=VARIANTS)
    args = parser.parse_args()

    image = Path(args.image).read_bytes()
    client = TestClient(app)
    seller = client.post("/users", json={"name": "try_catalog script", "role": "seller"}).json()
    print(f"Image: {args.image}  |  seller {seller['id']}\n")

    results = []
    for v in args.variants:
        print(f"running {v} ...", flush=True)
        results.append(run_variant(client, seller["id"], image, v))

    print()
    print_table(results)
    for r in results:
        print_details(r)
    return 1 if any("error" in r for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
