"""Catalog endpoints: photo -> draft product -> grounded listing."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from app import db
from app.catalog import graph
from app.config import get_settings
from app.limits import ai_rate_limit
from app.schemas import (
    AnalyzeResponse,
    ArtisanFacts,
    Attribute,
    GenerateResponse,
    Listing,
    Variant,
    Verification,
)

router = APIRouter(prefix="/catalog", tags=["catalog"])

# Phone cameras produce JPEG; PNG/WebP for screenshots and gallery images.
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


@router.post("/analyze", response_model=AnalyzeResponse, status_code=201,
             dependencies=[Depends(ai_rate_limit)])
def analyze(
    image: UploadFile = File(..., description="Product photo (JPEG, PNG or WebP, max 8 MB)"),
    seller_id: UUID = Form(...),
    variant: Variant = Query("full"),
) -> AnalyzeResponse:
    seller = db.get_user(str(seller_id))
    if seller is None:
        raise HTTPException(404, "seller not found")
    if seller["role"] != "seller":
        raise HTTPException(422, "user is not a seller")
    if (image.content_type or "").lower() not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(422, "upload must be a JPEG, PNG or WebP image")
    max_mb = get_settings().MAX_UPLOAD_MB
    max_bytes = int(max_mb * 1024 * 1024)
    data = image.file.read(max_bytes + 1)  # never read more than the limit + 1 byte
    if not data:
        raise HTTPException(422, "image file is empty")
    if len(data) > max_bytes:
        raise HTTPException(413, f"image is larger than {max_mb:g} MB")

    try:
        product = graph.run_analyze(data, str(seller_id), variant)
    except ValueError as e:  # not a readable image
        raise HTTPException(422, str(e)) from e

    stored = product["attributes"]
    return AnalyzeResponse(
        product_id=product["id"],
        image_url=product["image_url"],
        variant=variant,
        attributes=[Attribute.model_validate(a) for a in stored["attributes"]],
        questions_for_artisan=stored["questions_for_artisan"],
    )


@router.post("/{product_id}/generate", response_model=GenerateResponse,
             dependencies=[Depends(ai_rate_limit)])
def generate(
    product_id: UUID, facts: ArtisanFacts, variant: Variant = Query("full")
) -> GenerateResponse:
    product = db.get_product(str(product_id))
    if product is None:
        raise HTTPException(404, "product not found")
    if product["status"] == "published":
        raise HTTPException(409, "product is already published; edit it with PUT /products/{id}")
    analyzed_with = (product.get("attributes") or {}).get("variant")
    if analyzed_with == "b0" and variant != "b0":
        raise HTTPException(
            409, "product was analyzed with variant b0 (no attributes); analyze again with b1 or full"
        )

    updated = graph.run_generate(product, facts, variant)
    return GenerateResponse(
        product_id=updated["id"],
        listing={k: Listing.model_validate(v) for k, v in updated["listing"].items()},
        verification=Verification.model_validate(updated["verification"]),
    )
