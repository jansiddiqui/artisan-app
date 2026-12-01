"""Conversations: start a chat, post a buyer message (runs the negotiation graph), read messages."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app import db
from app.limits import ai_rate_limit
from app.negotiation import graph
from app.negotiation.views import Viewer, message_view
from app.schemas import (
    BuyerMessageIn,
    Conversation,
    ConversationCreate,
    ConversationSummary,
    MessageView,
    NegVariant,
    SendMessageResponse,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _conversation_or_404(conversation_id: UUID) -> dict:
    conv = db.get_conversation(str(conversation_id))
    if conv is None:
        raise HTTPException(404, "conversation not found")
    return conv


@router.post("", response_model=Conversation, status_code=201)
def start_conversation(body: ConversationCreate, response: Response) -> Conversation:
    """Creates a conversation, or returns the existing one (200) for the same buyer + product."""
    product = db.get_product(str(body.product_id))
    if product is None:
        raise HTTPException(404, "product not found")
    if product["status"] != "published":
        raise HTTPException(409, "product is not published")
    buyer = db.get_user(str(body.buyer_id))
    if buyer is None:
        raise HTTPException(404, "buyer not found")
    if buyer["role"] != "buyer":
        raise HTTPException(422, "user is not a buyer")

    existing = db.find_conversation(str(body.product_id), str(body.buyer_id))
    if existing is not None:
        response.status_code = 200
        return Conversation.model_validate(existing)
    return Conversation.model_validate(db.insert_conversation({
        "product_id": str(body.product_id), "buyer_id": str(body.buyer_id),
        "seller_id": product["seller_id"], "state": {},
    }))


@router.post("/{conversation_id}/messages", response_model=SendMessageResponse, status_code=201,
             dependencies=[Depends(ai_rate_limit)])
def post_buyer_message(
    conversation_id: UUID, body: BuyerMessageIn, variant: NegVariant = Query("n2")
) -> SendMessageResponse:
    conv = _conversation_or_404(conversation_id)
    product = db.get_product(conv["product_id"])
    if product is None:
        raise HTTPException(404, "product not found")
    seller = db.get_user(conv["seller_id"]) or {}

    # Saved first, so the message is kept even if Gemini fails (-> 502).
    buyer_msg = db.insert_message({
        "conversation_id": conv["id"], "sender": "buyer", "status": "received",
        "original_text": body.text,
    })
    result = graph.run_negotiation(
        conversation=conv, product=product, buyer_message=buyer_msg, text=body.text,
        seller_lang=seller.get("preferred_lang") or "en", variant=variant,
    )
    return SendMessageResponse(
        buyer_message=message_view(result["buyer_message"], "buyer"),
        draft_id=result["draft"]["id"],
        draft_status=result["draft"]["status"],
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageView])
def get_messages(conversation_id: UUID, viewer: Viewer = Query(...)) -> list[MessageView]:
    _conversation_or_404(conversation_id)
    views = (message_view(row, viewer) for row in db.list_messages(str(conversation_id)))
    return [v for v in views if v is not None]


# ---- conversation list for the chat tabs (no prefix)

user_router = APIRouter(tags=["conversations"])


@user_router.get("/users/{user_id}/conversations", response_model=list[ConversationSummary])
def list_user_conversations(user_id: UUID) -> list[ConversationSummary]:
    """A buyer's or seller's conversations, newest activity first, in their own view."""
    user = db.get_user(str(user_id))
    if user is None:
        raise HTTPException(404, "user not found")
    role = user["role"]
    convs = (db.list_seller_conversations(str(user_id)) if role == "seller"
             else db.list_buyer_conversations(str(user_id)))
    out = []
    for c in convs:
        product = db.get_product(c["product_id"]) or {}
        other = db.get_user(c["buyer_id"] if role == "seller" else c["seller_id"]) or {}
        rows = db.list_messages(c["id"])
        views = [v for v in (message_view(r, role) for r in rows) if v is not None]
        last = next((v for v in reversed(views) if v.status != "draft_pending"), None)
        out.append(ConversationSummary(
            **{k: c[k] for k in ("id", "product_id", "buyer_id", "seller_id", "created_at")},
            role=role,
            product_title=((product.get("listing") or {}).get("en") or {}).get("title"),
            image_url=product.get("image_url"),
            other_name=other.get("name"),
            last_message=last,
            pending_drafts=sum(r["status"] == "draft_pending" for r in rows) if role == "seller" else 0,
        ))
    out.sort(key=lambda s: s.last_message.created_at if s.last_message else s.created_at, reverse=True)
    return out
