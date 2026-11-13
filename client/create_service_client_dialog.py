"""Регистрация сервисного клиента"""

import json
from uuid import UUID

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)


class CreateServiceClientDialog(QDialog):
    """Создаёт клиента и показывает выданный API-ключ"""

    def __init__(self, api_url: str, token: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Создать сервисного клиента")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(650, 350)

        self.api_url = api_url
        self.token = token
        self.stopped = False
        self.client_created = False
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_result)

        self.name = QLineEdit()
        self.name.setMaxLength(100)

        self.person_section = QCheckBox("Сведения о человеке — personInfo")
        self.document_section = QCheckBox("Документы — documentInfo")

        self.form_widget = QWidget()
        form = QFormLayout(self.form_widget)
        form.addRow("Название", self.name)
        form.addRow("Разрешённые разделы", self.person_section)
        form.addRow("", self.document_section)

        self.key_caption = QLabel("API-ключ")
        self.key_field = QLineEdit()
        self.key_field.setReadOnly(True)
        self.key_caption.hide()
        self.key_field.hide()

        self.message = QLabel("Выберите хотя бы один разрешённый раздел.")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.create_button = self.buttons.button(
            QDialogButtonBox.StandardButton.Save
        )
        self.create_button.setText("Создать")

        self.close_button = self.buttons.button(
            QDialogButtonBox.StandardButton.Cancel
        )
        self.close_button.setText("Отмена")

        self.buttons.accepted.connect(self.submit)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.form_widget)
        layout.addWidget(self.key_caption)
        layout.addWidget(self.key_field)
        layout.addWidget(self.message)
        layout.addStretch()
        layout.addWidget(self.buttons)

    def submit(self) -> None:
        """Отправляет параметры нового клиента"""
        if self.reply is not None or self.stopped or self.client_created:
            return

        name = self.name.text().strip()
        if not name:
            self.message.setText("Введите название клиента.")
            return

        sections = []
        if self.person_section.isChecked():
            sections.append("personInfo")
        if self.document_section.isChecked():
            sections.append("documentInfo")

        if not sections:
            self.message.setText("Выберите хотя бы один раздел.")
            return

        request = QNetworkRequest(
            QUrl(f"{self.api_url}/service-clients")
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

        body = json.dumps(
            {"name": name, "allowed_sections": sections},
            ensure_ascii=False,
        ).encode("utf-8")

        self.form_widget.setEnabled(False)
        self.create_button.setEnabled(False)
        self.message.setText("Создание клиента…")
        self.reply = self.network.post(request, QByteArray(body))

    def receive_result(self, reply: QNetworkReply) -> None:
        """Показывает ключ после подтверждённого создания"""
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
                data = json.loads(bytes(reply.readAll()))
                if not isinstance(data, dict):
                    raise ValueError("Ожидался объект клиента.")

                UUID(data["id"])
                api_key = data.get("api_key")
                if not isinstance(api_key, str) or not api_key:
                    raise ValueError("Сервер не вернул ключ.")

                self.client_created = True
                self.key_field.setText(api_key)
                self.key_caption.show()
                self.key_field.show()
                self.key_field.setFocus()
                self.key_field.selectAll()

                self.close_button.setText("Закрыть")
                self.message.setText(
                    "Клиент создан. Скопируйте API-ключ и сохраните "
                    "его вне репозитория. После закрытия окна "
                    "повторно получить этот ключ из приложения нельзя."
                )
                return

            messages = {
                401: "Срок входа истёк. Закройте форму и войдите заново.",
                403: "Нет прав на создание сервисных клиентов.",
                409: "Клиент с таким названием уже существует.",
                422: "Сервер отклонил параметры клиента.",
            }
            self.message.setText(
                messages.get(
                    status_code,
                    "Не получено подтверждение создания. "
                    "Обновите реестр перед повторной попыткой.",
                )
            )
        except (ValueError, TypeError, KeyError, AttributeError):
            self.message.setText(
                "Получен некорректный ответ. Проверьте реестр клиентов."
            )
        finally:
            reply.deleteLater()
            if not self.stopped and not self.client_created:
                self.form_widget.setEnabled(True)
                self.create_button.setEnabled(True)

    def done(self, result: int) -> None:
        """Очищает ключ из окна и завершает работу диалога"""
        self.stopped = True
        self.token = ""
        self.key_field.clear()

        if self.reply is not None:
            self.reply.abort()

        if self.client_created:
            result = QDialog.DialogCode.Accepted

        super().done(result)