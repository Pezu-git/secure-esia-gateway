"""Регистрация сервисных клиентов администратором ИБ"""

import hashlib
import secrets
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from server.auth import DatabaseSession
from server.models import ServiceClient, User
from server.permissions import require_security_admin


router = APIRouter(
    prefix="/service-clients",
    tags=["Сервисные клиенты"],
    dependencies=[Depends(require_security_admin)],
)


class ServiceClientCreate(BaseModel):
    """Название клиента и разрешённые разделы профиля."""

    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    allowed_sections: list[
        Literal["personInfo", "documentInfo"]
    ] = Field(min_length=1, max_length=2)


class ServiceClientResponse(BaseModel):
    """Метаданные клиента для административного интерфейса."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    allowed_sections: list[str]
    is_active: bool
    created_by_id: int
    created_at: datetime


class ServiceClientCreated(ServiceClientResponse):
    """Результат регистрации с однократно выдаваемым ключом."""

    api_key: str = Field(repr=False)


@router.post(
    "",
    response_model=ServiceClientCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_service_client(
    data: ServiceClientCreate,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)],
) -> ServiceClientCreated:
    """Регистрирует клиента и выдаёт его API-ключ."""
    client_id = uuid4()
    api_key = f"{client_id}.{secrets.token_urlsafe(32)}"

    client = ServiceClient(
        id=client_id,
        name=data.name.strip(),
        key_hash=hashlib.sha256(api_key.encode("utf-8")).hexdigest(),
        allowed_sections=sorted(set(data.allowed_sections)),
        created_by_id=actor.id,
    )
    session.add(client)

    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()

        if getattr(error.orig, "sqlstate", None) == "23505":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Клиент с такими уникальными данными уже существует.",
            ) from None

        raise

    session.refresh(client)

    return ServiceClientCreated(
        id=client.id,
        name=client.name,
        allowed_sections=client.allowed_sections,
        is_active=client.is_active,
        created_by_id=client.created_by_id,
        created_at=client.created_at,
        api_key=api_key,
    )


@router.get("", response_model=list[ServiceClientResponse])
def list_service_clients(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ServiceClient]:
    """Возвращает страницу зарегистрированных клиентов."""
    statement = (
        select(ServiceClient)
        .order_by(ServiceClient.created_at.desc(), ServiceClient.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(statement).all())