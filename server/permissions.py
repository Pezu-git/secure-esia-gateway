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

def require_audit_access(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Разрешает просмотр журнала адм-ру ИБ и аудитору."""
    if user.role.code not in {"security_admin", "auditor"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет прав на просмотр журнала аудита.",
        )

    return user


def require_profile_import(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Разрешает загрузку профилей администратору ИБ и оператору."""
    if user.role.code not in {"security_admin", "operator"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет прав на загрузку профилей.",
        )

    return user