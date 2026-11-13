"""Просмотр журнала административных действий."""

import json
from datetime import datetime, timezone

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
    QComboBox
)

ACTION_NAMES = {
    "user.created": "Создание пользователя",
    "user.blocked": "Блокировка пользователя",
    "user.unblocked": "Разблокировка пользователя",

    "profile.created": "Загрузка нового профиля",
    "profile.updated": "Обновление профиля",
    "profile.viewed": "Просмотр содержимого профиля",
}


class AuditWidget(QWidget):
    """Загружает страницы журнала через API"""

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
        self.network.finished.connect(self.receive_events)

        self.journal_kind = QComboBox()
        self.journal_kind.addItem("Действия с пользователями", "users")
        self.journal_kind.addItem("Операции с профилями", "profiles")

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Время (UTC)", "Действие", "ID инициатора", "Объект"]
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.horizontalHeader().setStretchLastSection(True)

        self.message = QLabel()
        self.refresh_button = QPushButton("Обновить")
        self.previous_button = QPushButton("Назад")
        self.next_button = QPushButton("Далее")
        self.journal_kind.currentIndexChanged.connect(
            lambda: self.load(0)
        )
        # Обновление начинает просмотр с последних событий.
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
        layout.addWidget(self.journal_kind)
        layout.addWidget(self.table)
        layout.addWidget(self.message)
        layout.addLayout(buttons)

        self.load(0)

    def update_buttons(self) -> None:
        """Обновляет доступность кнопок загрузки."""
        idle = self.reply is None and not self.stopped
        self.journal_kind.setEnabled(idle)
        self.refresh_button.setEnabled(idle)
        self.previous_button.setEnabled(idle and self.offset > 0)
        self.next_button.setEnabled(idle and self.has_next)

    def load(self, offset: int) -> None:
        """Запрашивает страницу и дополнительную запись для навигации"""
        if self.reply is not None or self.stopped:
            return

        self.requested_offset = offset

        path = "/audit"
        if self.journal_kind.currentData() == "profiles":
            path = "/audit/profiles"

        request = QNetworkRequest(
            QUrl(
                f"{self.api_url}{path}"
                f"?offset={offset}&limit={self.PAGE_SIZE + 1}"
            )
        )
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.table.setRowCount(0)
        self.message.setText("Загрузка журнала…")
        self.reply = self.network.get(request)
        self.update_buttons()

    def receive_events(self, reply: QNetworkReply) -> None:
        """Проверяет ответ и отображает события"""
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
                    self.message.setText("Нет прав на просмотр журнала.")
                return

            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.message.setText(
                    f"Не удалось загрузить журнал: {reply.errorString()}"
                )
                return

            events = json.loads(bytes(reply.readAll()))
            if not isinstance(events, list):
                raise ValueError("Ожидался список событий.")

            # Подготавливаем все строки до изменения таблицы.

            target_field = "target_user_id"
            target_title = "ID пользователя"

            if self.journal_kind.currentData() == "profiles":
                target_field = "profile_id"
                target_title = "UUID профиля"

            self.table.setHorizontalHeaderLabels(
                ["ID", "Время (UTC)", "Действие", "ID инициатора", target_title]
            )

            rows = []
            for event in events[:self.PAGE_SIZE]:
                created_at = datetime.fromisoformat(
                    event["created_at"].replace("Z", "+00:00")
                )
                if created_at.tzinfo is None:
                    raise ValueError("У времени события отсутствует часовой пояс.")

                rows.append(
                    [
                        event["id"],
                        created_at.astimezone(timezone.utc).strftime(
                            "%d.%m.%Y %H:%M:%S"
                        ),
                        ACTION_NAMES.get(event["action"], event["action"]),
                        event["actor_id"],
                        event[target_field],
                    ]
                )

            self.offset = self.requested_offset
            self.has_next = len(events) > self.PAGE_SIZE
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
                f"Страница {page_number}. Событий на странице: {len(rows)}."
            )
        except (ValueError, TypeError, KeyError, AttributeError):
            self.message.setText("Сервер вернул некорректные события.")
        finally:
            reply.deleteLater()
            self.update_buttons()

    def stop(self) -> None:
        """Отменяет загрузку и очищает данные при выходе."""
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)

        if self.reply is not None:
            self.reply.abort()