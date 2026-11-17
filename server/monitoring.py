"""Мониторинг ресурсов сервера и показателей хранилища"""

import platform
import time
from datetime import datetime, timedelta, timezone

import psutil
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select, text

from server.auth import DatabaseSession
from server.config import PROJECT_ROOT
from server.models import ExchangeEvent, ServiceClient, SignerProfile
from server.permissions import require_security_admin


router = APIRouter(
    prefix="/monitoring",
    tags=["Мониторинг"],
    dependencies=[Depends(require_security_admin)],
)

# Время работы текущего процесса API, а не всей службы с перезапусками.
WORKER_STARTED_AT = time.monotonic()
CPU_SAMPLE_SECONDS = 0.2


class SystemMetrics(BaseModel):
    """Показатели операционной системы с API"""

    os_name: str
    kernel_release: str
    booted_at: datetime
    system_uptime_seconds: int
    api_worker_uptime_seconds: int

    cpu_percent: float
    cpu_sample_seconds: float

    memory_total_bytes: int
    memory_available_bytes: int
    memory_percent: float

    project_disk_total_bytes: int
    project_disk_free_bytes: int
    project_disk_percent: float


class StorageMetrics(BaseModel):
    """Текущие счётчики хранилища и обмена"""

    profile_count: int
    service_client_count: int
    active_service_client_count: int
    exchange_errors_last_24h: int


class MonitoringResponse(BaseModel):
    """Снимок состояния на момент выполнения запроса"""

    collected_at: datetime
    database_status: str
    system: SystemMetrics
    storage: StorageMetrics


@router.get("", response_model=MonitoringResponse)
def get_monitoring(
    session: DatabaseSession,
) -> MonitoringResponse:
    """Возвращает ресурсы Linux-сервера и показатели приложения."""
    # Проверяем выполнение запроса в текущем соединении с БД.
    session.execute(text("SELECT 1"))

    try:
        cpu_percent = psutil.cpu_percent(
            interval=CPU_SAMPLE_SECONDS,
        )
        memory = psutil.virtual_memory()

        # раздел проекта.
        disk = psutil.disk_usage(str(PROJECT_ROOT))
        boot_timestamp = psutil.boot_time()

    except (OSError, psutil.Error):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Не удалось получить системные показатели.",
        ) from None

    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=24)

    profile_count = session.scalar(
        select(func.count()).select_from(SignerProfile)
    )

    client_count = session.scalar(
        select(func.count()).select_from(ServiceClient)
    )

    active_client_count = session.scalar(
        select(func.count())
        .select_from(ServiceClient)
        .where(ServiceClient.is_active.is_(True))
    )

    exchange_errors = session.scalar(
        select(func.count())
        .select_from(ExchangeEvent)
        .where(
            ExchangeEvent.created_at >= since,
            ExchangeEvent.created_at <= now,
            ExchangeEvent.http_status >= 400,
        )
    )

    return MonitoringResponse(
        collected_at=datetime.now(timezone.utc),
        database_status="available",
        system=SystemMetrics(
            os_name=platform.system(),
            kernel_release=platform.release(),
            booted_at=datetime.fromtimestamp(
                boot_timestamp,
                tz=timezone.utc,
            ),
            system_uptime_seconds=max(
                0,
                int(time.time() - boot_timestamp),
            ),
            api_worker_uptime_seconds=max(
                0,
                int(time.monotonic() - WORKER_STARTED_AT),
            ),
            cpu_percent=cpu_percent,
            cpu_sample_seconds=CPU_SAMPLE_SECONDS,
            memory_total_bytes=memory.total,
            memory_available_bytes=memory.available,
            memory_percent=memory.percent,
            project_disk_total_bytes=disk.total,
            project_disk_free_bytes=disk.free,
            project_disk_percent=disk.percent,
        ),
        storage=StorageMetrics(
            profile_count=profile_count,
            service_client_count=client_count,
            active_service_client_count=active_client_count,
            exchange_errors_last_24h=exchange_errors,
        ),
    )