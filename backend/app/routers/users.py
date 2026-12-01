"""POST /users: MVP onboarding (name + role, no passwords)."""

from fastapi import APIRouter

from app import db
from app.schemas import User, UserCreate

router = APIRouter(tags=["users"])


@router.post("/users", response_model=User, status_code=201)
def create_user(body: UserCreate) -> User:
    return User.model_validate(db.insert_user(body.model_dump()))
