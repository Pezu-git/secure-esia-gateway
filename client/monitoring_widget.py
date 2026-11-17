"""Просмотр ресурсов сервера и показателей хранилища"""

import json
import math
from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtNetwork import (
    QNetworkAccessManager,
    QNetworkReply,
    QNetworkRequest,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


def read_count(source: dict, field: str) -> int:
    """Проверяет целочисленный неотрицательный показатель"""
    value = source[field]

    if type(value) is not int or value < 0:
        raise ValueError("Некорректный целочисленный показатель.")

    return value


def read_number(
    source: dict,
    field: str,
    maximum: float | None = None,
) -> float:
    """Проверяет конечный неотрицательный числовой показатель"""
    value = source[field]

    if (
        type(value) not in {int, float}
        or not math.isfinite(value)
        or value < 0
        or (maximum is not None and value > maximum)
    ):
        raise ValueError("Некорректный числовой показатель.")

    return float(value)


def format_bytes(value: int) -> str:
    """Переводит байты в читабельные единицы."""
    size = float(value)

    for unit in ("Б", "КиБ", "МиБ", "ГиБ", "ТиБ"):
        if size < 1024 or unit == "ТиБ":
            return f"{size:.2f} {unit}"

        size /= 1024

    raise ValueError("Не удалось отформатировать размер.")


def format_duration(seconds: int) -> str:
    """Представляет длительность в Д,Ч,МИН и СЕК"""
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)

    return f"{days} д. {hours:02}:{minutes:02}:{seconds:02}"


def format_timestamp(value: str) -> str:
    """Преобразует время сервера в местное время клиента"""
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))

    if timestamp.tzinfo is None:
        raise ValueError("Не указан часовой пояс.")

    return timestamp.astimezone().strftime(
        "%d.%m.%Y %H:%M:%S %z"
    )


def prepare_monitoring_rows(
    data: dict,
) -> tuple[list[tuple[str, str]], str]:
    """Проверяет снимок и готовит значения для таблицы"""
    if not isinstance(data, dict):
        raise ValueError("Ожидался объект мониторинга.")

    system = data["system"]
    storage = data["storage"]

    if not isinstance(system, dict) or not isinstance(storage, dict):
        raise ValueError("Некорректные разделы мониторинга.")

    if data["database_status"] != "available":
        raise ValueError("Неизвестное состояние базы данных.")

    os_name = system["os_name"]
    kernel = system["kernel_release"]

    if not isinstance(os_name, str) or not isinstance(kernel, str):
        raise ValueError("Некорректные сведения об ОС.")

    memory_total = read_count(system, "memory_total_bytes")
    memory_available = read_count(system, "memory_available_bytes")
    disk_total = read_count(system, "project_disk_total_bytes")
    disk_free = read_count(system, "project_disk_free_bytes")

    client_count = read_count(storage, "service_client_count")
    active_clients = read_count(storage, "active_service_client_count")

    if (
        memory_available > memory_total
        or disk_free > disk_total
        or active_clients > client_count
    ):
        raise ValueError("Противоречивые показатели.")

    cpu = read_number(system, "cpu_percent", maximum=100)
    memory = read_number(system, "memory_percent", maximum=100)
    disk = read_number(system, "project_disk_percent", maximum=100)
    sample = read_number(system, "cpu_sample_seconds")

    if sample <= 0:
        raise ValueError("Некорректный интервал измерения CPU.")

    rows = [
        ("Операционная система", os_name),
        ("Версия ядра", kernel),
        (
            "Система запущена",
            format_timestamp(system["booted_at"]),
        ),
        (
            "Время работы системы",
            format_duration(
                read_count(system, "system_uptime_seconds")
            ),
        ),
        (
            "Время работы процесса API",
            format_duration(
                read_count(system, "api_worker_uptime_seconds")
            ),
        ),
        ("Загрузка CPU", f"{cpu:.1f} % за {sample:g} с"),
        ("Оперативная память: всего", format_bytes(memory_total)),
        (
            "Оперативная память: доступно",
            format_bytes(memory_available),
        ),
        ("Использование оперативной памяти", f"{memory:.1f} %"),
        ("Раздел проекта: всего", format_bytes(disk_total)),
        ("Раздел проекта: свободно", format_bytes(disk_free)),
        ("Использование раздела проекта", f"{disk:.1f} %"),
        ("База данных", "Доступна на момент запроса"),
        (
            "Профилей",
            str(read_count(storage, "profile_count")),
        ),
        ("Сервисных клиентов", str(client_count)),
        ("Активных сервисных клиентов", str(active_clients)),
        (
            "Ошибок обмена за последние 24 часа",
            str(read_count(storage, "exchange_errors_last_24h")),
        ),
    ]

    collected_at = format_timestamp(data["collected_at"])
    return rows, collected_at


