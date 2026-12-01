"""Supabase client (service-role key) plus small table/storage helpers.

All database access goes through these functions, so tests can replace them
with an in-memory fake.
"""

import uuid
from functools import lru_cache
from pathlib import PurePath
from typing import Any

import httpx
from supabase import Client, create_client

from app.config import get_settings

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


def log_llm_call(row: Row) -> None:
    """Insert one row into llm_calls. Raises on failure; callers decide how to handle it."""
    get_supabase().table("llm_calls").insert(row).execute()


def insert_user(row: Row) -> Row:
    return get_supabase().table("users").insert(row).execute().data[0]


def get_user(user_id: str) -> Row | None:
    data = get_supabase().table("users").select("*").eq("id", user_id).limit(1).execute().data
    return data[0] if data else None


def insert_product(row: Row) -> Row:
    return get_supabase().table("products").insert(row).execute().data[0]


def get_product(product_id: str) -> Row | None:
    data = get_supabase().table("products").select("*").eq("id", product_id).limit(1).execute().data
    return data[0] if data else None


def update_product(product_id: str, fields: Row) -> Row:
    return get_supabase().table("products").update(fields).eq("id", product_id).execute().data[0]


def list_products(*, status: str | None = None, seller_id: str | None = None) -> list[Row]:
    """Newest first, optionally filtered by status and/or seller."""
    q = get_supabase().table("products").select("*")
    if status:
        q = q.eq("status", status)
    if seller_id:
        q = q.eq("seller_id", seller_id)
    return q.order("created_at", desc=True).execute().data
