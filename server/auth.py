"""Вход пользователей и проверка токенов доступа."""

from datetime import datetime, timedelta, timezone
from typing import Annotated
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from server.config import settings
from server.database import get_session
from server.models import User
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
    """Проверяет токен и загружает актуальную запись пользователя"""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            options={"require": ["sub", "iat", "exp"]},
        )
        user_id = int(payload["sub"])
    except (InvalidTokenError, ValueError, TypeError):
        raise authentication_error() from None

    user = session.get(User, user_id)
    if user is None or not user.is_active:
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