"""Просмотр реестра ключей шифрования админом"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from server.auth import DatabaseSession
from server.models import SignerProfile, StorageKey
from server.permissions import require_security_admin
from server.storage_crypto import KEY_VERSION, load_cipher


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


@router.get("", response_model=list[StorageKeyResponse])
def list_storage_keys(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[StorageKeyResponse]:
    """Возвращает версии ключей и кол-во использующих их профилей"""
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
                used_for_new_profiles=key.version == KEY_VERSION,
                profile_count=profile_count,
                file_status=check_key_file(key.version),
            )
        )

    return result