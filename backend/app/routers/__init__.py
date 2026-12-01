"""API routers.

To add a router:
  1. create app/routers/<name>.py with `router = APIRouter(...)`
  2. import it below and append it to ALL_ROUTERS.
main.py includes every router in ALL_ROUTERS.
"""

from fastapi import APIRouter

from app.routers import catalog, conversations, messages, orders, products, users

ALL_ROUTERS: list[APIRouter] = [
    users.router, catalog.router, products.router,
    conversations.router, conversations.user_router, messages.router, orders.router,
]
