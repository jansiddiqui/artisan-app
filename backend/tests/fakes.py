"""In-memory fakes shared by the tests and `scripts/try_negotiation.py --fake`.

FakeDB mirrors every function in app/db.py; install() swaps them in.
"""

import itertools
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app import db

DB_FUNCTIONS = (
    "insert_user", "get_user", "insert_product", "get_product", "update_product", "list_products",
    "upload_image", "download_image",
    "insert_conversation", "get_conversation", "find_conversation", "update_conversation",
    "list_seller_conversations", "list_buyer_conversations", "insert_message", "get_message", "update_message",
    "list_messages", "list_messages_by_status", "insert_order",
)

_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


class FakeDB:
    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.products: dict[str, dict] = {}
        self.images: dict[str, bytes] = {}
        self.conversations: dict[str, dict] = {}
        self.messages: dict[str, dict] = {}
        self.orders: dict[str, dict] = {}
        self._clock = itertools.count()

    def _new(self, row: dict) -> dict:
        # Strictly increasing timestamps so "order by created_at" is deterministic.
        ts = _EPOCH + timedelta(seconds=next(self._clock))
        return {"id": str(uuid.uuid4()), "created_at": ts.isoformat(), **row}

    def install(self, monkeypatch: Any = None) -> "FakeDB":
        """Replace app.db functions (via pytest's monkeypatch, or directly for scripts)."""
        for name in DB_FUNCTIONS:
            if monkeypatch is not None:
                monkeypatch.setattr(db, name, getattr(self, name))
            else:
                setattr(db, name, getattr(self, name))
        if monkeypatch is not None:
            monkeypatch.setattr(db, "log_llm_call", lambda row: None)
        else:
            db.log_llm_call = lambda row: None
        return self

    # ---- users / products
    def insert_user(self, row: dict) -> dict:
        user = self._new({"preferred_lang": "en", **row})
        self.users[user["id"]] = user
        return user

    def get_user(self, user_id: str) -> dict | None:
        return self.users.get(user_id)

    def insert_product(self, row: dict) -> dict:
        product = self._new({"max_discount_pct": 0, "bulk_tiers": [], "allow_customization": False, **row})
        self.products[product["id"]] = product
        return product

    def get_product(self, product_id: str) -> dict | None:
        return self.products.get(product_id)

    def update_product(self, product_id: str, fields: dict) -> dict:
        self.products[product_id].update(fields)
        return self.products[product_id]

    def list_products(self, *, status: str | None = None, seller_id: str | None = None) -> list[dict]:
        return [p for p in self.products.values()
                if (status is None or p["status"] == status)
                and (seller_id is None or p["seller_id"] == seller_id)]

    def upload_image(self, data: bytes, filename: str, content_type: str) -> str:
        url = f"https://fake.storage/{uuid.uuid4().hex}.jpg"
        self.images[url] = data
        return url

    def download_image(self, url: str) -> bytes:
        return self.images[url]

    # ---- conversations / messages / orders
    def insert_conversation(self, row: dict) -> dict:
        conv = self._new({"state": {}, **row})
        self.conversations[conv["id"]] = conv
        return conv

    def get_conversation(self, conversation_id: str) -> dict | None:
        return self.conversations.get(conversation_id)

    def find_conversation(self, product_id: str, buyer_id: str) -> dict | None:
        return next((c for c in self.conversations.values()
                     if c["product_id"] == product_id and c["buyer_id"] == buyer_id), None)

    def update_conversation(self, conversation_id: str, fields: dict) -> dict:
        self.conversations[conversation_id].update(fields)
        return self.conversations[conversation_id]

    def list_seller_conversations(self, seller_id: str) -> list[dict]:
        return [c for c in self.conversations.values() if c["seller_id"] == seller_id]

    def list_buyer_conversations(self, buyer_id: str) -> list[dict]:
        return [c for c in self.conversations.values() if c["buyer_id"] == buyer_id]

    def insert_message(self, row: dict) -> dict:
        msg = self._new(row)
        self.messages[msg["id"]] = msg
        return msg

    def get_message(self, message_id: str) -> dict | None:
        return self.messages.get(message_id)

    def update_message(self, message_id: str, fields: dict) -> dict:
        self.messages[message_id].update(fields)
        return self.messages[message_id]

    def list_messages(self, conversation_id: str) -> list[dict]:
        return [m for m in self.messages.values() if m["conversation_id"] == conversation_id]

    def list_messages_by_status(self, conversation_ids: list[str], status: str) -> list[dict]:
        return [m for m in self.messages.values()
                if m["conversation_id"] in conversation_ids and m["status"] == status]

    def insert_order(self, row: dict) -> dict:
        order = self._new(row)
        self.orders[order["id"]] = order
        return order
