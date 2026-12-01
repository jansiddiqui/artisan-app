"""Product endpoints: artisan edits, publish, browse."""

from uuid import UUID

from fastapi import APIRouter, HTTPException

from app import db
from app.schemas import Product, ProductUpdate, PublicProduct

router = APIRouter(tags=["products"])


def _get_or_404(product_id: UUID) -> dict:
    product = db.get_product(str(product_id))
    if product is None:
        raise HTTPException(404, "product not found")
    return product


# ---- buyer-facing: never expose floor price / max discount


@router.get("/products", response_model=list[PublicProduct])
def list_published() -> list[PublicProduct]:
    return [PublicProduct.model_validate(p) for p in db.list_products(status="published")]


@router.get("/products/{product_id}", response_model=PublicProduct)
def get_product(product_id: UUID) -> PublicProduct:
    return PublicProduct.model_validate(_get_or_404(product_id))


# ---- seller-facing (MVP: no auth yet, ids act as the "login")


@router.get("/sellers/{seller_id}/products", response_model=list[Product])
def list_seller_products(seller_id: UUID) -> list[Product]:
    """All of a seller's products, drafts included."""
    if db.get_user(str(seller_id)) is None:
        raise HTTPException(404, "seller not found")
    return [Product.model_validate(p) for p in db.list_products(seller_id=str(seller_id))]


@router.get("/sellers/{seller_id}/products/{product_id}", response_model=Product)
def get_seller_product(seller_id: UUID, product_id: UUID) -> Product:
    """Full product (with pricing, artisan answers and verification) for its seller."""
    product = _get_or_404(product_id)
    if product["seller_id"] != str(seller_id):
        raise HTTPException(404, "product not found")
    return Product.model_validate(product)


@router.put("/products/{product_id}", response_model=Product)
def update_product(product_id: UUID, body: ProductUpdate) -> Product:
    product = _get_or_404(product_id)
    changes = body.model_dump(mode="json", exclude_unset=True)

    # Listing edits are merged per language, so editing "en" keeps "hi"/"pa".
    if "listing" in changes:
        if changes["listing"] is None:
            raise HTTPException(422, "listing cannot be null")
        changes["listing"] = {**(product.get("listing") or {}), **changes["listing"]}

    # Re-check the price rule on the merged values.
    list_price = changes.get("list_price", product.get("list_price"))
    floor_price = changes.get("floor_price", product.get("floor_price"))
    if list_price is not None and floor_price is not None and floor_price > list_price:
        raise HTTPException(422, "floor_price must be <= list_price")

    if not changes:
        return Product.model_validate(product)
    return Product.model_validate(db.update_product(str(product_id), changes))


@router.post("/products/{product_id}/publish", response_model=Product)
def publish(product_id: UUID) -> Product:
    product = _get_or_404(product_id)
    if not (product.get("listing") or {}).get("en"):
        raise HTTPException(409, "generate a listing before publishing")
    if product.get("list_price") is None or product.get("floor_price") is None:
        raise HTTPException(409, "set list_price and floor_price before publishing")
    return Product.model_validate(db.update_product(str(product_id), {"status": "published"}))
