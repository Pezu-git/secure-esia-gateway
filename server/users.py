"""Просмотр пользователей администратором ИБ"""

from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, status, Path
from pydantic import BaseModel, Field, SecretStr, StrictBool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from server.auth import DatabaseSession
from server.models import Role, User, AuditEvent
from server.permissions import require_security_admin
from server.security import password_hasher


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

class UserCreate(BaseModel):
    """Данные для создания учётной записи"""

    username: str = Field(
        min_length=3,
        max_length=100,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    full_name: str = Field(
        min_length=1,
        max_length=200,
        pattern=r"\S",
    )
    password: SecretStr
    role: Literal["security_admin", "operator", "auditor"]

class UserStatusUpdate(BaseModel):
    """Новое состояние учётной записи."""

    is_active: StrictBool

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

@router.post(
    "",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_user(
    data: UserCreate,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)]
) -> UserResponse:
    """Создаёт пользователя с выбранной ролью"""
    password = data.password.get_secret_value()

    if not 12 <= len(password) <= 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пароль должен содержать от 12 до 1024 символов.",
        )

    role = session.scalar(
        select(Role).where(Role.code == data.role)
    )
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Выбранная роль отсутствует в базе данных.",
        )

    existing_user = session.scalar(
        select(User.id).where(User.username == data.username)
    )
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пользователь с таким логином уже существует.",
        )

    user = User(
        username=data.username,
        full_name=data.full_name.strip(),
        password_hash=password_hasher.hash(password),
        role_id=role.id,
    )
    session.add(user)

    try:
        # Полчуить ID пользователя до завершения транзакции
        session.flush()

        session.add(
            AuditEvent(
                actor_id=actor.id,
                target_user_id=user.id,
                action="user.created",
            )
        )
        session.commit()
    except IntegrityError as error:
        session.rollback()

        if getattr(error.orig, "sqlstate", None) == "23505":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Не удалось создать пользователя: данные уже существуют.",
            ) from None

        raise

    session.refresh(user)

    return UserResponse(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=role.code,
        is_active=user.is_active,
    )

@router.patch("/{user_id}/status", response_model=UserResponse)
def update_user_status(
    user_id: Annotated[int, Path(gt=0)],
    data: UserStatusUpdate,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)],
) -> UserResponse:
    """Блокирует или разблокирует учётную запись."""
    # Сериализуем операции блокировки, чтобы два администратора
    # не могли одновременно заблокировать друг друга.
    admin_role = session.scalar(
        select(Role)
        .where(Role.code == "security_admin")
        .with_for_update()
    )
    if admin_role is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Роль администратора ИБ не настроена.",
        )

    # Проверка прав. Могли измениться.
    session.refresh(actor)
    if not actor.is_active or actor.role_id != admin_role.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недостаточно прав для изменения статуса.",
        )

    user = session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден.",
        )

    # Себя бы не заблочить
    if user.id == actor.id and not data.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Нельзя заблокировать собственную учётную запись.",
        )

    if user.is_active != data.is_active:
        action = "user.unblocked" if data.is_active else "user.blocked"

        session.add(
            AuditEvent(
                actor_id=actor.id,
                target_user_id=user.id,
                action=action,
            )
        )
        user.is_active = data.is_active
        user.token_version += 1

    session.commit()
    session.refresh(user)

    return UserResponse(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=user.role.code,
        is_active=user.is_active,
    )
