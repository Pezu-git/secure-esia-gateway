"""Регистрация сервисных клиентов администратором ИБ"""

import hashlib
import secrets
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert

from server.auth import DatabaseSession
from server.models import (
    ServiceClient,
    User,
    ProfileGrant,
    SignerProfile,
    ServiceClientEvent,
    ProfileGrantEvent
)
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

class ProfileGrantUpdate(BaseModel):
    """Желаемое состояние доступа к профилю."""

    is_active: StrictBool


class ProfileGrantResponse(BaseModel):
    """Текущее разрешение клиента на профиль."""

    model_config = ConfigDict(from_attributes=True)

    client_id: UUID
    profile_id: UUID
    is_active: bool
    granted_by_id: int
    created_at: datetime
    updated_at: datetime

class ServiceClientStatusUpdate(BaseModel):
    """Желаемое состояние сервисного клиента"""

    is_active: StrictBool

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
        session.flush()
        session.add(
            ServiceClientEvent(
                client_id=client.id,
                actor_id=actor.id,
                action="client.created",
            )
        )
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
    """Возвращает страницу зарегистрированных клиентов"""
    statement = (
        select(ServiceClient)
        .order_by(ServiceClient.created_at.desc(), ServiceClient.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(statement).all())

@router.put(
    "/{client_id}/profiles/{profile_id}",
    response_model=ProfileGrantResponse,
)
def set_profile_grant(
    client_id: UUID,
    profile_id: UUID,
    data: ProfileGrantUpdate,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)],
) -> ProfileGrant:
    """Устанавливает состояние доступа клиента к профилю"""
    if session.get(ServiceClient, client_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Сервисный клиент не найден.",
        )

    if session.get(SignerProfile, profile_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Профиль не найден.",
        )

    statement = (
        insert(ProfileGrant)
        .values(
            client_id=client_id,
            profile_id=profile_id,
            is_active=data.is_active,
            granted_by_id=actor.id,
        )
        .on_conflict_do_update(
            index_elements=["client_id", "profile_id"],
            set_={
                "is_active": data.is_active,
                "granted_by_id": actor.id,
                "updated_at": func.now(),
            },
            # Повтор той же команды сохраняет сведения о предыдущем изменении.
            where=ProfileGrant.is_active.is_distinct_from(data.is_active),
        )
        .returning(ProfileGrant.client_id)
    )

    changed_client_id = session.execute(statement).scalar_one_or_none()

    if changed_client_id is not None:
        session.add(
            ProfileGrantEvent(
                client_id=client_id,
                profile_id=profile_id,
                actor_id=actor.id,
                action=(
                    "grant.allowed"
                    if data.is_active
                    else "grant.denied"
                ),
            )
        )

    session.commit()

    return session.get(ProfileGrant, (client_id, profile_id))

@router.get(
    "/{client_id}/profiles",
    response_model=list[ProfileGrantResponse],
)
def list_profile_grants(
    client_id: UUID,
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ProfileGrant]:
    """Возвращает активные и отозванные разрешения клиента"""
    if session.get(ServiceClient, client_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Сервисный клиент не найден.",
        )

    statement = (
        select(ProfileGrant)
        .where(ProfileGrant.client_id == client_id)
        .order_by(
            ProfileGrant.created_at.desc(),
            ProfileGrant.profile_id,
        )
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(statement).all())

@router.patch(
    "/{client_id}/status",
    response_model=ServiceClientResponse,
)
def update_service_client_status(
    client_id: UUID,
    data: ServiceClientStatusUpdate,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)],
) -> ServiceClient:
    """Отключает или включает сервисного клиента."""
    client = session.get(
        ServiceClient,
        client_id,
        with_for_update=True,
    )
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Сервисный клиент не найден.",
        )

    if client.is_active != data.is_active:
        client.is_active = data.is_active
        session.add(
            ServiceClientEvent(
                client_id=client.id,
                actor_id=actor.id,
                action=(
                    "client.enabled"
                    if data.is_active
                    else "client.disabled"
                ),
            )
        )

    session.commit()
    session.refresh(client)
    return client

@router.post(
    "/{client_id}/rotate-key",
    response_model=ServiceClientCreated,
)
def rotate_service_client_key(
    client_id: UUID,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)],
) -> ServiceClientCreated:
    """Заменяет API-ключ и однократно возвращает новое значение."""
    client = session.get(
        ServiceClient,
        client_id,
        with_for_update=True,
    )
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Сервисный клиент не найден.",
        )

    api_key = f"{client.id}.{secrets.token_urlsafe(32)}"
    client.key_hash = hashlib.sha256(
        api_key.encode("utf-8")
    ).hexdigest()

    session.add(
        ServiceClientEvent(
            client_id=client.id,
            actor_id=actor.id,
            action="client.key_rotated",
        )
    )
    session.commit()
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