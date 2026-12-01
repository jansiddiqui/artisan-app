"""POST /orders: mock order (no payment). Status is always 'placed'."""

from fastapi import APIRouter, HTTPException

from app import db
from app.schemas import Order, OrderCreate

router = APIRouter(tags=["orders"])


@router.post("/orders", response_model=Order, status_code=201)
def place_order(body: OrderCreate) -> Order:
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
    if product.get("floor_price") is not None and body.unit_price < product["floor_price"]:
        raise HTTPException(422, "unit_price is below the artisan's minimum price")
    return Order.model_validate(db.insert_order({**body.model_dump(mode="json"), "status": "placed"}))
