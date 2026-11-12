"""Просмотр пользователей через API."""

import json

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

from client.constants import ROLE_NAMES
from client.create_user_dialog import CreateUserDialog
from PySide6.QtWidgets import QDialog
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtWidgets import QMessageBox


class UsersWidget(QWidget):
    """Таблица пользователей. постранично"""

    PAGE_SIZE = 50

    def __init__(
            self,
            api_url: str,
            token: str,
            current_user_id: int,
            parent=None
    ) -> None:
        super().__init__(parent)
        self.api_url = api_url
        self.token = token
        self.current_user_id = current_user_id
        self.offset = 0
        self.requested_offset = 0
        self.has_next = False
        self.stopped = False
        self.reply: QNetworkReply | None = None
        self.create_dialog: CreateUserDialog | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_users)

        self.status_network = QNetworkAccessManager(self)
        self.status_network.finished.connect(self.receive_status)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Логин", "Имя", "Роль", "Активен"]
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
        self.table.itemSelectionChanged.connect(self.update_buttons)
        self.table.horizontalHeader().setStretchLastSection(True)

        self.message = QLabel()
        self.refresh_button = QPushButton("Обновить")

        self.create_button = QPushButton("Создать пользователя")
        self.create_button.clicked.connect(self.open_create_dialog)

        self.previous_button = QPushButton("Назад")
        self.next_button = QPushButton("Далее")

        self.refresh_button.clicked.connect(lambda: self.load(self.offset))
        self.previous_button.clicked.connect(
            lambda: self.load(max(0, self.offset - self.PAGE_SIZE))
        )
        self.next_button.clicked.connect(
            lambda: self.load(self.offset + self.PAGE_SIZE)
        )

        self.status_button = QPushButton("Заблокировать")
        self.status_button.clicked.connect(self.change_status)

        buttons = QHBoxLayout()
        buttons.addWidget(self.refresh_button)

        buttons.addWidget(self.create_button)
        buttons.addWidget(self.status_button)

        buttons.addStretch()
        buttons.addWidget(self.previous_button)
        buttons.addWidget(self.next_button)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Пользователи"))
        layout.addWidget(self.table)
        layout.addWidget(self.message)
        layout.addLayout(buttons)

        self.load(0)

    def update_buttons(self) -> None:
        """Обновляет доступность кнопок и действие для выбранной записи."""
        idle = self.reply is None and not self.stopped

        self.create_button.setEnabled(idle)
        self.refresh_button.setEnabled(idle)
        self.previous_button.setEnabled(idle and self.offset > 0)
        self.next_button.setEnabled(idle and self.has_next)

        user = self.selected_user()
        can_change = (
                user is not None
                and user["id"] != self.current_user_id
        )
        self.status_button.setEnabled(idle and can_change)

        if user is not None and not user["is_active"]:
            self.status_button.setText("Разблокировать")
        else:
            self.status_button.setText("Заблокировать")

    def load(self, offset: int) -> None:
        """Запрашивает страницу пользователей с токеном текущего сеанса"""
        if self.reply is not None or self.stopped:
            return

        self.requested_offset = offset
        url = (
            f"{self.api_url}/users"
            f"?offset={offset}&limit={self.PAGE_SIZE + 1}"
        )
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.message.setText("Загрузка…")
        self.reply = self.network.get(request)
        self.update_buttons()

    def receive_users(self, reply: QNetworkReply) -> None:
        """Обрабатывает ответ сервера и заполняет таблицу"""
        self.reply = None

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )
            if status_code == 401:
                self.table.setRowCount(0)
                self.message.setText("Срок входа истёк. Войдите заново.")
                return

            if status_code == 403:
                self.table.setRowCount(0)
                self.message.setText("Нет прав на просмотр пользователей.")
                return

            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.message.setText(
                    f"Не удалось загрузить пользователей: {reply.errorString()}"
                )
                return

            users = json.loads(bytes(reply.readAll()))
            required_fields = (
                "id", "username", "full_name", "role", "is_active"
            )
            if not isinstance(users, list) or any(
                not isinstance(user, dict)
                or any(field not in user for field in required_fields)
                for user in users
            ):
                raise ValueError("Некорректный список пользователей.")

            self.offset = self.requested_offset
            self.has_next = len(users) > self.PAGE_SIZE
            page = users[:self.PAGE_SIZE]
            self.table.setRowCount(len(page))

            for row, user in enumerate(page):
                values = [
                    user["id"],
                    user["username"],
                    user["full_name"],
                    ROLE_NAMES.get(user["role"], user["role"]),
                    "Да" if user["is_active"] else "Нет",
                ]
                for column, value in enumerate(values):
                    self.table.setItem(
                        row, column, QTableWidgetItem(str(value))
                    )

                self.table.item(row, 0).setData(
                    Qt.ItemDataRole.UserRole, user
                )

            self.table.resizeColumnsToContents()
            page_number = self.offset // self.PAGE_SIZE + 1
            self.message.setText(
                f"Страница {page_number}. Записей на странице: {len(page)}."
            )
        except (ValueError, TypeError, KeyError):
            self.message.setText("Сервер вернул некорректные данные.")
        finally:
            reply.deleteLater()
            self.update_buttons()

    def open_create_dialog(self) -> None:
        """Открывает форму создания пользователя"""
        if self.stopped or self.create_dialog is not None:
            return

        self.create_dialog = CreateUserDialog(
            api_url=self.api_url,
            token=self.token,
            parent=self,
        )
        self.create_dialog.finished.connect(self.finish_creation)
        self.create_dialog.open()

    def finish_creation(self, result: int) -> None:
        """Обновляет первую страницу после успешного создания."""
        self.create_dialog = None

        if self.stopped:
            return

        if result == QDialog.DialogCode.Accepted:
            self.load(0)

    def selected_user(self) -> dict | None:
        """Возвращает данные выбранной строки"""
        row = self.table.currentRow()
        if row < 0:
            return None

        item = self.table.item(row, 0)
        if item is None:
            return None

        return item.data(Qt.ItemDataRole.UserRole)

    def change_status(self) -> None:
        """Запрашивает подтверждение и меняет статус пользователя."""
        if self.reply is not None or self.stopped:
            return

        user = self.selected_user()
        if user is None or user["id"] == self.current_user_id:
            return

        new_status = not user["is_active"]
        action = "Разблокировать" if new_status else "Заблокировать"

        answer = QMessageBox.question(
            self,
            "Изменить статус",
            f"{action} пользователя {user['username']}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes or self.stopped:
            return

        request = QNetworkRequest(
            QUrl(f"{self.api_url}/users/{user['id']}/status")
        )
        request.setTransferTimeout(10_000)
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader,
            "application/json",
        )
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        body = json.dumps({"is_active": new_status}).encode("utf-8")
        self.message.setText("Изменение статуса…")
        self.reply = self.status_network.sendCustomRequest(
            request,
            QByteArray(b"PATCH"),
            QByteArray(body),
        )
        self.update_buttons()

    def receive_status(self, reply: QNetworkReply) -> None:
        """Обновляет таблицу после изменения статуса."""
        self.reply = None
        reload_page = False

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )

            if (
                status_code == 200
                and reply.error() == QNetworkReply.NetworkError.NoError
            ):
                reload_page = True
            else:
                messages = {
                    401: "Срок входа истёк. Войдите заново.",
                    403: "Нет прав на изменение статуса пользователя.",
                    404: "Пользователь не найден. Обновите список.",
                    409: "Нельзя заблокировать собственную учётную запись.",
                }
                self.message.setText(
                    messages.get(
                        status_code,
                        "Не получено подтверждение изменения. "
                        "Обновите список для проверки статуса.",
                    )
                )
        finally:
            reply.deleteLater()
            self.update_buttons()

        if reload_page and not self.stopped:
            self.load(self.offset)

    def stop(self) -> None:
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)

        if self.create_dialog is not None:
            self.create_dialog.reject()

        if self.reply is not None:
            self.reply.abort()