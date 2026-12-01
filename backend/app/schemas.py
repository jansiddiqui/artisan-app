"""Pydantic request/response models. Later phases add their models here."""

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
