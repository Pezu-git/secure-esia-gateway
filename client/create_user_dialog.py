"""создание учётной записи"""

import json
import re
from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from client.constants import ROLE_NAMES


class CreateUserDialog(QDialog):
    """Отправляет данные нового пользователя в API"""

    def __init__(self, api_url: str, token: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Создать пользователя")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(460, 300)

        self.api_url = api_url
        self.token = token
        self.stopped = False
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_result)

        self.username = QLineEdit()
        self.full_name = QLineEdit()
        self.password = QLineEdit()
        self.confirmation = QLineEdit()

        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirmation.setEchoMode(QLineEdit.EchoMode.Password)

        self.role = QComboBox()
        for code, name in ROLE_NAMES.items():
            self.role.addItem(name, code)

        # По умолчанию - роль оператора.
        self.role.setCurrentIndex(self.role.findData("operator"))

        self.form_widget = QWidget()
        form = QFormLayout(self.form_widget)
        form.addRow("Логин", self.username)
        form.addRow("Имя", self.full_name)
        form.addRow("Пароль", self.password)
        form.addRow("Повтор пароля", self.confirmation)
        form.addRow("Роль", self.role)

        self.message = QLabel(
            "Логин: 3–100 латинских букв, цифр или символов _ . -\n"
            "Пароль: минимум 12 символов."
        )
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.save_button = self.buttons.button(
            QDialogButtonBox.StandardButton.Save
        )
        self.save_button.setText("Создать")
        self.buttons.button(
            QDialogButtonBox.StandardButton.Cancel
        ).setText("Отмена")

        self.buttons.accepted.connect(self.submit)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.form_widget)
        layout.addWidget(self.message)
        layout.addWidget(self.buttons)

    def submit(self) -> None:
        """Проверяет форму и отправляет запрос создания"""
        if self.reply is not None or self.stopped:
            return

        username = self.username.text().strip()
        full_name = self.full_name.text().strip()
        password = self.password.text()

        if re.fullmatch(r"[A-Za-z0-9_.-]{3,100}", username) is None:
            self.message.setText("Проверьте формат и длину логина.")
            return

        if not full_name or len(full_name) > 200:
            self.message.setText("Имя должно содержать от 1 до 200 символов.")
            return

        if not 12 <= len(password) <= 1024:
            self.message.setText("Пароль должен содержать от 12 до 1024 символов.")
            return

        if password != self.confirmation.text():
            self.message.setText("Пароли не совпадают.")
            return

        payload = {
            "username": username,
            "full_name": full_name,
            "password": password,
            "role": self.role.currentData(),
        }

        request = QNetworkRequest(QUrl(f"{self.api_url}/users"))
        request.setTransferTimeout(10_000)
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader,
            "application/json",
        )
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.form_widget.setEnabled(False)
        self.save_button.setEnabled(False)
        self.message.setText("Создание пользователя…")

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.reply = self.network.post(request, QByteArray(body))

    def receive_result(self, reply: QNetworkReply) -> None:
        """Закрывает форму при успехе или показывает ошибку"""
        self.reply = None

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )

            if (
                status_code == 201
                and reply.error() == QNetworkReply.NetworkError.NoError
            ):
                self.accept()
                return

            messages = {
                400: "Сервер отклонил данные. Проверьте пароль и роль.",
                401: "Срок входа истёк. Закройте форму и войдите заново.",
                403: "Недостаточно прав для создания пользователя.",
                409: "Пользователь с таким логином уже существует.",
                422: "Сервер отклонил формат данных. Проверьте поля формы.",
            }
            message = messages.get(
                status_code,
                "Не получено подтверждение создания. Закройте форму "
                "и обновите список перед повторной попыткой.",
            )
            self.message.setText(message)
        finally:
            reply.deleteLater()

            if not self.stopped:
                self.form_widget.setEnabled(True)
                self.save_button.setEnabled(True)

    def done(self, result: int) -> None:
        """Очищает локальные данные и завершает работу диалога."""
        self.stopped = True
        self.token = ""
        self.password.clear()
        self.confirmation.clear()

        if self.reply is not None:
            self.reply.abort()

        super().done(result)