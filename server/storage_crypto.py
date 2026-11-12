"""Шифрование профилей"""

import json
import secrets
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from server.config import PROJECT_ROOT


KEY_VERSION = "storage-v1"
KEY_PATH = PROJECT_ROOT / "runtime" / "keys" / f"{KEY_VERSION}.key"


def load_cipher() -> AESGCM:
    """Загружает ключ текущей версии из локального файла"""
    try:
        key = KEY_PATH.read_bytes()
    except FileNotFoundError:
        raise FileNotFoundError(
            "Ключ хранилища отсутствует. Выполните python -m server.init_keys."
        ) from None

    if len(key) != 32:
        raise ValueError("Ключ AES-256 должен содержать 32 байта.")

    return AESGCM(key)


def encrypt_profile(
    profile_id: UUID,
    data: dict,
) -> tuple[bytes, bytes]:
    """Возвращает nonce и зашифрованный JSON-профиль"""
    plaintext = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")

    nonce = secrets.token_bytes(12)
    associated_data = f"profile:{profile_id}:{KEY_VERSION}".encode("utf-8")

    ciphertext = load_cipher().encrypt(
        nonce,
        plaintext,
        associated_data,
    )
    return nonce, ciphertext


def decrypt_profile(
    profile_id: UUID,
    nonce: bytes,
    ciphertext: bytes,
) -> dict:
    """Проверяет целостность и возвращает расшифрованный профиль."""
    associated_data = f"profile:{profile_id}:{KEY_VERSION}".encode("utf-8")

    plaintext = load_cipher().decrypt(
        nonce,
        ciphertext,
        associated_data,
    )
    data = json.loads(plaintext)

    if not isinstance(data, dict):
        raise ValueError("Расшифрованный профиль должен быть JSON-объектом.")

    return data