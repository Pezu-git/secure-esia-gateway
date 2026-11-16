"""Просмотр журнала административных действий."""

from datetime import datetime
from typing import Annotated
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from uuid import UUID

from server.models import (
    AuditEvent,
    ProfileEvent,
    ExchangeEvent,
    ServiceClientEvent,
    ProfileGrantEvent,
    StorageKeyEvent
)

from server.auth import DatabaseSession
from server.permissions import require_audit_access


router = APIRouter(
    prefix="/audit",
    tags=["Аудит"],
    dependencies=[Depends(require_audit_access)],
)


class AuditEventResponse(BaseModel):
    """Событие для отображения в журнале."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: int
    target_user_id: int
    action: str
    created_at: datetime

class ProfileEventResponse(BaseModel):
    """Событие работы с профилем подписанта."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: int
    profile_id: UUID
    action: str
    created_at: datetime

class ExchangeEventResponse(BaseModel):
    """Результат обращения сервисного клиента к профилю"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: UUID
    profile_id: UUID
    requested_sections: list[str]
    result: str
    http_status: int
    created_at: datetime

class ServiceClientEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: UUID
    actor_id: int
    action: str
    created_at: datetime

class ProfileGrantEventResponse(BaseModel):
    """Событие изменения доступа клиента к профилю"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: UUID
    profile_id: UUID
    actor_id: int
    action: str
    created_at: datetime

class StorageKeyEventResponse(BaseModel):
    """Событие управления ключом без секретного содержимого"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    key_version: str
    actor_id: int
    action: str
    created_at: datetime

@router.get("", response_model=list[AuditEventResponse])
def list_audit_events(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AuditEvent]:
    """Возвращает страницу событий, начиная с последних."""
    statement = (
        select(AuditEvent)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(statement).all())

@router.get(
    "/profiles",
    response_model=list[ProfileEventResponse],
)
def list_profile_events(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ProfileEvent]:
    """Возвращает страницу событий загрузки и просмотра профилей."""
    statement = (
        select(ProfileEvent)
        .order_by(ProfileEvent.created_at.desc(), ProfileEvent.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(statement).all())


@router.get(
    "/exchange",
    response_model=list[ExchangeEventResponse],
)
def list_exchange_events(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ExchangeEvent]:
    """Возвращает страницу журнала обмена с сервисными клиентами"""
    statement = (
        select(ExchangeEvent)
        .order_by(ExchangeEvent.created_at.desc(), ExchangeEvent.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.scalars(statement).all())


@router.get(
    "/service-clients",
    response_model=list[ServiceClientEventResponse],
)
def list_service_client_events(
    session: DatabaseSession,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
):
    statement = (
        select(ServiceClientEvent)
        .order_by(
            ServiceClientEvent.created_at.desc(),
            ServiceClientEvent.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )

    return session.scalars(statement).all()


@router.get(
    "/profile-grants",
    response_model=list[ProfileGrantEventResponse],
)
def list_profile_grant_events(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ProfileGrantEvent]:
    """Возвращает историю изменений доступа к профилям"""
    statement = (
        select(ProfileGrantEvent)
        .order_by(
            ProfileGrantEvent.created_at.desc(),
            ProfileGrantEvent.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )

    return list(session.scalars(statement).all())

@router.get(
    "/storage-keys",
    response_model=list[StorageKeyEventResponse],
)
def list_storage_key_events(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[StorageKeyEvent]:
    """Возвращает историю административных операций с ключами"""
    statement = (
        select(StorageKeyEvent)
        .order_by(
            StorageKeyEvent.created_at.desc(),
            StorageKeyEvent.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )

    return list(session.scalars(statement).all())