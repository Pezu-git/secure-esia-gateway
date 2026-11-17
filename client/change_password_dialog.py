"""Смена собственного пароля"""

import json

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtNetwork import (
    QNetworkAccessManager,
    QNetworkReply,
    QNetworkRequest,
)
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)


class ChangePasswordDialog(QDialog):
    """Отправляет запрос смены пароля и требует повторного входа"""

    def __init__(
        self,
        api_url: str,
        token: str,
        parent=None,
    ) -> None:
        super().__init__(parent)

        self.setWindowTitle("Смена пароля")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(520, 300)

        self.api_url = api_url
        self.token = token
        self.stopped = False
        self.must_reauthenticate = False
        self.completion_message = ""
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_response)

        self.current_password = QLineEdit()
        self.new_password = QLineEdit()
        self.confirmation = QLineEdit()

        for field in self.password_fields():
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setMaxLength(1024)

        description = QLabel(
            "После смены пароля потребуется войти заново. "
            "Ранее выданные токены этой учётной записи перестанут работать."
        )
        description.setWordWrap(True)

        form = QFormLayout()
        form.addRow("Текущий пароль", self.current_password)
        form.addRow("Новый пароль", self.new_password)
        form.addRow("Повтор нового пароля", self.confirmation)

        self.message = QLabel("Новый пароль — от 12 до 1024 символов.")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        self.save_button = QPushButton("Изменить пароль")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.change_password)

        self.cancel_button = QPushButton("Отмена")
        self.cancel_button.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.cancel_button)

        layout = QVBoxLayout(self)
        layout.addWidget(description)
        layout.addLayout(form)
        layout.addWidget(self.message)
        layout.addLayout(buttons)

    def password_fields(self) -> tuple[QLineEdit, ...]:
        """Возвращает поля для общей настройки и очистки"""
        return (
            self.current_password,
            self.new_password,
            self.confirmation,
        )

    def clear_passwords(self) -> None:
        """Удаляет введённые значения из полей интерфейса"""
        for field in self.password_fields():
            field.clear()

    def update_controls(self) -> None:
        """Блокирует редактирование во время запроса"""
        idle = self.reply is None and not self.stopped

        for field in self.password_fields():
            field.setEnabled(idle)

        self.save_button.setEnabled(
            idle and not self.must_reauthenticate
        )

    def change_password(self) -> None:
        """Проверяет ввод и отправляет запрос"""
        if (
            self.stopped
            or self.reply is not None
            or self.must_reauthenticate
        ):
            return

        current = self.current_password.text()
        new = self.new_password.text()
        confirmation = self.confirmation.text()

        if not current:
            self.message.setText("Введите текущий пароль.")
            return

        if not 12 <= len(new) <= 1024:
            self.message.setText(
                "Новый пароль должен содержать от 12 до 1024 символов."
            )
            return

        if new != confirmation:
            self.message.setText(
                "Новый пароль и подтверждение не совпадают."
            )
            return

        if current == new:
            self.message.setText(
                "Новый пароль должен отличаться от текущего."
            )
            return

        body = json.dumps({
            "current_password": current,
            "new_password": new,
            "new_password_confirm": confirmation,
        }).encode("utf-8")

        request = QNetworkRequest(
            QUrl(f"{self.api_url}/auth/change-password")
        )
        request.setTransferTimeout(15_000)
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader,
            "application/json",
        )
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.clear_passwords()
        self.message.setText("Изменение пароля…")
        self.reply = self.network.post(request, QByteArray(body))
        self.update_controls()

    def receive_response(self, reply: QNetworkReply) -> None:
        """Обрабатывает подтверждение или неопределённый результат"""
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
                    or data.get("reauthentication_required") is not True
                ):
                    raise ValueError("Некорректное подтверждение.")

                self.must_reauthenticate = True
                self.completion_message = (
                    "Пароль изменён. Войдите с новым паролем."
                )

            elif status_code == 400:
                data = json.loads(bytes(reply.readAll()))
                detail = (
                    data.get("detail")
                    if isinstance(data, dict)
                    else None
                )

                allowed_messages = {
                    "Некорректная длина текущего пароля.",
                    "Новый пароль должен содержать от 12 до 1024 символов.",
                    "Новый пароль и подтверждение не совпадают.",
                    "Текущий пароль указан неверно.",
                    "Новый пароль должен отличаться от текущего.",
                }

                if isinstance(detail, str) and detail in allowed_messages:
                    message = detail
                else:
                    message = "Сервер отклонил смену пароля."

                self.message.setText(
                    f"{message} Повторно заполните поля."
                )

            else:
                self.must_reauthenticate = True

                if status_code == 401:
                    self.completion_message = (
                        "Сеанс недействителен. Войдите заново."
                    )
                else:
                    self.completion_message = (
                        "Подтверждение смены пароля не получено. "
                        "Пароль мог измениться. Попробуйте войти "
                        "с новым паролем; если он не подходит — с прежним."
                    )

        except (ValueError, TypeError):
            self.must_reauthenticate = True
            self.completion_message = (
                "Получен некорректный ответ на смену пароля. "
                "Пароль мог измениться. Выполните повторный вход."
            )
        finally:
            reply.deleteLater()
            if not self.stopped:
                self.update_controls()

        if self.must_reauthenticate and not self.stopped:
            self.accept()

    def done(self, result: int) -> None:
        """Очищает поля и завершает работу диалога"""
        if self.stopped:
            return

        if self.reply is not None:
            # Отмена ожидания не гарантирует отмену серверной операции.
            self.must_reauthenticate = True
            self.completion_message = (
                "Ожидание смены пароля прервано. "
                "Пароль мог измениться. Выполните повторный вход."
            )

        self.stopped = True
        self.token = ""
        self.clear_passwords()

        if self.reply is not None:
            self.reply.abort()

        if self.must_reauthenticate:
            result = QDialog.DialogCode.Accepted

        super().done(result)