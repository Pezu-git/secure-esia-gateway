"""Вход пользователей и проверка токенов доступа."""

from datetime import datetime, timedelta, timezone
from typing import Annotated
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel, SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session
from server.config import settings
from server.database import get_session
from server.models import User, AuditEvent
from server.security import password_hasher

router = APIRouter(prefix="/auth", tags=["Авторизация"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login")

DatabaseSession = Annotated[Session, Depends(get_session)]

# Позволяет выполнять проверку хеша даже при неизвестном логине.
DUMMY_HASH = password_hasher.hash("dummy-password-for-timing-check")

class TokenResponse(BaseModel):
    """Токен для последующих запросов к API."""

    access_token: str
    token_type: str = "bearer"

class CurrentUserResponse(BaseModel):
    """Сведения для отображения на клиенте"""

    id: int
    username: str
    full_name: str
    role: str

class PasswordChangeRequest(BaseModel):
    """Пароли для смены без отображения значений в repr"""

    current_password: SecretStr
    new_password: SecretStr
    new_password_confirm: SecretStr

class PasswordChangeResponse(BaseModel):
    """Подтверждение смены с необходимостью повторного входа"""

    detail: str
    reauthentication_required: bool = True


def authentication_error() -> HTTPException:
    """Возвращает единый ответ при ошибке проверки учётных данных."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Неверные учётные данные или срок входа истёк.",
        headers={"WWW-Authenticate": "Bearer"},
    )

@router.post("/login", response_model=TokenResponse)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: DatabaseSession,
) -> TokenResponse:
    """Проверяет пароль и выдаёт токен активному пользователю."""
    user = session.scalar(
        select(User).where(User.username == form.username)
    )

    stored_hash = user.password_hash if user is not None else DUMMY_HASH
    password_valid = password_hasher.verify(form.password, stored_hash)

    if user is None or not password_valid or not user.is_active:
        raise authentication_error()

    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "iat": now,
        "exp": now + timedelta(minutes=30),
        "ver": user.token_version,
    }
    token = jwt.encode(
        payload,
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    return TokenResponse(access_token=token)


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    session: DatabaseSession,
) -> User:
    """Проверяет подпись, срок действия и версию токена"""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            options={
                "require": ["sub", "iat", "exp", "ver"],
            },
        )

        user_id = int(payload["sub"])
        token_version = payload["ver"]

        if (
            user_id <= 0
            or type(token_version) is not int
            or token_version < 0
        ):
            raise authentication_error()

    except (InvalidTokenError, ValueError, TypeError, KeyError):
        raise authentication_error() from None

    user = session.get(User, user_id)

    if (
        user is None
        or not user.is_active
        or user.token_version != token_version
    ):
        raise authentication_error()

    return user

@router.get("/me", response_model=CurrentUserResponse)
def get_me(
    user: Annotated[User, Depends(get_current_user)],
) -> CurrentUserResponse:
    """Возвращает профиль и текущую роль вошедшего пользователя."""
    return CurrentUserResponse(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=user.role.code,
    )

@router.post(
    "/change-password",
    response_model=PasswordChangeResponse,
)
def change_password(
    data: PasswordChangeRequest,
    session: DatabaseSession,
    actor: Annotated[User, Depends(get_current_user)],
) -> PasswordChangeResponse:
    """Меняет собственный пароль и отзывает старые токены"""
    current_password = data.current_password.get_secret_value()
    new_password = data.new_password.get_secret_value()
    confirmation = data.new_password_confirm.get_secret_value()

    if not 1 <= len(current_password) <= 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Некорректная длина текущего пароля.",
        )

    if not 12 <= len(new_password) <= 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Новый пароль должен содержать от 12 до 1024 символов.",
        )

    if new_password != confirmation:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Новый пароль и подтверждение не совпадают.",
        )

    # Запоминаем версию, с которой запрос прошёл авторизацию.
    authenticated_version = actor.token_version

    # Последовательная обработка смены пароля и изменения статуса
    # одного пользователя. Обновляем также объект из identity map.
    user = session.scalar(
        select(User)
        .where(User.id == actor.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if (
        user is None
        or not user.is_active
        or user.token_version != authenticated_version
    ):
        raise authentication_error()

    if not password_hasher.verify(
        current_password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Текущий пароль указан неверно.",
        )

    if new_password == current_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Новый пароль должен отличаться от текущего.",
        )

    user.password_hash = password_hasher.hash(new_password)
    user.token_version += 1

    session.add(
        AuditEvent(
            actor_id=user.id,
            target_user_id=user.id,
            action="user.password_changed",
        )
    )

    # Пароль, версия токенов и событие сохраняются вместе.
    session.commit()

    return PasswordChangeResponse(
        detail="Пароль изменён. Войдите заново.",
    )