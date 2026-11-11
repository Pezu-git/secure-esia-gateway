"""Просмотр пользователей администратором ИБ"""

from typing import Annotated
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from server.auth import DatabaseSession
from server.models import User
from server.permissions import require_security_admin

router = APIRouter(
    prefix="/users",
    tags=["Пользователи"],
    dependencies=[Depends(require_security_admin)],
)


class UserResponse(BaseModel):
    """Сведения о пользователе для административного интерфейс"""

    id: int
    username: str
    full_name: str
    role: str
    is_active: bool


@router.get("", response_model=list[UserResponse])
def list_users(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[UserResponse]:
    """Возвращает страницу пользователей с их ролями"""
    statement = (
        select(User)
        .options(selectinload(User.role))
        .order_by(User.id)
        .offset(offset)
        .limit(limit)
    )
    users = session.scalars(statement).all()

    return [
        UserResponse(
            id=user.id,
            username=user.username,
            full_name=user.full_name,
            role=user.role.code,
            is_active=user.is_active,
        )
        for user in users
    ]