"""Подкл к PSQL и базовый класс моделей."""

from sqlalchemy import URL, create_engine
from sqlalchemy.orm import DeclarativeBase

from server.config import settings

from collections.abc import Iterator
from sqlalchemy.orm import Session


class Base(DeclarativeBase):
    """Общая база моделей приложения."""

# URL.create обрабатывает спец. символы в пароле.
database_url = URL.create(
    drivername="postgresql+psycopg",
    username=settings.db_user,
    password=settings.db_password.get_secret_value(),
    host=settings.db_host,
    port=settings.db_port,
    database=settings.db_name,
)

engine = create_engine(database_url, pool_pre_ping=True)

def get_session() -> Iterator[Session]:
    """Открывает сессию БД на время обработки запроса."""
    with Session(engine) as session:
        yield session