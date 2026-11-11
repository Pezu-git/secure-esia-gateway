"""Проверки прав пользователей АПИ"""

from typing import Annotated
from fastapi import Depends, HTTPException, status
from server.auth import get_current_user

from server.models import User


def require_security_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Разрешает действие только администратору ИБ"""
    if user.role.code != "security_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Действие доступно только администратору ИБ.",
        )

    return user