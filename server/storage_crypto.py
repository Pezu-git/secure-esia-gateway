"""Шифрование профилей с поддержкой версий серверных ключей"""

import json
import re
import secrets
from pathlib import Path
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from server.config import PROJECT_ROOT


# Пока новые записи с этим ключом
KEY_VERSION = "storage-v1"

KEYS_DIR = PROJECT_ROOT / "runtime" / "keys"

# Сохраняем совместимость с первоначальным созданием ключей
KEY_PATH = KEYS_DIR / f"{KEY_VERSION}.key"

KEY_VERSION_PATTERN = re.compile(r"storage-v[1-9][0-9]{0,5}")


def get_key_path(key_version: str) -> Path:
    """Проверяет обозначение версии и определяет путь к ключу"""
    if (
        not isinstance(key_version, str)
        or KEY_VERSION_PATTERN.fullmatch(key_version) is None
    ):
        raise ValueError("Некорректное обозначение версии ключа.")

    # Проверенный формат исключает передачу произвольного пути
    return KEYS_DIR / f"{key_version}.key"


def load_cipher(key_version: str = KEY_VERSION) -> AESGCM:
    """Загружает существующий ключ выбранной версии"""
    path = get_key_path(key_version)

    try:
        key = path.read_bytes()
    except FileNotFoundError:
        # При чтении ключ не создаём: новый ключ не восстановит старые данные.
        raise FileNotFoundError(
            f"Ключ версии {key_version} отсутствует."
        ) from None

    if len(key) != 32:
        raise ValueError("Ключ AES-256 должен содержать 32 байта.")

    return AESGCM(key)


def encrypt_profile(
    profile_id: UUID,
    data: dict,
    key_version: str = KEY_VERSION,
) -> tuple[bytes, bytes]:
    """Шифрует JSON-профиль ключом указанной версии"""
    cipher = load_cipher(key_version)

    plaintext = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
    ).encode("utf-8")

    nonce = secrets.token_bytes(12)

    # Связываем шифротекст с UUID профиля и версией ключа.
    associated_data = (
        f"profile:{profile_id}:{key_version}".encode("utf-8")
    )

    ciphertext = cipher.encrypt(
        nonce,
        plaintext,
        associated_data,
    )

    return nonce, ciphertext


def decrypt_profile(
    profile_id: UUID,
    nonce: bytes,
    ciphertext: bytes,
    key_version: str = KEY_VERSION,
) -> dict:
    """Проверяет целостность и расшифровывает профиль нужной версией"""
    cipher = load_cipher(key_version)

    associated_data = (
        f"profile:{profile_id}:{key_version}".encode("utf-8")
    )

    plaintext = cipher.decrypt(
        nonce,
        ciphertext,
        associated_data,
    )

    data = json.loads(plaintext)

    if not isinstance(data, dict):
        raise ValueError(
            "Расшифрованный профиль должен быть JSON-объектом."
        )

    return data