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
    QDialog
)

from client.import_profile_dialog import ImportProfileDialog
from client.profile_details_dialog import ProfileDetailsDialog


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
        self.import_dialog: ImportProfileDialog | None = None
        self.details_dialog: ProfileDetailsDialog | None = None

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
        self.import_button = QPushButton("Импорт JSON")
        self.import_button.clicked.connect(self.open_import_dialog)
        self.previous_button = QPushButton("Назад")
        self.next_button = QPushButton("Далее")

        self.refresh_button.clicked.connect(lambda: self.load(0))
        self.previous_button.clicked.connect(
            lambda: self.load(max(0, self.offset - self.PAGE_SIZE))
        )
        self.next_button.clicked.connect(
            lambda: self.load(self.offset + self.PAGE_SIZE)
        )

        self.open_button = QPushButton("Открыть профиль")
        self.open_button.clicked.connect(self.open_profile)
        self.table.itemSelectionChanged.connect(self.update_buttons)
        self.table.currentCellChanged.connect(self.update_buttons)

        buttons = QHBoxLayout()
        buttons.addWidget(self.refresh_button)
        buttons.addStretch()
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.previous_button)
        buttons.addWidget(self.next_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addWidget(self.message)
        layout.addLayout(buttons)

        self.load(0)

    def update_buttons(self) -> None:
        """Обновляет доступность действий и навигации"""
        idle = self.reply is None and not self.stopped
        self.refresh_button.setEnabled(idle)
        self.import_button.setEnabled(idle)
        self.previous_button.setEnabled(idle and self.offset > 0)
        self.next_button.setEnabled(idle and self.has_next)
        self.open_button.setEnabled(
            idle and self.selected_profile_id() is not None
        )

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

    def open_import_dialog(self) -> None:
        """Открывает форму импорта профиля."""
        if self.stopped or self.import_dialog is not None:
            return

        self.import_dialog = ImportProfileDialog(
            api_url=self.api_url,
            token=self.token,
            parent=self,
        )
        self.import_dialog.finished.connect(self.finish_import)
        self.import_dialog.open()

    def finish_import(self, result: int) -> None:
        """Обновляет первую страницу после подтверждённого импорта."""
        self.import_dialog = None

        if self.stopped:
            return

        if result == QDialog.DialogCode.Accepted:
            self.load(0)

    def selected_profile_id(self) -> str | None:
        """Возвращает UUID профиля из выбранной строки"""
        if not self.table.selectionModel().hasSelection():
            return None

        row = self.table.currentRow()
        if row < 0:
            return None

        item = self.table.item(row, 0)
        return item.text() if item is not None else None

    def open_profile(self) -> None:
        """Открывает содержимое выбранного профиля."""
        if (
            self.stopped
            or self.reply is not None
            or self.details_dialog is not None
        ):
            return

        profile_id = self.selected_profile_id()
        if profile_id is None:
            return

        self.details_dialog = ProfileDetailsDialog(
            api_url=self.api_url,
            token=self.token,
            profile_id=profile_id,
            parent=self,
        )
        self.details_dialog.finished.connect(self.finish_profile_view)
        self.details_dialog.open()

    def finish_profile_view(self, result: int) -> None:
        """Освобождает ссылку на закрытое окно просмотра."""
        self.details_dialog = None

    def stop(self) -> None:
        """Закрывает диалоги и отменяет загрузку при выходе."""
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)

        if self.import_dialog is not None:
            self.import_dialog.reject()

        if self.details_dialog is not None:
            self.details_dialog.reject()

        if self.reply is not None:
            self.reply.abort()