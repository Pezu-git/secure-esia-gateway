"""Настройка миграций Alembic."""

from logging.config import fileConfig

from alembic import context

from server import models
from server.database import engine


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Импорт моделей регистрирует таблицы для сравнения со схемой БД.
target_metadata = models.Base.metadata


def run_migrations_offline() -> None:
    """SQL миграции без подключения к базе."""
    context.configure(
        url=engine.url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Применяет миграции"""
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()