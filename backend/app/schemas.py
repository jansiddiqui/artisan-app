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
