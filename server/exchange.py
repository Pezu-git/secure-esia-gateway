"""Выдача разрешённых разделов профиля сервисным клиентам"""

from typing import Annotated, Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from server.auth import DatabaseSession
from server.models import (
    ExchangeEvent,
    ProfileGrant,
    ServiceClient,
    SignerProfile,
)
from server.service_auth import get_service_client
from server.storage_crypto import KEY_VERSION, decrypt_profile


router = APIRouter(prefix="/exchange", tags=["Обмен данными"])


class ProfileReadRequest(BaseModel):
    """Разделы, необходимые клиенту для операции"""

    sections: list[
        Literal["personInfo", "documentInfo"]
    ] = Field(min_length=1, max_length=2)


class ProfileReadResponse(BaseModel):
    """Разрешённые данные выбранного профиля"""

    profile_id: UUID
    data: dict


def record_exchange(
    session: Session,
    client_id: UUID,
    profile_id: UUID,
    sections: list[str],
    result: str,
    http_status: int,
) -> None:
    """Сохраняет результат обработанного обращения"""
    session.add(
        ExchangeEvent(
            client_id=client_id,
            profile_id=profile_id,
            requested_sections=sections,
            result=result,
            http_status=http_status,
        )
    )
    session.commit()


@router.post(
    "/profiles/{profile_id}/read",
    response_model=ProfileReadResponse,
)
def read_profile(
    profile_id: UUID,
    request: ProfileReadRequest,
    session: DatabaseSession,
    client: Annotated[ServiceClient, Depends(get_service_client)],
) -> ProfileReadResponse:
    """Проверяет разрешения и выдаёт запрошенные разделы"""
    sections = sorted(set(request.sections))

    grant = session.get(
        ProfileGrant,
        (client.id, profile_id),
        with_for_update=True,
    )
    if grant is None or not grant.is_active:
        record_exchange(
            session, client.id, profile_id, sections,
            "profile_access_denied", 403,
        )
        raise HTTPException(
            status_code=403,
            detail="Клиенту не предоставлен доступ к этому профилю.",
        )

    if not set(sections).issubset(set(client.allowed_sections)):
        record_exchange(
            session, client.id, profile_id, sections,
            "section_access_denied", 403,
        )
        raise HTTPException(
            status_code=403,
            detail="Запрошены разделы вне разрешённого набора.",
        )

    profile = session.get(SignerProfile, profile_id)
    if profile is None:
        record_exchange(
            session, client.id, profile_id, sections,
            "profile_missing", 404,
        )
        raise HTTPException(
            status_code=404,
            detail="Профиль не найден.",
        )

    try:
        if profile.key_version != KEY_VERSION:
            raise ValueError("Неподдерживаемая версия ключа.")

        payload = decrypt_profile(
            profile.id,
            profile.nonce,
            profile.ciphertext,
        )
        selected_data = {
            section: payload[section]
            for section in sections
        }
    except (OSError, ValueError, InvalidTag, KeyError, TypeError):
        record_exchange(
            session, client.id, profile_id, sections,
            "storage_error", 503,
        )
        raise HTTPException(
            status_code=503,
            detail="Не удалось получить данные из хранилища.",
        ) from None

    record_exchange(
        session, client.id, profile_id, sections,
        "success", 200,
    )

    return ProfileReadResponse(
        profile_id=profile_id,
        data=selected_data,
    )