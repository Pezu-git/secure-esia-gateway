"""Реестр зашифрованных профилей"""

import json
from datetime import datetime

from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


def format_datetime(value: str) -> str:
    """Преобразует время API в местное время компьютера"""
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        raise ValueError("Не указан часовой пояс.")

    return timestamp.astimezone().strftime("%d.%m.%Y %H:%M:%S %z")


class ProfilesWidget(QWidget):
    """Показывает метаданные профилей без их расшифрования."""

    PAGE_SIZE = 50

    def __init__(self, api_url: str, token: str, parent=None) -> None:
        super().__init__(parent)
        self.api_url = api_url
        self.token = token
        self.offset = 0
        self.requested_offset = 0
        self.has_next = False
        self.stopped = False
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_profiles)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["UUID профиля", "Версия ключа", "Создан, местное время",
             "Обновлён, местное время"]
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.horizontalHeader().setStretchLastSection(True)

        self.message = QLabel()
        self.refresh_button = QPushButton("Обновить")
        self.previous_button = QPushButton("Назад")
        self.next_button = QPushButton("Далее")

        self.refresh_button.clicked.connect(lambda: self.load(0))
        self.previous_button.clicked.connect(
            lambda: self.load(max(0, self.offset - self.PAGE_SIZE))
        )
        self.next_button.clicked.connect(
            lambda: self.load(self.offset + self.PAGE_SIZE)
        )

        buttons = QHBoxLayout()
        buttons.addWidget(self.refresh_button)
        buttons.addStretch()
        buttons.addWidget(self.previous_button)
        buttons.addWidget(self.next_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addWidget(self.message)
        layout.addLayout(buttons)

        self.load(0)

    def update_buttons(self) -> None:
        """Блокирует навигацию во время запроса."""
        idle = self.reply is None and not self.stopped
        self.refresh_button.setEnabled(idle)
        self.previous_button.setEnabled(idle and self.offset > 0)
        self.next_button.setEnabled(idle and self.has_next)

    def load(self, offset: int) -> None:
        """Загружает страницу реестра."""
        if self.reply is not None or self.stopped:
            return

        self.requested_offset = offset
        request = QNetworkRequest(
            QUrl(
                f"{self.api_url}/profiles"
                f"?offset={offset}&limit={self.PAGE_SIZE + 1}"
            )
        )
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.message.setText("Загрузка профилей…")
        self.reply = self.network.get(request)
        self.update_buttons()

    def receive_profiles(self, reply: QNetworkReply) -> None:
        """Проверяет ответ и заполняет таблицу"""
        self.reply = None

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )
            if status_code in {401, 403}:
                self.table.setRowCount(0)
                if status_code == 401:
                    self.message.setText("Срок входа истёк. Войдите заново.")
                else:
                    self.message.setText("Нет прав на просмотр профилей.")
                return

            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.message.setText(
                    f"Не удалось загрузить реестр: {reply.errorString()}"
                )
                return

            profiles = json.loads(bytes(reply.readAll()))
            if not isinstance(profiles, list):
                raise ValueError("Ожидался список профилей.")

            rows = [
                [
                    profile["id"],
                    profile["key_version"],
                    format_datetime(profile["created_at"]),
                    format_datetime(profile["updated_at"]),
                ]
                for profile in profiles[:self.PAGE_SIZE]
            ]

            self.offset = self.requested_offset
            self.has_next = len(profiles) > self.PAGE_SIZE
            self.table.setRowCount(len(rows))

            for row_number, values in enumerate(rows):
                for column, value in enumerate(values):
                    self.table.setItem(
                        row_number,
                        column,
                        QTableWidgetItem(str(value)),
                    )

            self.table.resizeColumnsToContents()
            page_number = self.offset // self.PAGE_SIZE + 1
            self.message.setText(
                f"Страница {page_number}. Профилей на странице: {len(rows)}."
            )
        except (ValueError, TypeError, KeyError, AttributeError):
            self.message.setText("Сервер вернул некорректный список профилей.")
        finally:
            reply.deleteLater()
            self.update_buttons()

    def stop(self) -> None:
        """Останавливает запрос и очищает реестр при выходе."""
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)

        if self.reply is not None:
            self.reply.abort()