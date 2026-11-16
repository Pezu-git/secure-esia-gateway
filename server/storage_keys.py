"""Просмотр реестра ключей шифрования админом"""

import os
import secrets
from datetime import datetime
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Query,HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from server.auth import DatabaseSession
from server.permissions import require_security_admin
from server.storage_crypto import (
    load_cipher,
    get_key_path
)
from server.models import (
    SignerProfile,
    StorageKey,
    StorageKeyEvent,
    User,
    StorageSettings
)
from server.key_registry import get_active_key_version


router = APIRouter(
    prefix="/storage-keys",
    tags=["Ключи хранилища"],
    dependencies=[Depends(require_security_admin)],
)

KeyFileStatus = Literal[
    "available",
    "missing",
    "invalid",
    "unreadable",
]


class StorageKeyResponse(BaseModel):
    """Мета ключа без его содержимого"""

    version: str
    created_by_id: int | None
    registered_at: datetime
    used_for_new_profiles: bool
    profile_count: int
    file_status: KeyFileStatus

class StorageKeyActivationResponse(BaseModel):
    """Результат выбора ключа для последующих записей"""
    active_key_version: str
    changed: bool


def check_key_file(version: str) -> KeyFileStatus:
    """Проверяет доступность и формат ключа без выдачи содержимого."""
    try:
        load_cipher(version)
    except FileNotFoundError:
        return "missing"
    except ValueError:
        return "invalid"
    except OSError:
        return "unreadable"

    return "available"

def create_key_file(first_number: int) -> str:
    """Создаёт новый файл ключа, не заменяя существующие файлы"""
    # Ограниченное число попыток, если имеются незарегистрированные файлы.
    last_number = min(first_number + 99, 999_999)

    for number in range(first_number, last_number + 1):
        version = f"storage-v{number}"
        path = get_key_path(version)

        path.parent.mkdir(
            parents=True,
            exist_ok=True,
            mode=0o700,
        )

        try:
            descriptor = os.open(
                path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            # незарегистрированный файл нельзя перезаписывать.
            continue

        with os.fdopen(descriptor, "wb") as key_file:
            key_file.write(secrets.token_bytes(32))
            key_file.flush()
            os.fsync(key_file.fileno())

        # На Linux дополнительно сохраняется изменение каталога.
        directory_descriptor = os.open(
            path.parent,
            os.O_RDONLY | os.O_DIRECTORY,
        )
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)

        return version

    raise ValueError(
        "Не удалось подобрать свободную версию ключа."
    )

@router.get("", response_model=list[StorageKeyResponse])
def list_storage_keys(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[StorageKeyResponse]:
    """Возвращает версии ключей и кол-во использующих их профилей"""
    try:
        active_version = get_active_key_version(session)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Активный ключ хранилища не настроен.",
        ) from None
    profile_counts = (
        select(
            SignerProfile.key_version.label("version"),
            func.count(SignerProfile.id).label("profile_count"),
        )
        .group_by(SignerProfile.key_version)
        .subquery()
    )

    statement = (
        select(
            StorageKey,
            func.coalesce(
                profile_counts.c.profile_count,
                0,
            ).label("profile_count"),
        )
        .outerjoin(
            profile_counts,
            StorageKey.version == profile_counts.c.version,
        )
        .order_by(
            StorageKey.registered_at.desc(),
            StorageKey.version,
        )
        .offset(offset)
        .limit(limit)
    )

    result = []

    for key, profile_count in session.execute(statement):
        result.append(
            StorageKeyResponse(
                version=key.version,
                created_by_id=key.created_by_id,
                registered_at=key.registered_at,
                used_for_new_profiles=key.version == active_version,
                profile_count=profile_count,
                file_status=check_key_file(key.version),
            )
        )

    return result

@router.post(
    "",
    response_model=StorageKeyResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_storage_key(
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)],
) -> StorageKeyResponse:
    """Создаёт новую версию ключа без переключения шифрования."""
    # Первоначальная запись используется для последовательного
    # выполнения запросов создания ключей.
    registry_anchor = session.scalar(
        select(StorageKey)
        .where(StorageKey.version == "storage-v1")
        .with_for_update()
    )

    if registry_anchor is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Реестр ключей не инициализирован. "
                "Выполните первоначальную регистрацию storage-v1."
            ),
        )

    versions = session.scalars(
        select(StorageKey.version)
    ).all()

    try:
        numbers = []

        for version in versions:
            # Перед извлечением номера проверяем формат версии.
            get_key_path(version)
            numbers.append(int(version.removeprefix("storage-v")))

        next_number = max(numbers) + 1

        if next_number > 999_999:
            raise ValueError("Достигнут предел номеров версий.")

        version = create_key_file(next_number)

    except (OSError, ValueError):
        session.rollback()

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Не удалось создать файл нового ключа. "
                "Проверьте каталог ключей и состояние реестра."
            ),
        ) from None

    key = StorageKey(
        version=version,
        created_by_id=actor.id,
    )
    session.add(key)

    # Сначала создаём запись ключа для внешнего ключа события
    session.flush()

    session.add(
        StorageKeyEvent(
            key_version=version,
            actor_id=actor.id,
            action="key.created",
        )
    )

    # Метаданные ключа и событие сохраняются одной транзакцией
    session.commit()
    session.refresh(key)

    return StorageKeyResponse(
        version=key.version,
        created_by_id=key.created_by_id,
        registered_at=key.registered_at,
        used_for_new_profiles=False,
        profile_count=0,
        file_status=check_key_file(key.version),
    )

@router.post(
    "/{key_version}/activate",
    response_model=StorageKeyActivationResponse,
)
def activate_storage_key(
    key_version: str,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)],
) -> StorageKeyActivationResponse:
    """Выбирает ключ для новых и обновляемых профилей"""
    settings = session.scalar(
        select(StorageSettings)
        .where(StorageSettings.id == 1)
        .with_for_update()
    )

    if settings is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Настройки хранилища не инициализированы.",
        )

    key = session.get(StorageKey, key_version)

    if key is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Версия ключа не зарегистрирована.",
        )

    try:
        load_cipher(key.version)
    except (OSError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Выбранный ключ недоступен или имеет "
                "некорректный формат."
            ),
        ) from None

    changed = settings.active_key_version != key.version

    if changed:
        settings.active_key_version = key.version

        session.add(
            StorageKeyEvent(
                key_version=key.version,
                actor_id=actor.id,
                action="key.activated",
            )
        )

    session.commit()

    return StorageKeyActivationResponse(
        active_key_version=key.version,
        changed=changed,
    )