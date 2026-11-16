"""Перевыпуск API-ключа сервисного клиента"""

import json

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)


class RotateClientKeyDialog(QDialog):
    """Запрашивает новый ключ и показывает его администратору"""

    def __init__(
        self,
        api_url: str,
        token: str,
        client_id: str,
        client_name: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Перевыпуск API-ключа")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(650, 280)

        self.api_url = api_url
        self.token = token
        self.client_id = client_id
        self.key_changed = False
        self.stopped = False
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_result)

        heading = QLabel(f"Клиент: {client_name}\nUUID: {client_id}")
        heading.setTextFormat(Qt.TextFormat.PlainText)

        self.message = QLabel(
            "После перевыпуска старый ключ перестанет работать. "
            "Новый ключ потребуется установить в программе-клиенте."
        )
        self.message.setWordWrap(True)

        self.key_field = QLineEdit()
        self.key_field.setReadOnly(True)
        self.key_field.setPlaceholderText("Здесь появится новый API-ключ")

        self.rotate_button = QPushButton("Перевыпустить ключ")
        self.rotate_button.clicked.connect(self.rotate)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close
        )
        buttons.button(
            QDialogButtonBox.StandardButton.Close
        ).setText("Закрыть")
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.message)
        layout.addWidget(self.key_field)
        layout.addWidget(self.rotate_button)
        layout.addWidget(buttons)

    def rotate(self) -> None:
        """Подтверждает замену ключа и отправляет запрос"""
        if self.reply is not None or self.stopped or self.key_changed:
            return

        answer = QMessageBox.question(
            self,
            "Заменить API-ключ",
            "Перевыпустить ключ? Старый ключ перестанет работать.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes or self.stopped:
            return

        request = QNetworkRequest(
            QUrl(
                f"{self.api_url}/service-clients/"
                f"{self.client_id}/rotate-key"
            )
        )
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.rotate_button.setEnabled(False)
        self.message.setText("Перевыпуск ключа…")
        self.reply = self.network.post(request, QByteArray())

    def receive_result(self, reply: QNetworkReply) -> None:
        """Показывает новый ключ после подтверждения сервера"""
        self.reply = None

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
                data = json.loads(bytes(reply.readAll()))
                if (
                    not isinstance(data, dict)
                    or data.get("id") != self.client_id
                    or not isinstance(data.get("api_key"), str)
                    or not data["api_key"]
                ):
                    raise ValueError("Некорректный ответ.")

                self.key_changed = True
                self.key_field.setText(data["api_key"])
                self.key_field.setFocus()
                self.key_field.selectAll()
                self.message.setText(
                    "Ключ заменён. Скопируйте новое значение и сохраните "
                    "его вне репозитория. После закрытия окна повторно "
                    "получить это значение нельзя."
                )
                return

            messages = {
                401: "Срок входа истёк. Войдите заново.",
                403: "Нет прав на перевыпуск ключа.",
                404: "Сервисный клиент не найден.",
            }
            self.message.setText(
                messages.get(
                    status_code,
                    "Не получено подтверждение. Ключ мог быть заменён "
                    "на сервере. Повторный перевыпуск создаст новый ключ.",
                )
            )
        except (ValueError, TypeError, KeyError):
            self.message.setText(
                "Получен некорректный ответ. "
                "Для получения нового ключа повторите перевыпуск."
            )
        finally:
            reply.deleteLater()
            if not self.stopped:
                self.rotate_button.setEnabled(not self.key_changed)

    def done(self, result: int) -> None:
        """Очищает ключ и отменяет незавершённый запрос"""
        self.stopped = True
        self.token = ""
        self.key_field.clear()

        if self.reply is not None:
            self.reply.abort()

        if self.key_changed:
            result = QDialog.DialogCode.Accepted

        super().done(result)