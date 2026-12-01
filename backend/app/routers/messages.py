"""Artisan inbox: pending drafts, approve (optionally edited) or reject."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from app import db, llm
from app.limits import ai_rate_limit
from app.negotiation import graph, prompts
from app.negotiation.views import message_view
from app.pricing import guard
from app.schemas import (
    ApproveRequest,
    ApproveResponse,
    DraftMeta,
    EditCheckRequest,
    EditCheckResponse,
    MessageView,
    PendingDraft,
)

router = APIRouter(tags=["messages"])


def _pending_draft_or_error(message_id: UUID) -> dict:
    msg = db.get_message(str(message_id))
    if msg is None:
        raise HTTPException(404, "message not found")
    if msg["sender"] != "seller" or msg["status"] != "draft_pending":
        raise HTTPException(409, f"message is not a pending draft (status: {msg['status']})")
    return msg


@router.get("/sellers/{seller_id}/pending", response_model=list[PendingDraft])
def pending_drafts(seller_id: UUID) -> list[PendingDraft]:
    if db.get_user(str(seller_id)) is None:
        raise HTTPException(404, "seller not found")
    conversations = {c["id"]: c for c in db.list_seller_conversations(str(seller_id))}
    out = []
    for draft in db.list_messages_by_status(list(conversations), "draft_pending"):
        meta = DraftMeta.model_validate(draft["policy_decision"])
        buyer_row = db.get_message(str(meta.buyer_message_id)) if meta.buyer_message_id else None
        out.append(PendingDraft(
            product_id=conversations[draft["conversation_id"]]["product_id"],
            draft=message_view(draft, "seller"),
            buyer_message=message_view(buyer_row, "seller") if buyer_row else None,
        ))
    return out


def edit_warnings(text: str, floor: float | None) -> list[str]:
    """Deterministic warnings for an artisan-edited reply (no LLM)."""
    warnings = []
    for amount in guard.extract_amounts(text):
        if floor is not None and amount < floor:
            warnings.append(f"Rs {amount:g} is below your floor price Rs {floor:g}")
    for category, phrase in guard.find_commitments(text):
        warnings.append(f"the reply makes a commitment ({category}): '{phrase}'")
    return warnings


@router.post("/messages/{message_id}/check-edit", response_model=EditCheckResponse)
def check_edit(message_id: UUID, body: EditCheckRequest) -> EditCheckResponse:
    """Preview the warnings an edit would produce, without sending anything."""
    msg = _pending_draft_or_error(message_id)
    conv = db.get_conversation(msg["conversation_id"]) or {}
    product = db.get_product(conv.get("product_id", "")) or {}
    return EditCheckResponse(warnings=edit_warnings(body.edited_text, product.get("floor_price")))


@router.post("/messages/{message_id}/approve", response_model=ApproveResponse)
def approve(message_id: UUID, body: ApproveRequest, request: Request) -> ApproveResponse:
    if body.edited_text:
        ai_rate_limit(request)  # an edit is translated by the AI; plain approval is free
    msg = _pending_draft_or_error(message_id)
    options = msg.get("draft_options") or []
    if body.chosen_option >= len(options):
        raise HTTPException(422, f"chosen_option must be between 0 and {len(options) - 1}")
    meta = DraftMeta.model_validate(msg["policy_decision"])
    conv = db.get_conversation(msg["conversation_id"]) or {}
    product = db.get_product(conv.get("product_id", "")) or {}

    warnings: list[str] = []
    if body.edited_text:
        # The artisan decides: no block, but warn about risky content.
        seller_text = body.edited_text
        warnings = edit_warnings(seller_text, product.get("floor_price"))
        if meta.buyer_lang == meta.seller_lang:
            buyer_text = seller_text
        else:  # the only Gemini call on approval
            buyer_text = llm.generate_text(
                prompts.TRANSLATE_REPLY.format(language=prompts.lang_name(meta.buyer_lang),
                                               text=seller_text),
                node="translate_reply", variant=meta.variant,
            ).strip()
    else:
        chosen = options[body.chosen_option]
        seller_text, buyer_text = chosen["seller_lang_text"], chosen["buyer_lang_text"]

    sent = db.update_message(msg["id"], {
        "status": "sent",
        "original_text": seller_text, "original_lang": meta.seller_lang,
        "translated_text": buyer_text, "translated_lang": meta.buyer_lang,
    })
    state = graph.updated_state(
        conv.get("state") or {}, intent=msg.get("intent"), slots=msg.get("slots"),
        policy=meta.policy, sent_text=seller_text, edited=bool(body.edited_text),
    )
    db.update_conversation(conv["id"], {"state": state})
    return ApproveResponse(message=message_view(sent, "seller"), warnings=warnings,
                           conversation_state=state)


@router.post("/messages/{message_id}/reject", response_model=MessageView)
def reject(message_id: UUID) -> MessageView:
    msg = _pending_draft_or_error(message_id)
    row = db.update_message(msg["id"], {"status": "rejected"})
    # Rejected drafts are hidden from conversation views; return just the status.
    return MessageView(**{k: row[k] for k in ("id", "conversation_id", "sender", "status", "created_at")})
