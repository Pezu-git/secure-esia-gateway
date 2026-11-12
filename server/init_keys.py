"""Первоначальное создание ключа защищённого хранилища"""

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from server.storage_crypto import KEY_PATH, load_cipher


def main() -> None:
    """Создаёт ключ при его отсутствии и проверяет существующий."""
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    try:
        descriptor = os.open(
            KEY_PATH,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
    except FileExistsError:
        load_cipher()
        print("Ключ уже существует и прошёл проверку формата.")
        return

    with os.fdopen(descriptor, "wb") as key_file:
        key_file.write(AESGCM.generate_key(bit_length=256))
        key_file.flush()
        os.fsync(key_file.fileno())

    print(f"Создан ключ хранилища: {KEY_PATH}")


if __name__ == "__main__":
    main()