class MonitoringWidget(QWidget):
    """Получает снимок мониторинга"""

    def __init__(
        self,
        api_url: str,
        token: str,
        parent=None,
    ) -> None:
        super().__init__(parent)

        self.api_url = api_url
        self.token = token
        self.stopped = False
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_response)

        description = QLabel(
            "Ресурсы относятся к серверу Debian внутри ВМ. "
            "Место на диске показано для раздела проекта. "
            "Показатели не обновляются автоматически."
        )
        description.setWordWrap(True)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Показатель", "Значение"])
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.horizontalHeader().setStretchLastSection(True)

        self.last_update = QLabel("Успешного обновления ещё не было.")
        self.last_update.setTextFormat(Qt.TextFormat.PlainText)
        self.last_update.setWordWrap(True)

        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.clicked.connect(self.load)

        layout = QVBoxLayout(self)
        layout.addWidget(description)
        layout.addWidget(self.table)
        layout.addWidget(self.last_update)
        layout.addWidget(self.message)
        layout.addWidget(self.refresh_button)

        self.load()

    def load(self, _offset: int = 0) -> None:
        """Получает новый снимок; аргумент совместим с общим меню F5"""
        if self.stopped or self.reply is not None:
            return

        request = QNetworkRequest(
            QUrl(f"{self.api_url}/monitoring")
        )
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.message.setText(
            "Обновление… До получения ответа показан предыдущий снимок."
        )
        self.refresh_button.setEnabled(False)
        self.reply = self.network.get(request)

    def receive_response(self, reply: QNetworkReply) -> None:
        """Показывает проверенный снимок или сообщает об ошибке"""
        self.reply = None

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )

            if status_code in {401, 403}:
                self.table.setRowCount(0)
                self.last_update.setText("Данные не отображаются.")

                if status_code == 401:
                    self.message.setText(
                        "Срок входа истёк. Войдите заново."
                    )
                else:
                    self.message.setText(
                        "Нет прав на просмотр мониторинга."
                    )

                return

            if (
                status_code != 200
                or reply.error() != QNetworkReply.NetworkError.NoError
            ):
                self.message.setText(
                    "Обновление не выполнено. "
                    "Отображается предыдущий снимок, если он был получен. "
                    "Проверьте доступность API."
                )
                return

            data = json.loads(bytes(reply.readAll()))
            rows, collected_at = prepare_monitoring_rows(data)

            self.table.setRowCount(len(rows))

            for row_number, (title, value) in enumerate(rows):
                self.table.setItem(
                    row_number,
                    0,
                    QTableWidgetItem(title),
                )
                self.table.setItem(
                    row_number,
                    1,
                    QTableWidgetItem(value),
                )

            self.table.resizeColumnsToContents()
            self.last_update.setText(
                f"Последний успешный снимок сервера: {collected_at}"
            )
            self.message.setText("Данные обновлены.")

        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            self.message.setText(
                "Сервер вернул некорректные показатели. "
                "Предыдущий снимок, если он был, не обновлён."
            )
        finally:
            reply.deleteLater()

            if not self.stopped:
                self.refresh_button.setEnabled(True)

    def stop(self) -> None:
        """Отменяет запрос и очищает данные при выходе"""
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)
        self.last_update.clear()
        self.message.clear()
        self.refresh_button.setEnabled(False)

        if self.reply is not None:
            self.reply.abort()