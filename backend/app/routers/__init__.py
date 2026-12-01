"""API routers.

To add a router in a later phase:
  1. create app/routers/<name>.py with `router = APIRouter(...)`
  2. import it below and append it to ALL_ROUTERS.
main.py includes every router in ALL_ROUTERS.
"""

from fastapi import APIRouter

from app.routers import catalog, products, users

ALL_ROUTERS: list[APIRouter] = [users.router, catalog.router, products.router]
