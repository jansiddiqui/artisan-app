"""Supabase client (service-role key) and small storage/logging helpers."""

import uuid
from functools import lru_cache
from pathlib import PurePath
from typing import Any

from supabase import Client, create_client

from app.config import get_settings

PRODUCT_IMAGES_BUCKET = "product-images"


@lru_cache
def get_supabase() -> Client:
    """Create the Supabase client once and reuse it for the whole process."""
    s = get_settings()
    if not s.SUPABASE_URL or not s.SUPABASE_SERVICE_KEY:
        raise RuntimeError("SUPABASE_URL / SUPABASE_SERVICE_KEY are not set in backend/.env")
    return create_client(s.SUPABASE_URL, s.SUPABASE_SERVICE_KEY)


def upload_image(data: bytes, filename: str, content_type: str) -> str:
    """Upload an image to the 'product-images' bucket and return its public URL.

    A random UUID prefix keeps object names unique even if two artisans
    upload files with the same name.
    """
    ext = PurePath(filename).suffix.lower() or ".jpg"
    path = f"{uuid.uuid4().hex}{ext}"
    bucket = get_supabase().storage.from_(PRODUCT_IMAGES_BUCKET)
    bucket.upload(path, data, file_options={"content-type": content_type})
    return bucket.get_public_url(path)


def log_llm_call(row: dict[str, Any]) -> None:
    """Insert one row into llm_calls. Raises on failure; callers decide how to handle it."""
    get_supabase().table("llm_calls").insert(row).execute()
