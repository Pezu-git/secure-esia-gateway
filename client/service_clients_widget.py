"""Реестр сервисных клиентов"""

import json
from datetime import datetime

from PySide6.QtCore import Qt, QUrl,QByteArray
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
    QDialog,
    QMessageBox
)

from client.create_service_client_dialog import CreateServiceClientDialog
from client.profile_grants_dialog import ProfileGrantsDialog
from client.rotate_client_key_dialog import RotateClientKeyDialog


SECTION_NAMES = {
    "personInfo": "Сведения о человеке",
    "documentInfo": "Документы",
}


class ServiceClientsWidget(QWidget):
    """Показывает заргестирированных клиентов и их разрешения"""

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
        self.create_dialog: CreateServiceClientDialog | None = None
        self.grants_dialog: ProfileGrantsDialog | None = None
        self.rotate_dialog: RotateClientKeyDialog | None = None

        self.network = QNetworkAccessManager(self)
        self.status_network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_clients)
        self.status_network.finished.connect(self.receive_status)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["UUID клиента", "Название", "Разрешённые разделы",
             "Активен", "Создан, местное время"]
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
        self.create_button = QPushButton("Создать клиента")
        self.status_button = QPushButton("Отключить клиента")
        self.rotate_button = QPushButton("Перевыпустить ключ")
        self.grants_button = QPushButton("Доступ к профилям")

        self.status_button.clicked.connect(self.change_status)
        self.rotate_button.clicked.connect(self.open_rotate_dialog)
        self.grants_button.clicked.connect(self.open_grants_dialog)
        self.table.itemSelectionChanged.connect(self.update_buttons)
        self.table.currentCellChanged.connect(self.update_buttons)


        self.refresh_button = QPushButton("Обновить")
        self.previous_button = QPushButton("Назад")
        self.next_button = QPushButton("Далее")

        self.create_button.clicked.connect(self.open_create_dialog)
        self.refresh_button.clicked.connect(lambda: self.load(0))
        self.previous_button.clicked.connect(
            lambda: self.load(max(0, self.offset - self.PAGE_SIZE))
        )
        self.next_button.clicked.connect(
            lambda: self.load(self.offset + self.PAGE_SIZE)
        )

        buttons = QHBoxLayout()
        buttons.addWidget(self.refresh_button)
        buttons.addWidget(self.create_button)
        buttons.addWidget(self.grants_button)
        buttons.addWidget(self.status_button)
        buttons.addWidget(self.rotate_button)
        buttons.addStretch()
        buttons.addWidget(self.previous_button)
        buttons.addWidget(self.next_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addWidget(self.message)
        layout.addLayout(buttons)

        self.load(0)

    def update_buttons(self) -> None:
        """Обновляет доступность действий для выбранного клиента"""
        idle = self.reply is None and not self.stopped
        client = self.selected_client()

        self.refresh_button.setEnabled(idle)
        self.create_button.setEnabled(idle)
        self.previous_button.setEnabled(idle and self.offset > 0)
        self.next_button.setEnabled(idle and self.has_next)

        selected = idle and client is not None
        self.grants_button.setEnabled(selected)
        self.status_button.setEnabled(selected)
        self.rotate_button.setEnabled(selected)

        if client is not None and not client["is_active"]:
            self.status_button.setText("Включить клиента")
        else:
            self.status_button.setText("Отключить клиента")

    def load(self, offset: int) -> None:
        """Запрашивает страницу сервисных клиентов"""
        if self.reply is not None or self.stopped:
            return

        self.requested_offset = offset
        request = QNetworkRequest(
            QUrl(
                f"{self.api_url}/service-clients"
                f"?offset={offset}&limit={self.PAGE_SIZE + 1}"
            )
        )
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.message.setText("Загрузка сервисных клиентов…")
        self.reply = self.network.get(request)
        self.update_buttons()

    def receive_clients(self, reply: QNetworkReply) -> None:
        """Проверяет ответ API и заполняет таблицу"""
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
                    self.message.setText("Нет прав на просмотр клиентов.")
                return

            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.message.setText(
                    f"Не удалось загрузить клиентов: {reply.errorString()}"
                )
                return

            clients = json.loads(bytes(reply.readAll()))
            if not isinstance(clients, list):
                raise ValueError("Ожидался список клиентов.")

            page = clients[:self.PAGE_SIZE]
            rows = []

            for client in page:
                created_at = datetime.fromisoformat(
                    client["created_at"].replace("Z", "+00:00")
                )
                if created_at.tzinfo is None:
                    raise ValueError("Не указан часовой пояс.")

                sections = client["allowed_sections"]
                if (
                    not isinstance(sections, list)
                    or any(not isinstance(section, str) for section in sections)
                    or type(client["is_active"]) is not bool
                ):
                    raise ValueError("Некорректные параметры клиента.")

                rows.append(
                    [
                        client["id"],
                        client["name"],
                        ", ".join(
                            SECTION_NAMES.get(section, section)
                            for section in sections
                        ),
                        "Да" if client["is_active"] else "Нет",
                        created_at.astimezone().strftime(
                            "%d.%m.%Y %H:%M:%S %z"
                        ),
                    ]
                )

            self.offset = self.requested_offset
            self.has_next = len(clients) > self.PAGE_SIZE
            self.table.setRowCount(len(rows))

            for row_number, values in enumerate(rows):
                for column, value in enumerate(values):
                    self.table.setItem(
                        row_number,
                        column,
                        QTableWidgetItem(str(value)),
                    )

                self.table.item(row_number, 0).setData(
                    Qt.ItemDataRole.UserRole,
                    page[row_number],
                )

            self.table.resizeColumnsToContents()
            page_number = self.offset // self.PAGE_SIZE + 1
            self.message.setText(
                f"Страница {page_number}. Клиентов на странице: {len(rows)}."
            )
        except (ValueError, TypeError, KeyError, AttributeError):
            self.message.setText("Сервер вернул некорректный список клиентов.")
        finally:
            reply.deleteLater()
            self.update_buttons()

    def open_create_dialog(self) -> None:
        """Открывает регистрацию сервисного клиента"""
        if (
            self.stopped
            or self.reply is not None
            or self.create_dialog is not None
        ):
            return

        self.create_dialog = CreateServiceClientDialog(
            api_url=self.api_url,
            token=self.token,
            parent=self,
        )
        self.create_dialog.finished.connect(self.finish_creation)
        self.create_dialog.open()

    def finish_creation(self, result: int) -> None:
        """Обновляет реестр после создания клиента"""
        self.create_dialog = None

        if self.stopped:
            return

        if result == QDialog.DialogCode.Accepted:
            self.load(0)

    def selected_client(self) -> dict | None:
        """Возвращает выбранного сервисного клиента."""
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None

        item = self.table.item(selected[0].row(), 0)
        if item is None:
            return None

        return item.data(Qt.ItemDataRole.UserRole)

    def open_grants_dialog(self) -> None:
        """Открывает разрешения выбранного клиента."""
        if (
            self.stopped
            or self.reply is not None
            or self.grants_dialog is not None
        ):
            return

        client = self.selected_client()
        if client is None:
            return

        self.grants_dialog = ProfileGrantsDialog(
            api_url=self.api_url,
            token=self.token,
            client_id=client["id"],
            client_name=client["name"],
            parent=self,
        )
        self.grants_dialog.finished.connect(self.finish_grants_dialog)
        self.grants_dialog.open()

    def finish_grants_dialog(self, result: int) -> None:
        """Освобождает ссылку на закрытое окно разрешений."""
        self.grants_dialog = None


    def change_status(self) -> None:
        """Включает или отключает выбранного клиента"""
        if self.reply is not None or self.stopped:
            return

        client = self.selected_client()
        if client is None:
            return

        is_active = not client["is_active"]
        action = "Включить" if is_active else "Отключить"

        answer = QMessageBox.question(
            self,
            "Изменить статус клиента",
            f"{action} выбранного сервисного клиента?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes or self.stopped:
            return

        request = QNetworkRequest(
            QUrl(
                f"{self.api_url}/service-clients/"
                f"{client['id']}/status"
            )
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

        body = json.dumps({"is_active": is_active}).encode("utf-8")
        self.message.setText("Изменение статуса клиента…")
        self.reply = self.status_network.sendCustomRequest(
            request,
            QByteArray(b"PATCH"),
            QByteArray(body),
        )
        self.update_buttons()

    def receive_status(self, reply: QNetworkReply) -> None:
        """Обновляет реестр после изменения статуса"""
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
                    403: "Нет прав на изменение статуса.",
                    404: "Сервисный клиент не найден.",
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

    def open_rotate_dialog(self) -> None:
        """Открывает перевыпуск ключа выбранного клиента"""
        if (
            self.stopped
            or self.reply is not None
            or self.rotate_dialog is not None
        ):
            return

        client = self.selected_client()
        if client is None:
            return

        self.rotate_dialog = RotateClientKeyDialog(
            api_url=self.api_url,
            token=self.token,
            client_id=client["id"],
            client_name=client["name"],
            parent=self,
        )
        self.rotate_dialog.finished.connect(self.finish_rotation)
        self.rotate_dialog.open()

    def finish_rotation(self, result: int) -> None:
        """Обновляет реестр после перевыпуска ключа"""
        self.rotate_dialog = None

        if self.stopped:
            return

        if result == QDialog.DialogCode.Accepted:
            self.load(self.offset)

    def stop(self) -> None:
        """Отменяет запрос и очищает данные при выходе"""
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)

        if self.create_dialog is not None:
            self.create_dialog.reject()

        if self.grants_dialog is not None:
            self.grants_dialog.reject()

        if self.rotate_dialog is not None:
            self.rotate_dialog.reject()

        if self.reply is not None:
            self.reply.abort()