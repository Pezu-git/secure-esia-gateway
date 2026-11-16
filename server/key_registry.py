"""Выбор активного ключа и первоначальная настройка"""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from server.database import engine
from server.models import StorageKey, StorageSettings
from server.storage_crypto import load_cipher


def get_active_key_version(
    session: Session,
    *,
    lock_selection: bool = False,
) -> str:
    """Возвращает выбранную в БД версию ключа"""
    statement = select(
        StorageSettings.active_key_version
    ).where(StorageSettings.id == 1)

    if lock_selection:
        # Несколько импортов могут читать настройку одновременно.
        # Переключение ключа ждёт завершения этих транзакций.
        statement = statement.with_for_update(read=True)

    version = session.scalar(statement)

    if version is None:
        raise ValueError("Активный ключ хранилища не выбран.")

    return version


def main() -> None:
    """Однократно устанавливает первоначальный активный ключ"""
    with Session(engine) as session:
        settings = session.get(StorageSettings, 1)

        if settings is not None:
            print(
                "Настройки уже существуют. Активный ключ сохранён: "
                f"{settings.active_key_version}"
            )
            return

        initial_version = "storage-v1"

        if session.get(StorageKey, initial_version) is None:
            raise SystemExit(
                "Сначала зарегистрируйте первоначальный ключ: "
                "python -m server.register_storage_key"
            )

        try:
            load_cipher(initial_version)
        except (OSError, ValueError):
            raise SystemExit(
                "Первоначальный ключ недоступен или некорректен."
            ) from None

        statement = (
            insert(StorageSettings)
            .values(
                id=1,
                active_key_version=initial_version,
            )
            .on_conflict_do_nothing(index_elements=["id"])
            .returning(StorageSettings.id)
        )

        inserted_id = session.scalar(statement)
        session.commit()

    if inserted_id is None:
        print("Настройки уже созданы другим процессом.")
    else:
        print("Активный ключ установлен: storage-v1")


if __name__ == "__main__":
    main()