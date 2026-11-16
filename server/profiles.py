"""Загрузка полных профилей в хранилище"""

import json
from typing import Annotated
from uuid import UUID, uuid4
from datetime import datetime

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from server.auth import DatabaseSession
from server.models import ProfileEvent, SignerProfile, User
from server.permissions import require_profile_import
from server.profile_index import make_oid_index
from server.storage_crypto import (
    decrypt_profile,
    encrypt_profile,
)
from server.key_registry import get_active_key_version


router = APIRouter(prefix="/profiles", tags=["Профили"])

class ProfileSummary(BaseModel):
    """сведения о зашифрованной записи"""

    id: UUID
    key_version: str
    created_at: datetime
    updated_at: datetime


class ProfileImportResponse(BaseModel):
    """Результат загрузки без содержимого профиля и токенов"""

    profile_id: UUID
    created: bool

class ProfileDetailsResponse(BaseModel):
    """Данные профиля для просмотра без токенов ЕСИА."""

    profile_id: UUID
    personInfo: dict
    documentInfo: list[dict]


def validate_profile(data: dict) -> tuple[int, int]:
    """Проверяет структуру, сохраняя дополнительные поля исходного JSON."""
    token_data = data.get("token_data")
    person_info = data.get("personInfo")
    documents = data.get("documentInfo")

    if (
        not isinstance(token_data, dict)
        or not isinstance(person_info, dict)
        or not isinstance(documents, list)
        or any(not isinstance(document, dict) for document in documents)
    ):
        raise ValueError(
            "Ожидаются объекты token_data, personInfo и массив documentInfo."
        )

    oid = token_data.get("oid")
    if type(oid) is not int or oid <= 0:
        raise ValueError("token_data.oid должен быть положительным целым числом.")

    for field in ("token", "refresh_token"):
        value = token_data.get(field)
        if not isinstance(value, str) or not value:
            raise ValueError(f"token_data.{field} должен быть непустой строкой.")

    timestamp = token_data.get("timestamp")
    if not isinstance(timestamp, dict):
        raise ValueError("Отсутствует объект token_data.timestamp.")

    issued_at = timestamp.get("iat")
    expires_at = timestamp.get("exp")
    if (
        type(issued_at) is not int
        or type(expires_at) is not int
        or issued_at <= 0
        or expires_at <= issued_at
    ):
        raise ValueError("Ожидаются целые iat и exp, причём exp должен быть больше iat.")

    # Отклоняем нестандартные JSON-значения NaN и Infinity.
    json.dumps(data, allow_nan=False)

    return oid, issued_at


@router.post("/import", response_model=ProfileImportResponse)
def import_profile(
    data: dict,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_profile_import)],
) -> ProfileImportResponse:
    """Создаёт или обновляет профиль с сохранением внутреннего UUID."""
    try:
        oid, issued_at = validate_profile(data)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from None

    candidate_id = uuid4()

    try:
        # Выбирать версию один раз на всю транзакцию импорта.
        active_version = get_active_key_version(
            session,
            lock_selection=True,
        )

        oid_index = make_oid_index(oid)
        nonce, ciphertext = encrypt_profile(
            candidate_id,
            data,
            key_version=active_version,
        )
    except (OSError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Не удалось использовать ключи хранилища.",
        ) from None

    # Уникальный индекс защищает от дублирования при одновременной загрузке.
    statement = (
        insert(SignerProfile)
        .values(
            id=candidate_id,
            oid_index=oid_index,
            key_version=active_version,
            nonce=nonce,
            ciphertext=ciphertext,
        )
        .on_conflict_do_nothing(index_elements=["oid_index"])
        .returning(SignerProfile.id)
    )
    inserted_id = session.scalar(statement)
    created = inserted_id is not None

    if created:
        profile_id = inserted_id
    else:
        # Обновления одной записи выполняются последовательно.
        profile = session.scalar(
            select(SignerProfile)
            .where(SignerProfile.oid_index == oid_index)
            .with_for_update()
        )
        if profile is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Запись изменилась. Повторите загрузку.",
            )

        try:
            previous = decrypt_profile(
                profile.id,
                profile.nonce,
                profile.ciphertext,
                key_version=profile.key_version,
            )
            previous_iat = previous["token_data"]["timestamp"]["iat"]

            if type(previous_iat) is not int:
                raise ValueError("Некорректное время предыдущей записи.")

            if issued_at < previous_iat:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Загрузка отклонена: в хранилище уже более новый профиль.",
                )

            nonce, ciphertext = encrypt_profile(
                profile.id,
                data,
                key_version=active_version,
            )
        except (OSError, ValueError, InvalidTag, KeyError, TypeError):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Не удалось обработать зашифрованную запись.",
            ) from None

        profile.nonce = nonce
        profile.ciphertext = ciphertext
        profile.key_version = active_version
        profile_id = profile.id

    session.add(
        ProfileEvent(
            actor_id=actor.id,
            profile_id=profile_id,
            action="profile.created" if created else "profile.updated",
        )
    )
    session.commit()

    return ProfileImportResponse(
        profile_id=profile_id,
        created=created,
    )

@router.get(
    "",
    response_model=list[ProfileSummary],
    dependencies=[Depends(require_profile_import)],
)
def list_profiles(
    session: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ProfileSummary]:
    """Возвращает страницу рестра без содержимого профилей"""
    statement = (
        select(
            SignerProfile.id,
            SignerProfile.key_version,
            SignerProfile.created_at,
            SignerProfile.updated_at,
        )
        .order_by(SignerProfile.created_at.desc(), SignerProfile.id.desc())
        .offset(offset)
        .limit(limit)
    )

    return [
        ProfileSummary.model_validate(row)
        for row in session.execute(statement).mappings()
    ]

@router.get(
    "/{profile_id}/details",
    response_model=ProfileDetailsResponse,
)
def get_profile_details(
    profile_id: UUID,
    session: DatabaseSession,
    actor: Annotated[User, Depends(require_profile_import)],
) -> ProfileDetailsResponse:
    """Расшифровывает профиль и фиксирует успешный просмотр."""
    profile = session.get(SignerProfile, profile_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Профиль не найден.",
        )

    try:
        data = decrypt_profile(
            profile.id,
            profile.nonce,
            profile.ciphertext,
            key_version=profile.key_version,
        )

        response = ProfileDetailsResponse(
            profile_id=profile.id,
            personInfo=data["personInfo"],
            documentInfo=data["documentInfo"],
        )
    except (OSError, ValueError, InvalidTag, KeyError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Не удалось прочитать зашифрованный профиль.",
        ) from None

    session.add(
        ProfileEvent(
            actor_id=actor.id,
            profile_id=profile.id,
            action="profile.viewed",
        )
    )
    session.commit()

    return response