"""Настройки серверного приложения."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Загружает параметры из окружения и .env"""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
    )

    db_host: str = "127.0.0.1"
    db_port: int = 5432
    db_name: str = "secure_gateway"
    db_user: str = "gateway_app"
    db_password: SecretStr
    jwt_secret: SecretStr


settings = Settings()