"""Первоначальная регистрация существующего ключа"""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from server.database import engine
from server.models import SignerProfile, StorageKey
from server.storage_crypto import KEY_VERSION, load_cipher


def main() -> None:
    """Регистрирует первоначальный ключ без изменения его содержимог."""
    try:
        load_cipher(KEY_VERSION)
    except (OSError, ValueError):
        raise SystemExit(
            "Регистрация отменена: существующий ключ недоступен "
            "или имеет некорректный формат. Проверьте ключи хранилища."
        ) from None

    with Session(engine) as session:
        # При неожиданной версии записей требуется отдельная проверка.
        other_versions = session.scalars(
            select(SignerProfile.key_version)
            .where(SignerProfile.key_version != KEY_VERSION)
            .distinct()
        ).all()

        if other_versions:
            raise SystemExit(
                "Регистрация отменена: обнаружены профили других версий. "
                "Сначала проверьте состав ключей и записей."
            )

        statement = (
            insert(StorageKey)
            .values(version=KEY_VERSION, created_by_id=None)
            .on_conflict_do_nothing(
                index_elements=["version"],
            )
            .returning(StorageKey.version)
        )

        registered_version = session.scalar(statement)
        session.commit()

    if registered_version is None:
        print(f"Версия уже зарегистрирована: {KEY_VERSION}")
    else:
        print(f"Зарегистрирована версия: {registered_version}")


if __name__ == "__main__":
    main()