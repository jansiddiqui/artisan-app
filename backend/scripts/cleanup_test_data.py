"""Delete test users and everything they created, from the REAL Supabase project.

A user is "test data" only if their name matches one of TEST_NAME_PATTERNS (the e2e test
and the try_* scripts). Deleting a user removes, through the database's ON DELETE CASCADE
foreign keys, their products, conversations (as buyer or seller), messages and orders.
Product photos are removed from the 'product-images' bucket first.

Usage (from backend/):
    python scripts/cleanup_test_data.py            # dry run: only shows what would be deleted
    python scripts/cleanup_test_data.py --yes      # really delete
    python scripts/cleanup_test_data.py --pattern "^Demo " --yes   # extra name pattern
"""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from app import db  # noqa: E402

TEST_NAME_PATTERNS = [
    r"^E2E-",                                   # Playwright e2e (web/e2e/flow.spec.ts)
    r"^(Asha|Ravi) \d{6}$",                     # e2e runs before the E2E- prefix existed
    r"^try_catalog script$",                    # scripts/try_catalog.py
    r"^try_negotiation seller \((live|fake)\)$",  # scripts/try_negotiation.py
    r"^buyer n[012]$",                          # scripts/try_negotiation.py buyers
    r"^Live Test$",                             # tests/test_live_catalog.py
]
BUCKET_MARKER = f"/object/public/{db.PRODUCT_IMAGES_BUCKET}/"


def is_test_name(name: str, patterns: list[str]) -> bool:
    return any(re.search(p, name or "") for p in patterns)


def storage_path(image_url: str | None) -> str | None:
    if image_url and BUCKET_MARKER in image_url:
        return image_url.split(BUCKET_MARKER, 1)[1].split("?", 1)[0]
    return None


def chunks(items: list, n: int = 100):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def collect(patterns: list[str]) -> dict:
    sb = db.get_supabase()
    users = [u for u in sb.table("users").select("id,name,role,created_at").execute().data
             if is_test_name(u["name"], patterns)]
    ids = [u["id"] for u in users]
    products, conversations, messages, orders = [], [], [], []
    for part in chunks(ids):
        products += sb.table("products").select("id,seller_id,image_url").in_("seller_id", part).execute().data
        conversations += sb.table("conversations").select("id").in_("seller_id", part).execute().data
        conversations += sb.table("conversations").select("id").in_("buyer_id", part).execute().data
        orders += sb.table("orders").select("id").in_("buyer_id", part).execute().data
    product_ids = [p["id"] for p in products]
    for part in chunks(product_ids):  # conversations/orders on test products by other buyers
        conversations += sb.table("conversations").select("id").in_("product_id", part).execute().data
        orders += sb.table("orders").select("id").in_("product_id", part).execute().data
    conv_ids = sorted({c["id"] for c in conversations})
    for part in chunks(conv_ids):
        messages += sb.table("messages").select("id").in_("conversation_id", part).execute().data
    return {
        "users": users, "products": products, "conversations": conv_ids,
        "messages": messages, "orders": sorted({o["id"] for o in orders}),
        "images": [p for p in (storage_path(x["image_url"]) for x in products) if p],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="only show what would be deleted (default)")
    mode.add_argument("--yes", action="store_true", help="really delete")
    parser.add_argument("--pattern", action="append", default=[], help="extra regex for test user names")
    args = parser.parse_args()
    patterns = TEST_NAME_PATTERNS + args.pattern

    found = collect(patterns)
    users = found["users"]
    print("Patterns:", ", ".join(patterns))
    print(f"\nTest users found: {len(users)}")
    for u in sorted(users, key=lambda u: u["created_at"]):
        print(f"  {u['created_at'][:19]}  {u['role']:<6}  {u['name']}")
    print(f"\nWould delete: {len(users)} users, {len(found['products'])} products, "
          f"{len(found['conversations'])} conversations, {len(found['messages'])} messages, "
          f"{len(found['orders'])} orders, {len(found['images'])} images")

    if not args.yes:
        print("\nDRY RUN: nothing was deleted. Run again with --yes to delete.")
        return 0
    if not users:
        print("Nothing to delete.")
        return 0

    sb = db.get_supabase()
    bucket = sb.storage.from_(db.PRODUCT_IMAGES_BUCKET)
    for part in chunks(found["images"]):
        bucket.remove(part)
    for part in chunks([u["id"] for u in users]):
        # ON DELETE CASCADE removes products, conversations, messages and orders.
        sb.table("users").delete().in_("id", part).execute()
    left = collect(patterns)
    print(f"\nDeleted. Remaining test users: {len(left['users'])}, products: {len(left['products'])}")
    return 0 if not left["users"] else 1


if __name__ == "__main__":
    sys.exit(main())
