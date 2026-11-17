"""Модели БД"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, String, func, true, LargeBinary, Uuid, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import JSONB

from server.database import Base


class Role(Base):
    """Роль пользователя"""

    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(100))


class User(Base):
    """Учётная запись сотрудника."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))

    # хеш пароля.
    password_hash: Mapped[str] = mapped_column(String(255))

    # Увеличение версии отзывает ранее выданные пользовательские токены.
    token_version: Mapped[int] = mapped_column(
        default=0,
        server_default="0",
    )

    role_id: Mapped[int] = mapped_column(
        ForeignKey("roles.id", ondelete="RESTRICT"),
        index=True,
    )
    role: Mapped[Role] = relationship()

    # Блокировка учётной записи сохраняет её для истории операций.
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

class AuditEvent(Base):
    """Запись о выполненном действии администратра"""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)

    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
    )
    target_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
    )
    action: Mapped[str] = mapped_column(String(50))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )


class SignerProfile(Base):
    """Зашифрованный профиль подписанта из тестовой ЕСИА"""

    __tablename__ = "signer_profiles"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    # Позволяет найти запись, сохраняя исходный OID внутри шифротекста.
    oid_index: Mapped[bytes] = mapped_column(
        LargeBinary,
        unique=True,
    )

    key_version: Mapped[str] = mapped_column(String(50))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class ProfileEvent(Base):
    """Событие загрузки или обновления профиля"""

    __tablename__ = "profile_events"

    id: Mapped[int] = mapped_column(primary_key=True)

    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
    )
    profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("signer_profiles.id", ondelete="RESTRICT"),
        index=True,
    )
    action: Mapped[str] = mapped_column(String(50))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )

class ServiceClient(Base):
    """Программа, обращающаяся к защищённому хранилищу"""

    __tablename__ = "service_clients"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    name: Mapped[str] = mapped_column(
        String(100),
        unique=True,
    )

    # Храним хеш случайного API-ключа.
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)

    allowed_sections: Mapped[list[str]] = mapped_column(JSONB)

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
    )
    created_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

class ProfileGrant(Base):
    """Разрешение сервисному клиенту обращаться к конкретному профилю"""

    __tablename__ = "profile_grants"

    client_id: Mapped[UUID] = mapped_column(
        ForeignKey("service_clients.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("signer_profiles.id", ondelete="RESTRICT"),
        primary_key=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
    )
    granted_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

class ExchangeEvent(Base):
    """Результат запроса данных сервисным клентом"""

    __tablename__ = "exchange_events"

    id: Mapped[int] = mapped_column(primary_key=True)

    client_id: Mapped[UUID] = mapped_column(
        ForeignKey("service_clients.id", ondelete="RESTRICT"),
        index=True,
    )

    # Записываем и попытки обращения к несуществующим UUID.
    profile_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        index=True,
    )
    requested_sections: Mapped[list[str]] = mapped_column(JSONB)
    result: Mapped[str] = mapped_column(String(50))
    http_status: Mapped[int] = mapped_column()

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )

class ServiceClientEvent(Base):
    """Административное действие над сервисным клиентом"""

    __tablename__ = "service_client_events"

    id: Mapped[int] = mapped_column(primary_key=True)

    client_id: Mapped[UUID] = mapped_column(
        ForeignKey("service_clients.id", ondelete="RESTRICT"),
        index=True,
    )
    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
    )
    action: Mapped[str] = mapped_column(String(50))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )

class ProfileGrantEvent(Base):
    """История установки и изменения доступа к профилям"""

    __tablename__ = "profile_grant_events"

    id: Mapped[int] = mapped_column(primary_key=True)

    client_id: Mapped[UUID] = mapped_column(
        ForeignKey("service_clients.id", ondelete="RESTRICT"),
        index=True,
    )
    profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("signer_profiles.id", ondelete="RESTRICT"),
        index=True,
    )
    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
    )
    action: Mapped[str] = mapped_column(String(50))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )

class StorageKey(Base):
    """Сведения о зарегистрированной версии ключа шифрования"""

    __tablename__ = "storage_keys"

    version: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
    )

    # NULL означает первоначальную регистрацию служебной командой.
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    # Время регистрации
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

class StorageKeyEvent(Base):
    """История административных операций с ключами"""

    __tablename__ = "storage_key_events"

    id: Mapped[int] = mapped_column(primary_key=True)

    key_version: Mapped[str] = mapped_column(
        ForeignKey("storage_keys.version", ondelete="RESTRICT"),
        index=True,
    )
    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
    )
    action: Mapped[str] = mapped_column(String(50))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )

class StorageSettings(Base):
    """Единственная запись с настройками шифрования хранилища"""

    __tablename__ = "storage_settings"

    __table_args__ = (
        CheckConstraint(
            "id = 1",
            name="ck_storage_settings_singleton",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    active_key_version: Mapped[str] = mapped_column(
        ForeignKey("storage_keys.version", ondelete="RESTRICT"),
    )