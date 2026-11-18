"""Создаёт профили для проверки импорта"""

import argparse
import json
from pathlib import Path

BASE_ISSUED_AT = 1_795_000_000

def make_profile(oid: int, issued_at: int, first_name: str) -> dict:
    """Формирует профиль с тествовыми данными и токенами"""
    return {
        "token_data": {
            "oid": oid,
            "token": f"demo-access-{oid}-{issued_at}",
            "refresh_token": f"demo-refresh-{oid}-{issued_at}",
            "timestamp": {
                "iat": issued_at,
                "exp": issued_at + 3600,
            },
        },
        "personInfo": {
            "firstName": first_name,
            "lastName": "Демонстрационный",
        },
        "documentInfo": [],
    }


def main() -> None:
    """Записывает четыре сценария в новый каталог"""
    parser = argparse.ArgumentParser(
        description="Генератор демонстрационных профилей для импорта."
    )
    parser.add_argument("--oid", type=int, default=900_000_001)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("runtime/demo-profiles"),
        help="Новый каталог для JSON-файлов.",
    )
    args = parser.parse_args()

    if args.oid <= 0:
        parser.error("--oid должен быть положительным целым числом.")

    invalid = make_profile(args.oid, BASE_ISSUED_AT + 120, "Некорректный")
    timestamp = invalid["token_data"]["timestamp"]
    timestamp["exp"] = timestamp["iat"]

    scenarios = {
        "01-create.json": make_profile(args.oid, BASE_ISSUED_AT, "Первичный"),
        "02-update.json": make_profile(
            args.oid, BASE_ISSUED_AT + 60, "Обновлённый"
        ),
        "03-stale.json": make_profile(
            args.oid, BASE_ISSUED_AT - 60, "Устаревший"
        ),
        "04-invalid.json": invalid,
    }

    try:
        args.output.mkdir(parents=True)
    except FileExistsError:
        parser.error(f"Путь уже существует: {args.output}. Укажи новый каталог.")
    except OSError as error:
        parser.exit(1, f"Не удалось создать каталог: {error}\n")

    try:
        for filename, payload in scenarios.items():
            path = args.output / filename
            with path.open("x", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
    except OSError as error:
        parser.exit(
            1,
            f"Запись прервана: {error}\n"
            "Каталог может содержать неполный набор. Для повтора выбери новый путь.\n",
        )

    print(f"Создано файлов: {len(scenarios)}. Каталог: {args.output}")


if __name__ == "__main__":
    main()