"""Модели БД"""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from server.database import Base


class Role(Base):
    """Роль пользователя"""

    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(100))