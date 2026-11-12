"""Поиск профилей по идентификатору ЕСИА"""

import hashlib
import hmac

from server.config import PROJECT_ROOT


OID_INDEX_KEY_PATH = PROJECT_ROOT / "runtime" / "keys" / "oid-index-v1.key"

def make_oid_index(oid: int) -> bytes:
    """Вычисляет поисковый индекс для OID тестовой ЕСИА"""
    if type(oid) is not int or oid <= 0:
        raise ValueError("OID должен быть положительным целым числом.")

    try:
        key = OID_INDEX_KEY_PATH.read_bytes()
    except FileNotFoundError:
        raise FileNotFoundError(
            "Ключ поиска отсутствует. Выполните python -m server.init_keys."
        ) from None

    if len(key) != 32:
        raise ValueError("Ключ поиска должен содержать 32 байта.")

    # Префикс задаёт область идентификаторов тестовой ЕСИА.
    message = f"esia-test:{oid}".encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).digest()