"""Pydantic request/response models (and LLM output schemas)."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

# ------------------------------------------------------------------ common

Variant = Literal["b0", "b1", "full"]
Role = Literal["seller", "buyer"]
Provenance = Literal["visible", "inferred", "unknown"]
LANGS = ("en", "hi", "pa")


class HealthResponse(BaseModel):
    status: str


# ------------------------------------------------------------------- users


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    role: Role
    preferred_lang: str = Field(default="en", min_length=2, max_length=10)


class User(UserCreate):
    id: UUID
    created_at: datetime


# ------------------------------------------------- LLM outputs: extraction


class Attribute(BaseModel):
    name: str = Field(description="One of: category, product_type, colors, shape, pattern, "
                                  "visible_materials, design_features, possible_uses")
    value: str = Field(description="Short value; use 'unknown' if it cannot be seen")
    provenance: Provenance = Field(
        description="visible = clearly seen in the photo; inferred = a guess; unknown = cannot tell"
    )
    confidence: float = Field(ge=0, le=1)


class AttributeExtraction(BaseModel):
    attributes: list[Attribute]
    questions_for_artisan: list[str] = Field(
        description="Questions about facts the photo cannot show (material, size, technique, region, care)"
    )


# -------------------------------------------------- artisan facts + pricing


class BulkTier(BaseModel):
    min_qty: int = Field(ge=1)
    discount_pct: float = Field(ge=0, le=100)


class PricingFields(BaseModel):
    """Pricing fields shared by ArtisanFacts and product edits."""

    list_price: float = Field(gt=0)
    floor_price: float = Field(ge=0)
    max_discount_pct: float = Field(default=0, ge=0, le=100)
    bulk_tiers: list[BulkTier] = Field(default_factory=list)
    allow_customization: bool = False
    delivery_days: str | None = None

    @model_validator(mode="after")
    def _floor_not_above_list(self) -> "PricingFields":
        if self.floor_price > self.list_price:
            raise ValueError("floor_price must be <= list_price")
        return self


class ArtisanFacts(PricingFields):
    """What the artisan submits after analyze: free-form answers + pricing."""

    artisan_facts: dict[str, str | int | float | bool] = Field(
        default_factory=dict,
        description="Answers keyed by topic, e.g. material, size, technique, region, care",
    )


# ------------------------------------------- LLM outputs: listing + verify


class Listing(BaseModel):
    title: str
    description: str
    specifications: list[str] = Field(default_factory=list, description='e.g. "Material: terracotta"')
    features: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    seo_keywords: list[str] = Field(default_factory=list)
    category: str = ""
    claims: list[str] = Field(
        default_factory=list, description="Every atomic factual claim made in the listing, one per item"
    )


class TranslatedListing(BaseModel):
    """LLM output of the translate node: only the buyer-facing fields (compact output)."""

    title: str
    description: str
    specifications: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    category: str = ""


ClaimSource = Literal["visible_attribute", "artisan_fact", "none"]


class ClaimCheck(BaseModel):
    claim: str
    supported: bool
    source: ClaimSource
    reason: str


class VerifyOutput(BaseModel):
    """Raw verifier output from the LLM."""

    checks: list[ClaimCheck]


class Verification(BaseModel):
    checks: list[ClaimCheck] = Field(default_factory=list)
    unsupported_count: int = 0
    retries_used: int = 0
    removed_sentences: list[str] = Field(default_factory=list)
    # "enforce" (full: regenerate/remove) or "report_only" (b0/b1: text unchanged)
    mode: Literal["enforce", "report_only"] = "enforce"
    variant: Variant = "full"


# ---------------------------------------------------------------- products


class Product(BaseModel):
    id: UUID
    seller_id: UUID
    status: Literal["draft", "published"]
    image_url: str | None = None
    attributes: dict[str, Any] | None = None
    artisan_facts: dict[str, Any] | None = None
    listing: dict[str, Listing] | None = None  # {"en": Listing, "hi": Listing, "pa": Listing}
    verification: Verification | None = None
    list_price: float | None = None
    floor_price: float | None = None
    max_discount_pct: float = 0
    bulk_tiers: list[BulkTier] = Field(default_factory=list)
    allow_customization: bool = False
    delivery_days: str | None = None
    created_at: datetime


class PublicProduct(BaseModel):
    """What buyers see: no floor price, max discount, artisan answers or verifier data."""

    id: UUID
    seller_id: UUID
    status: Literal["draft", "published"]
    image_url: str | None = None
    listing: dict[str, Listing] | None = None
    list_price: float | None = None
    bulk_tiers: list[BulkTier] = Field(default_factory=list)
    allow_customization: bool = False
    delivery_days: str | None = None
    created_at: datetime


class ProductUpdate(BaseModel):
    """Artisan edits. Every field is optional; only the ones sent are changed."""

    listing: dict[Literal["en", "hi", "pa"], Listing] | None = None
    list_price: float | None = Field(default=None, gt=0)
    floor_price: float | None = Field(default=None, ge=0)
    max_discount_pct: float | None = Field(default=None, ge=0, le=100)
    bulk_tiers: list[BulkTier] | None = None
    allow_customization: bool | None = None
    delivery_days: str | None = None


class AnalyzeResponse(BaseModel):
    product_id: UUID
    image_url: str
    variant: Variant
    attributes: list[Attribute]
    questions_for_artisan: list[str]


class GenerateResponse(BaseModel):
    product_id: UUID
    listing: dict[str, Listing]
    verification: Verification


# ===================================================================
# Negotiation (CLAUDE.md section 7)
# ===================================================================

NegVariant = Literal["n0", "n1", "n2"]
Intent = Literal[
    "price_reduction", "bulk_quote", "customization", "delivery_query",
    "availability", "general", "out_of_scope",
]
PRICE_INTENTS: tuple[str, ...] = ("price_reduction", "bulk_quote")


class Slots(BaseModel):
    offered_price: float | None = Field(
        default=None, description="Price PER PIECE the buyer offers, in rupees; null if none"
    )
    qty: int | None = Field(default=None, description="Number of pieces asked for; null if not said")
    color: str | None = Field(default=None, description="Colour the buyer asks for, in English")
    deadline: str | None = Field(default=None, description="Date/deadline the buyer mentions, as written")


class ConversationState(BaseModel):
    """Negotiation memory kept in conversations.state (updated when the artisan approves)."""

    model_config = {"extra": "allow"}

    last_offer: float | None = None
    last_counter: float | None = None
    agreed_qty: int | None = None
    requested_color: str | None = None
    last_intent: str | None = None


# ---- LLM outputs


class BuyerAnalysis(BaseModel):
    """One structured call: detect language + translate for the seller + classify."""

    detected_lang: str = Field(
        description='"en", "hi" (Devanagari), "pa" (Gurmukhi), "hi-Latn" (Hinglish / romanised '
                    'Hindi), "pa-Latn" (romanised Punjabi), or another ISO 639-1 code'
    )
    translated_for_seller: str
    intent: Intent
    slots: Slots


class DraftOption(BaseModel):
    buyer_lang_text: str = Field(description="The reply in the buyer's language")
    seller_lang_text: str = Field(description="The same reply in the seller's language")


class DraftOutput(BaseModel):
    options: list[DraftOption] = Field(min_length=2, max_length=2, description="Exactly 2 reply options")


class N0Output(BuyerAnalysis):
    """n0 baseline: analysis and drafts in a single call."""

    options: list[DraftOption] = Field(min_length=2, max_length=2)


# ---- deterministic pricing + guard

Decision = Literal[
    "can_accept",   # offer >= min_allowed (artisan still approves)
    "counter",      # offer too low: propose counter_price
    "quote",        # price / bulk quote, no offer to judge
    "allowed",      # customization offered
    "not_offered",  # customization not offered
    "delivery_info",
    "ask_artisan",  # policy has no answer (e.g. delivery time not set)
    "info",         # availability / general / out of scope
]


class PolicyDecision(BaseModel):
    decision: Decision
    allowed_amounts: list[float] = Field(description="The ONLY money amounts a reply may mention")
    min_allowed: float
    unit_ask: float
    counter_price: float | None = None
    accepted_price: float | None = None  # the buyer's offer, set only for can_accept
    total: float | None = None
    qty: int = 1
    delivery_days: str | None = None
    # Commitment categories a reply may use (see pricing/guard.py); empty = none.
    commitments_allowed: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class GuardResult(BaseModel):
    ok: bool
    violations: list[str] = Field(default_factory=list)
    amounts_found: list[float] = Field(default_factory=list)


class DraftMeta(BaseModel):
    """Stored in messages.policy_decision for a seller draft."""

    variant: NegVariant
    policy: PolicyDecision
    # tool = agent called pricing_policy; forced = agent skipped it, code ran it;
    # reference = n0 (no tool), computed only so eval can compare variants.
    policy_source: Literal["tool", "forced", "reference"]
    guard: GuardResult
    guard_mode: Literal["enforce", "report_only"]
    regenerated: bool = False
    template_used: bool = False
    tool_calls: list[str] = Field(default_factory=list)
    buyer_message_id: UUID | None = None
    buyer_lang: str = "en"
    seller_lang: str = "en"


# ---- API


class ConversationCreate(BaseModel):
    product_id: UUID
    buyer_id: UUID


class Conversation(BaseModel):
    id: UUID
    product_id: UUID
    buyer_id: UUID
    seller_id: UUID
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class BuyerMessageIn(BaseModel):
    sender: Literal["buyer"] = "buyer"
    text: str = Field(min_length=1, max_length=2000)


class MessageView(BaseModel):
    id: UUID
    conversation_id: UUID
    sender: Literal["buyer", "seller"]
    status: Literal["received", "draft_pending", "sent", "rejected"]
    text: str | None = None          # in the viewer's language
    lang: str | None = None
    original_text: str | None = None  # seller view: what the buyer actually wrote
    original_lang: str | None = None
    intent: str | None = None
    slots: dict[str, Any] | None = None
    draft_options: list[DraftOption] | None = None  # seller view, pending drafts only
    policy_decision: DraftMeta | None = None         # seller view only
    created_at: datetime


class SendMessageResponse(BaseModel):
    """Returned to the BUYER: never includes the draft text or pricing data."""

    buyer_message: MessageView
    draft_id: UUID
    draft_status: str


class ApproveRequest(BaseModel):
    chosen_option: int = Field(ge=0)
    edited_text: str | None = Field(default=None, min_length=1, max_length=2000)


class ApproveResponse(BaseModel):
    message: MessageView
    warnings: list[str] = Field(default_factory=list)
    conversation_state: dict[str, Any]


class PendingDraft(BaseModel):
    product_id: UUID
    draft: MessageView
    buyer_message: MessageView | None = None


class ConversationSummary(BaseModel):
    id: UUID
    product_id: UUID
    buyer_id: UUID
    seller_id: UUID
    created_at: datetime
    role: Literal["buyer", "seller"]          # the requesting user's role in it
    product_title: str | None = None          # English title
    image_url: str | None = None
    other_name: str | None = None             # the other person's name
    last_message: MessageView | None = None   # in the requesting user's view
    pending_drafts: int = 0                   # seller only


class EditCheckRequest(BaseModel):
    edited_text: str = Field(min_length=1, max_length=2000)


class EditCheckResponse(BaseModel):
    warnings: list[str]


class OrderCreate(BaseModel):
    product_id: UUID
    buyer_id: UUID
    qty: int = Field(ge=1)
    unit_price: float = Field(gt=0)


class Order(OrderCreate):
    id: UUID
    status: str
    created_at: datetime
