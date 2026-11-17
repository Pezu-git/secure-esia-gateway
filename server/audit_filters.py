"""Общие параметры периода и построение запросов по журналам"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, Query, status
from pydantic import AwareDatetime
from sqlalchemy import Select, select


@dataclass(frozen=True)
class AuditPeriod:
    """Границы периода, UTC"""

    start_at: datetime | None
    end_at: datetime | None


def get_audit_period(
    start_at: Annotated[
        AwareDatetime | None,
        Query(description="Начало включительно, с часовым поясом."),
    ] = None,
    end_at: Annotated[
        AwareDatetime | None,
        Query(description="Конец не включается, с часовым поясом."),
    ] = None,
) -> AuditPeriod:
    """Проверяет период и нормализует его границы"""
    start = (
        start_at.astimezone(timezone.utc)
        if start_at is not None
        else None
    )
    end = (
        end_at.astimezone(timezone.utc)
        if end_at is not None
        else None
    )

    if start is not None and end is not None and start >= end:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Начало периода должно быть раньше конца.",
        )

    return AuditPeriod(
        start_at=start,
        end_at=end,
    )


AuditPeriodDependency = Annotated[
    AuditPeriod,
    Depends(get_audit_period),
]


def build_audit_query(
    event_model: type,
    period: AuditPeriod,
    offset: int,
    limit: int,
) -> Select:
    """Применяет период до сортировки и ограничения страницы"""
    statement = select(event_model)

    if period.start_at is not None:
        statement = statement.where(
            event_model.created_at >= period.start_at
        )

    if period.end_at is not None:
        statement = statement.where(
            event_model.created_at < period.end_at
        )

    return (
        statement
        .order_by(
            event_model.created_at.desc(),
            event_model.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )