"""Просмотр реестра ключей шифрования админом"""

import os
import secrets
from datetime import datetime
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Query,HTTPException, status
from pydantic import BaseModel,Field
from sqlalchemy import func, select
from cryptography.exceptions import InvalidTag

from server.auth import DatabaseSession
from server.permissions import require_security_admin
from server.storage_crypto import (
    load_cipher,
    get_key_path,
    decrypt_profile,
    encrypt_profile,

)
from server.models import (
    SignerProfile,
    StorageKey,
    StorageKeyEvent,
    User,
    StorageSettings,
    ProfileEvent,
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

class ProfileReencryptionRequest(BaseModel):
    """Ограничение количества записей в одной транзакции"""
    batch_size: int = Field(
        default=20,
        ge=1,
        le=50,
        strict=True,
    )

class ProfileReencryptionResponse(BaseModel):
    """Результат обработки одного пакета профилей"""
    target_key_version: str
    processed_count: int
    remaining_count: int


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

@router.post(
    "/{key_version}/reencrypt",
    response_model=ProfileReencryptionResponse,
)
def reencrypt_profiles(
    key_version: str,
    request: ProfileReencryptionRequest,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_security_admin)],
) -> ProfileReencryptionResponse:
    """Перешифровывает пакет профилей на текущий активный ключ"""
    try:
        active_version = get_active_key_version(
            session,
            lock_selection=True,
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Активный ключ хранилища не настроен.",
        ) from None

    # Защита от запуска по устаревшему состоянию интерфейса.
    if key_version != active_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Выбранная версия больше не является активной. "
                "Обновите реестр ключей."
            ),
        )

    try:
        load_cipher(active_version)
    except (OSError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Активный ключ недоступен или некорректен.",
        ) from None

    statement = (
        select(SignerProfile)
        .where(SignerProfile.key_version != active_version)
        .order_by(SignerProfile.id)
        .limit(request.batch_size)
        .with_for_update(skip_locked=True)
    )

    profiles = list(session.scalars(statement).all())

    # Сначала готовится весь пакет. Изменения моделей выполняются
    # только после успешной криптографической обработки всех записей.
    prepared_profiles = []

    try:
        for profile in profiles:
            payload = decrypt_profile(
                profile.id,
                profile.nonce,
                profile.ciphertext,
                key_version=profile.key_version,
            )

            nonce, ciphertext = encrypt_profile(
                profile.id,
                payload,
                key_version=active_version,
            )

            prepared_profiles.append(
                (profile, nonce, ciphertext)
            )

    except (OSError, ValueError, InvalidTag, TypeError):
        session.rollback()

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Пакет не сохранён: не удалось обработать один "
                "из профилей. Проверьте исходные ключи "
                "и целостность записей."
            ),
        ) from None

    for profile, nonce, ciphertext in prepared_profiles:
        profile.nonce = nonce
        profile.ciphertext = ciphertext
        profile.key_version = active_version

        session.add(
            ProfileEvent(
                actor_id=actor.id,
                profile_id=profile.id,
                action="profile.reencrypted",
            )
        )

    processed_count = len(prepared_profiles)

    if processed_count:
        session.add(
            StorageKeyEvent(
                key_version=active_version,
                actor_id=actor.id,
                action="key.reencrypted",
            )
        )

    # Применяем изменения внутри текущей транзакции,
    # чтобы подсчёт учитывал обработанный пакет.
    session.flush()

    remaining_count = session.scalar(
        select(func.count())
        .select_from(SignerProfile)
        .where(SignerProfile.key_version != active_version)
    )

    response = ProfileReencryptionResponse(
        target_key_version=active_version,
        processed_count=processed_count,
        remaining_count=remaining_count,
    )

    # Профили и события аудита сохраняются вместе.
    session.commit()

    return response