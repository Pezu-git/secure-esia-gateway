"""Проверка API-ключей сервисных клентов"""

import hashlib
import secrets
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from server.auth import DatabaseSession
from server.models import ServiceClient


api_key_header = APIKeyHeader(
    name="X-API-Key",
    scheme_name="ServiceAPIKey",
    auto_error=False,
)


def get_service_client(
    api_key: Annotated[str | None, Depends(api_key_header)],
    session: DatabaseSession,
) -> ServiceClient:
    """Проверяет ключ и активность сервисного клиента"""
    error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Неверный API-ключ или клиент отключён.",
    )

    if not api_key or len(api_key) > 200:
        raise error

    identifier, separator, secret = api_key.partition(".")
    if not separator or not secret:
        raise error

    try:
        client_id = UUID(identifier)
    except ValueError:
        raise error from None

    client = session.get(
        ServiceClient,
        client_id,
        with_for_update=True,
    )
    if client is None or not client.is_active:
        raise error

    supplied_hash = hashlib.sha256(
        api_key.encode("utf-8")
    ).hexdigest()

    if not secrets.compare_digest(supplied_hash, client.key_hash):
        raise error

    return client