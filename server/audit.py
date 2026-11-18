"""Просмотр журнала административных действий."""

from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from fastapi import APIRouter, Depends, Query, HTTPException, status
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
from server.audit_filters import AuditPeriodDependency,build_audit_query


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

MAX_EXPORT_EVENTS = 10_000

AuditJournalKind = Literal[
    "users",
    "profiles",
    "exchange",
    "service_clients",
    "profile_grants",
    "storage_keys",
]


class AuditExportResponse(BaseModel):
    """выгрузка одного журнала за ограниченный период"""

    journal_kind: AuditJournalKind
    start_at: datetime
    end_at: datetime
    exported_at: datetime
    event_count: int
    events: list[dict[str, Any]]


# определённые модели и схемы ответа
EXPORT_JOURNALS = {
    "users": (AuditEvent, AuditEventResponse),
    "profiles": (ProfileEvent, ProfileEventResponse),
    "exchange": (ExchangeEvent, ExchangeEventResponse),
    "service_clients": (
        ServiceClientEvent,
        ServiceClientEventResponse,
    ),
    "profile_grants": (
        ProfileGrantEvent,
        ProfileGrantEventResponse,
    ),
    "storage_keys": (
        StorageKeyEvent,
        StorageKeyEventResponse,
    ),
}

@router.get("", response_model=list[AuditEventResponse])
def list_audit_events(
    session: DatabaseSession,
    period: AuditPeriodDependency,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AuditEvent]:
    """Возвращает действия с пользователями за выбранный период"""
    statement = build_audit_query(
        AuditEvent, period, offset, limit
    )
    return list(session.scalars(statement).all())


@router.get(
    "/profiles",
    response_model=list[ProfileEventResponse],
)
def list_profile_events(
    session: DatabaseSession,
    period: AuditPeriodDependency,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ProfileEvent]:
    """Возвращает операции с профилями за выбранный период."""
    statement = build_audit_query(
        ProfileEvent, period, offset, limit
    )
    return list(session.scalars(statement).all())


@router.get(
    "/exchange",
    response_model=list[ExchangeEventResponse],
)
def list_exchange_events(
    session: DatabaseSession,
    period: AuditPeriodDependency,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ExchangeEvent]:
    """Возвращает обращения сервисных клиентов за выбранный период"""
    statement = build_audit_query(
        ExchangeEvent, period, offset, limit
    )
    return list(session.scalars(statement).all())


@router.get(
    "/service-clients",
    response_model=list[ServiceClientEventResponse],
)
def list_service_client_events(
    session: DatabaseSession,
    period: AuditPeriodDependency,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ServiceClientEvent]:
    """Возвращает управление клиентами за выбранный период"""
    statement = build_audit_query(
        ServiceClientEvent, period, offset, limit
    )
    return list(session.scalars(statement).all())


@router.get(
    "/profile-grants",
    response_model=list[ProfileGrantEventResponse],
)
def list_profile_grant_events(
    session: DatabaseSession,
    period: AuditPeriodDependency,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ProfileGrantEvent]:
    """Возвращает изменения разрешений за выбранный период"""
    statement = build_audit_query(
        ProfileGrantEvent, period, offset, limit
    )
    return list(session.scalars(statement).all())


@router.get(
    "/storage-keys",
    response_model=list[StorageKeyEventResponse],
)
def list_storage_key_events(
    session: DatabaseSession,
    period: AuditPeriodDependency,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[StorageKeyEvent]:
    """Возвращает операции с ключами за выбранный период"""
    statement = build_audit_query(
        StorageKeyEvent, period, offset, limit
    )
    return list(session.scalars(statement).all())


@router.get(
    "/export",
    response_model=AuditExportResponse,
)
def export_audit_events(
    session: DatabaseSession,
    period: AuditPeriodDependency,
    journal_kind: Annotated[
        AuditJournalKind,
        Query(description="Вид выгружаемого журнала."),
    ],
) -> AuditExportResponse:
    """Возвращает все события периода в пределах допустимого объёма."""
    if period.start_at is None or period.end_at is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Для полной выгрузки укажите обе границы периода: "
                "start_at и end_at."
            ),
        )

    event_model, event_schema = EXPORT_JOURNALS[journal_kind]

    # Дополнительная запись позволяет обнаружить превышение лимита
    # без отдельного запроса подсчёта.
    statement = build_audit_query(
        event_model,
        period,
        offset=0,
        limit=MAX_EXPORT_EVENTS + 1,
    )

    events = list(session.scalars(statement).all())

    if len(events) > MAX_EXPORT_EVENTS:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=(
                f"В периоде больше {MAX_EXPORT_EVENTS} событий. "
                "Уменьшите период и повторите выгрузку."
            ),
        )

    serialized_events = [
        event_schema.model_validate(event).model_dump(mode="json")
        for event in events
    ]

    return AuditExportResponse(
        journal_kind=journal_kind,
        start_at=period.start_at,
        end_at=period.end_at,
        exported_at=datetime.now(timezone.utc),
        event_count=len(serialized_events),
        events=serialized_events,
    )