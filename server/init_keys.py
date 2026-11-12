"""Первоначальное создание ключа защищённого хранилища"""

import os
import secrets
from pathlib import Path

from server.profile_index import OID_INDEX_KEY_PATH
from server.storage_crypto import KEY_PATH


def ensure_key(path: Path) -> None:
    """Создаёт отсутствующий ключ и проверяет формат существующего"""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    try:
        descriptor = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
    except FileExistsError:
        if len(path.read_bytes()) != 32:
            raise ValueError(
                f"Некорректная длина ключа в файле {path.name}."
            )

        print(f"Существующий ключ сохранён: {path.name}")
        return

    with os.fdopen(descriptor, "wb") as key_file:
        key_file.write(secrets.token_bytes(32))
        key_file.flush()
        os.fsync(key_file.fileno())

    print(f"Создан ключ: {path.name}")


def main() -> None:
    """Подготавливает ключ шифрования и ключ поискового индекса."""
    ensure_key(KEY_PATH)
    ensure_key(OID_INDEX_KEY_PATH)


if __name__ == "__main__":
    main()