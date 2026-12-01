"""Turn messages rows into what a buyer or a seller is allowed to see."""

from typing import Any, Literal

from app.schemas import DraftMeta, DraftOption, MessageView

Viewer = Literal["buyer", "seller"]


def message_view(row: dict[str, Any], viewer: Viewer) -> MessageView | None:
    """None = this viewer must not see the row.

    buyer : own messages (as written) + SENT seller replies in the buyer's language.
    seller: buyer messages translated (+ original) + sent replies + pending drafts
            with their options and policy/guard details. Rejected drafts are hidden.
    """
    sender, status = row["sender"], row["status"]
    base = {k: row[k] for k in ("id", "conversation_id", "sender", "status", "created_at")}

    if sender == "buyer":
        if viewer == "buyer":
            return MessageView(**base, text=row.get("original_text"), lang=row.get("original_lang"))
        return MessageView(
            **base,
            text=row.get("translated_text") or row.get("original_text"),
            lang=row.get("translated_lang") or row.get("original_lang"),
            original_text=row.get("original_text"), original_lang=row.get("original_lang"),
            intent=row.get("intent"), slots=row.get("slots"),
        )

    if status == "rejected":
        return None
    if viewer == "buyer":
        if status != "sent":
            return None
        return MessageView(**base, text=row.get("translated_text"), lang=row.get("translated_lang"))

    meta = row.get("policy_decision")
    return MessageView(
        **base,
        text=row.get("original_text"), lang=row.get("original_lang"),
        intent=row.get("intent"), slots=row.get("slots"),
        draft_options=[DraftOption.model_validate(o) for o in row.get("draft_options") or []]
        if status == "draft_pending" else None,
        policy_decision=DraftMeta.model_validate(meta) if meta else None,
    )
