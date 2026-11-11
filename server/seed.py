"""Наполнение начальными данными."""

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from server.database import engine
from server.models import Role


INITIAL_ROLES = [
    {"code": "security_admin", "name": "Администратор ИБ"},
    {"code": "operator", "name": "Оператор"},
    {"code": "auditor", "name": "Аудитор"},
]


def seed_roles() -> None:
    """Добавляет отсутствующие роли одной транзакцией."""
    statement = (
        insert(Role)
        .values(INITIAL_ROLES)
        .on_conflict_do_nothing(index_elements=["code"])
    )

    with Session(engine) as session:
        with session.begin():
            session.execute(statement)

    print("Начальные роли добавлены. Существующие записи сохранены.")


if __name__ == "__main__":
    seed_roles()