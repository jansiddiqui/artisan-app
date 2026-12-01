"""API routers.

To add a router in a later phase:
  1. create app/routers/<name>.py with `router = APIRouter(prefix=..., tags=[...])`
  2. import it below and append it to ALL_ROUTERS.
main.py includes every router in ALL_ROUTERS.
"""

from fastapi import APIRouter

ALL_ROUTERS: list[APIRouter] = []
