"""Управление доступом сервисного клиента к профилям."""

import json
from datetime import datetime
from uuid import UUID

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class ProfileGrantsDialog(QDialog):
    """Просматривает, выдаёт и отзывает доступ к профилям"""

    PAGE_SIZE = 50

    def __init__(
        self,
        api_url: str,
        token: str,
        client_id: str,
        client_name: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Доступ клиента к профилям")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(950, 650)

        self.api_url = api_url
        self.token = token
        self.client_id = client_id
        self.offset = 0
        self.requested_offset = 0
        self.has_next = False
        self.stopped = False
        self.operation = ""
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_result)

        heading = QLabel(f"Клиент: {client_name}\nUUID: {client_id}")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["UUID профиля", "Доступ активен", "ID администратора",
             "Изменён, местное время"]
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
        self.table.itemSelectionChanged.connect(self.fill_selection)
        self.table.currentCellChanged.connect(self.fill_selection)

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

        navigation = QHBoxLayout()
        navigation.addWidget(self.refresh_button)
        navigation.addStretch()
        navigation.addWidget(self.previous_button)
        navigation.addWidget(self.next_button)

        self.editor = QWidget()
        form = QFormLayout(self.editor)

        self.profile_id = QLineEdit()
        self.profile_id.setPlaceholderText("UUID из рестра профилей")
        self.active = QCheckBox("Доступ разрешён")
        self.active.setChecked(True)
        self.save_button = QPushButton("Сохранить доступ")
        self.save_button.clicked.connect(self.save_grant)

        form.addRow("Профиль", self.profile_id)
        form.addRow("", self.active)
        form.addRow("", self.save_button)

        self.message = QLabel()
        self.message.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close
        )
        buttons.button(
            QDialogButtonBox.StandardButton.Close
        ).setText("Закрыть")
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.table)
        layout.addLayout(navigation)
        layout.addWidget(self.editor)
        layout.addWidget(self.message)
        layout.addWidget(buttons)

        self.load(0)

    def update_controls(self) -> None:
        """Блокирует повторные операции во время запроса"""
        idle = self.reply is None and not self.stopped
        self.editor.setEnabled(idle)
        self.refresh_button.setEnabled(idle)
        self.previous_button.setEnabled(idle and self.offset > 0)
        self.next_button.setEnabled(idle and self.has_next)

    def make_request(self, path: str) -> QNetworkRequest:
        """Создаёт запрос с токеном администратора"""
        request = QNetworkRequest(QUrl(self.api_url + path))
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )
        return request

    def load(self, offset: int) -> None:
        """Запрашивает страницу разрешений клиента"""
        if self.reply is not None or self.stopped:
            return

        self.requested_offset = offset
        request = self.make_request(
            f"/service-clients/{self.client_id}/profiles"
            f"?offset={offset}&limit={self.PAGE_SIZE + 1}"
        )

        self.operation = "list"
        self.message.setText("Загрузка разрешений…")
        self.reply = self.network.get(request)
        self.update_controls()

    def fill_selection(self) -> None:
        """Переносит выбранное разрешение в форму"""
        if self.reply is not None or self.stopped:
            return

        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return

        item = self.table.item(selected[0].row(), 0)
        grant = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not isinstance(grant, dict):
            return

        self.profile_id.setText(grant["profile_id"])
        self.active.setChecked(grant["is_active"])

    def save_grant(self) -> None:
        """Устанавливает выбранное состояние доступа"""
        if self.reply is not None or self.stopped:
            return

        try:
            profile_id = str(UUID(self.profile_id.text().strip()))
        except ValueError:
            self.message.setText("Введите корректный UUID профиля.")
            return

        is_active = self.active.isChecked()
        action = "Разрешить" if is_active else "Отозвать"

        answer = QMessageBox.question(
            self,
            "Изменить доступ",
            f"{action} доступ к профилю {profile_id}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes or self.stopped:
            return

        request = self.make_request(
            f"/service-clients/{self.client_id}/profiles/{profile_id}"
        )
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader,
            "application/json",
        )

        body = json.dumps({"is_active": is_active}).encode("utf-8")
        self.operation = "save"
        self.message.setText("Сохранение доступа…")
        self.reply = self.network.sendCustomRequest(
            request,
            QByteArray(b"PUT"),
            QByteArray(body),
        )
        self.update_controls()

    def receive_result(self, reply: QNetworkReply) -> None:
        """Обрабатывает загрузку списка или изменение разрешения."""
        operation = self.operation
        self.operation = ""
        self.reply = None
        reload_page = False

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )
            if reply.error() != QNetworkReply.NetworkError.NoError:
                messages = {
                    401: "Срок входа истёк. Войдите заново.",
                    403: "Нет прав на управление доступом.",
                    404: "Клиент или профиль не найден.",
                    422: "Сервер отклонил параметры запроса.",
                }
                self.message.setText(
                    messages.get(
                        status_code,
                        "Не получено подтверждение операции. "
                        "Обновите список для проверки результата.",
                    )
                )
                if status_code in {401, 403}:
                    self.table.setRowCount(0)
                return

            data = json.loads(bytes(reply.readAll()))

            if operation == "save":
                if (
                    not isinstance(data, dict)
                    or type(data.get("is_active")) is not bool
                ):
                    raise ValueError("Некорректное разрешение.")

                reload_page = True
            else:
                if not isinstance(data, list):
                    raise ValueError("Ожидался список разрешений.")

                page = data[:self.PAGE_SIZE]
                rows = []

                for grant in page:
                    UUID(grant["profile_id"])
                    if type(grant["is_active"]) is not bool:
                        raise ValueError("Некорректный статус доступа.")

                    updated_at = datetime.fromisoformat(
                        grant["updated_at"].replace("Z", "+00:00")
                    )
                    if updated_at.tzinfo is None:
                        raise ValueError("Отсутствует часовой пояс.")

                    rows.append([
                        grant["profile_id"],
                        "Да" if grant["is_active"] else "Нет",
                        grant["granted_by_id"],
                        updated_at.astimezone().strftime(
                            "%d.%m.%Y %H:%M:%S %z"
                        ),
                    ])

                self.table.clearSelection()
                self.table.setRowCount(len(rows))

                for row, values in enumerate(rows):
                    for column, value in enumerate(values):
                        self.table.setItem(
                            row, column, QTableWidgetItem(str(value))
                        )
                    self.table.item(row, 0).setData(
                        Qt.ItemDataRole.UserRole, page[row]
                    )

                self.offset = self.requested_offset
                self.has_next = len(data) > self.PAGE_SIZE
                self.table.resizeColumnsToContents()
                self.message.setText(
                    f"Страница {self.offset // self.PAGE_SIZE + 1}. "
                    f"Разрешений на странице: {len(rows)}."
                )
        except (ValueError, TypeError, KeyError, AttributeError):
            self.message.setText(
                "Сервер вернул некорректные данные. Обновите список."
            )
        finally:
            reply.deleteLater()
            self.update_controls()

        if reload_page and not self.stopped:
            self.load(0)

    def done(self, result: int) -> None:
        """Очищает окно и отменяет запрос при закрытии."""
        self.stopped = True
        self.token = ""
        self.table.clearSelection()
        self.table.setRowCount(0)

        if self.reply is not None:
            self.reply.abort()

        super().done(result)