"""Supabase client (service-role key) plus small table/storage helpers.

All database access goes through these functions, so tests can replace them
with an in-memory fake.
"""

import logging
import uuid
from functools import lru_cache
from pathlib import PurePath
from typing import Any

import httpx
from supabase import Client, create_client

from app.config import get_settings

logger = logging.getLogger(__name__)

PRODUCT_IMAGES_BUCKET = "product-images"
Row = dict[str, Any]


@lru_cache
def get_supabase() -> Client:
    """Create the Supabase client once and reuse it for the whole process."""
    s = get_settings()
    if not s.SUPABASE_URL or not s.SUPABASE_SERVICE_KEY:
        raise RuntimeError("SUPABASE_URL / SUPABASE_SERVICE_KEY are not set in backend/.env")
    return create_client(s.SUPABASE_URL, s.SUPABASE_SERVICE_KEY)


# ------------------------------------------------------------------ storage


def upload_image(data: bytes, filename: str, content_type: str) -> str:
    """Upload an image to the 'product-images' bucket and return its public URL.

    A random UUID name keeps objects unique even if two artisans upload
    files with the same name.
    """
    ext = PurePath(filename).suffix.lower() or ".jpg"
    path = f"{uuid.uuid4().hex}{ext}"
    bucket = get_supabase().storage.from_(PRODUCT_IMAGES_BUCKET)
    bucket.upload(path, data, file_options={"content-type": content_type})
    return bucket.get_public_url(path)


def download_image(url: str) -> bytes:
    """Fetch an image by its public URL (the bucket is public-read)."""
    resp = httpx.get(url, timeout=30, follow_redirects=True)
    resp.raise_for_status()
    return resp.content


# ------------------------------------------------------------------ tables


# Supabase keeps a pooled HTTP connection that the server sometimes closes while idle;
# the next request then fails with "Server disconnected". Reads and updates are safe to
# repeat, so they get one retry. Inserts are NOT retried (could create duplicates).
_TRANSIENT = (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError, httpx.ConnectError)


def _run(query: Any) -> Any:
    """Execute an idempotent PostgREST query (select/update), retrying once on a dropped connection."""
    try:
        return query.execute()
    except _TRANSIENT:
        return query.execute()


def count_live_llm_calls_since(iso_timestamp: str) -> int:
    """Number of llm_calls rows from real models (model != 'fake') since the timestamp."""
    from postgrest.types import CountMethod

    resp = _run(get_supabase().table("llm_calls").select("id", count=CountMethod.exact, head=True)
                .neq("model", "fake").gte("created_at", iso_timestamp))
    return resp.count or 0


def log_llm_call(row: Row) -> None:
    """Insert one row into llm_calls. Raises on failure; callers decide how to handle it.

    If the database does not have the `provider` column yet (migration
    supabase/migrations/002_provider.sql not run), the row is stored without it."""
    try:
        get_supabase().table("llm_calls").insert(row).execute()
    except Exception as e:
        if "provider" not in row or "provider" not in str(e):
            raise
        logger.warning("llm_calls has no 'provider' column yet: run supabase/migrations/002_provider.sql")
        get_supabase().table("llm_calls").insert({k: v for k, v in row.items() if k != "provider"}).execute()


def insert_user(row: Row) -> Row:
    return get_supabase().table("users").insert(row).execute().data[0]


def get_user(user_id: str) -> Row | None:
    data = _run(get_supabase().table("users").select("*").eq("id", user_id).limit(1)).data
    return data[0] if data else None


def insert_product(row: Row) -> Row:
    return get_supabase().table("products").insert(row).execute().data[0]


def get_product(product_id: str) -> Row | None:
    data = _run(get_supabase().table("products").select("*").eq("id", product_id).limit(1)).data
    return data[0] if data else None


def update_product(product_id: str, fields: Row) -> Row:
    return _run(get_supabase().table("products").update(fields).eq("id", product_id)).data[0]


def list_products(*, status: str | None = None, seller_id: str | None = None) -> list[Row]:
    """Newest first, optionally filtered by status and/or seller."""
    q = get_supabase().table("products").select("*")
    if status:
        q = q.eq("status", status)
    if seller_id:
        q = q.eq("seller_id", seller_id)
    return _run(q.order("created_at", desc=True)).data


# ------------------------------------------------------------ negotiation


def _first(data: list[Row]) -> Row | None:
    return data[0] if data else None


def insert_conversation(row: Row) -> Row:
    return get_supabase().table("conversations").insert(row).execute().data[0]


def get_conversation(conversation_id: str) -> Row | None:
    return _first(_run(get_supabase().table("conversations").select("*")
                       .eq("id", conversation_id).limit(1)).data)


def find_conversation(product_id: str, buyer_id: str) -> Row | None:
    return _first(_run(get_supabase().table("conversations").select("*")
                       .eq("product_id", product_id).eq("buyer_id", buyer_id)
                       .order("created_at").limit(1)).data)


def update_conversation(conversation_id: str, fields: Row) -> Row:
    return _run(get_supabase().table("conversations").update(fields).eq("id", conversation_id)).data[0]


def list_seller_conversations(seller_id: str) -> list[Row]:
    return _run(get_supabase().table("conversations").select("*").eq("seller_id", seller_id)).data


def list_buyer_conversations(buyer_id: str) -> list[Row]:
    return _run(get_supabase().table("conversations").select("*").eq("buyer_id", buyer_id)).data


def insert_message(row: Row) -> Row:
    return get_supabase().table("messages").insert(row).execute().data[0]


def get_message(message_id: str) -> Row | None:
    return _first(_run(get_supabase().table("messages").select("*").eq("id", message_id).limit(1)).data)


def update_message(message_id: str, fields: Row) -> Row:
    return _run(get_supabase().table("messages").update(fields).eq("id", message_id)).data[0]


def list_messages(conversation_id: str) -> list[Row]:
    """Oldest first."""
    return _run(get_supabase().table("messages").select("*").eq("conversation_id", conversation_id)
                .order("created_at")).data


def list_messages_by_status(conversation_ids: list[str], status: str) -> list[Row]:
    if not conversation_ids:
        return []
    return _run(get_supabase().table("messages").select("*").in_("conversation_id", conversation_ids)
                .eq("status", status).order("created_at")).data


def insert_order(row: Row) -> Row:
    return get_supabase().table("orders").insert(row).execute().data[0]
