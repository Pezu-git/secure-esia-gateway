"""Создание пользователя через командную строку."""

import argparse
from getpass import getpass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from server.database import engine
from server.models import Role, User
from server.security import password_hasher


def main() -> None:
    """Проверяет данные и сохраняет нового пользователя."""
    parser = argparse.ArgumentParser(description="Создать пользователя")
    parser.add_argument("--username", required=True)
    parser.add_argument("--full-name", required=True)
    parser.add_argument(
        "--role",
        required=True,
        choices=["security_admin", "operator", "auditor"],
    )
    args = parser.parse_args()

    username = args.username.strip()
    full_name = args.full_name.strip()

    if not username or len(username) > 100:
        parser.error("Логин должен содержать от 1 до 100 символов.")

    if not full_name or len(full_name) > 200:
        parser.error("Имя должно содержать от 1 до 200 символов.")

    with Session(engine) as session:
        role = session.scalar(select(Role).where(Role.code == args.role))
        if role is None:
            parser.error("Роль отсутствует. Выполните python -m server.seed.")

        existing_user = session.scalar(
            select(User.id).where(User.username == username)
        )
        if existing_user is not None:
            parser.error("Пользователь с таким логином уже существует.")

        password = getpass("Пароль: ")
        confirmation = getpass("Повторите пароль: ")

        if password != confirmation:
            parser.error("Пароли не совпадают.")

        if len(password) < 12:
            parser.error("Пароль должен содержать минимум 12 символов.")

        user = User(
            username=username,
            full_name=full_name,
            password_hash=password_hasher.hash(password),
            role_id=role.id,
        )
        session.add(user)

        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            parser.error("Не удалось создать пользователя: конфликт данных.")

    print(f"Пользователь {username} создан с ролью {args.role}.")


if __name__ == "__main__":
    main()