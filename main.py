"""Десктопный клиент защищённого хранилища"""

import json
import sys
from urllib.parse import urlencode

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
    QMessageBox,
)

from client.main_window import MainWindow
from client.tls_config import configure_tls


class LoginWindow(QWidget):
    """Окно входа с асинхронными запросами к API"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Защищённое хранилище — вход")
        self.resize(460, 250)

        self.network = QNetworkAccessManager(self)
        self.access_token = ""
        self.main_window: MainWindow | None = None
        self.api_url = ""

        self.address = QLineEdit("https://127.0.0.1:8443")
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)

        self.login_button = QPushButton("Войти")
        self.login_button.clicked.connect(self.login)
        self.password.returnPressed.connect(self.login)

        self.message = QLabel("Введите учётные данные приложения.")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        layout = QFormLayout(self)
        layout.addRow("Адрес API", self.address)
        layout.addRow("Логин", self.username)
        layout.addRow("Пароль", self.password)
        layout.addRow(self.login_button)
        layout.addRow(self.message)

    def login(self) -> None:
        """Отправляет форму входа и ожидает токен."""
        if not self.login_button.isEnabled():
            return

        url = QUrl(self.address.text().strip())
        if (
            not url.isValid()
            or url.scheme() != "https"
            or not url.host()
            or url.hasQuery()
            or url.hasFragment()
            or url.userInfo()
        ):
            self.message.setText("Укажите корректный HTTPS-адрес API.")
            return

        if not self.username.text().strip() or not self.password.text():
            self.message.setText("Введите логин и пароль.")
            return

        self.api_url = url.toString().rstrip("/")
        self.access_token = ""
        self.login_button.setEnabled(False)
        self.message.setText("Выполняется вход…")

        request = self.make_request("/auth/login")
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader,
            "application/x-www-form-urlencoded",
        )
        body = urlencode(
            {
                "username": self.username.text().strip(),
                "password": self.password.text(),
            }
        ).encode("utf-8")

        self.password.clear()
        reply = self.network.post(request, QByteArray(body))
        reply.finished.connect(lambda: self.receive_token(reply))

    def make_request(self, path: str) -> QNetworkRequest:
        """Создаёт запрос с ограничением времени ожидания."""
        request = QNetworkRequest(QUrl(self.api_url + path))
        request.setTransferTimeout(10_000)
        return request

    def read_response(self, reply: QNetworkReply) -> dict | None:
        """Разбирает ответ и показывает сообщение при ошибке."""
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                status_code = reply.attribute(
                    QNetworkRequest.Attribute.HttpStatusCodeAttribute
                )
                if reply.error() == QNetworkReply.NetworkError.SslHandshakeFailedError:
                    message = (
                        "Не удалось проверить HTTPS-соединение. "
                        "Проверьте сертификат центра, адрес сервера "
                        "и дату на обеих машинах. "
                        f"Описание: {reply.errorString()}"
                    )
                elif status_code == 401:
                    message = (
                        "Вход не выполнен. Проверьте логин и пароль."
                    )
                else:
                    message = (
                        f"Ошибка обращения к API: {reply.errorString()}"
                    )

                self.message.setText(message)
                self.access_token = ""
                self.login_button.setEnabled(True)
                return None

            data = json.loads(bytes(reply.readAll()))
            if not isinstance(data, dict):
                raise ValueError("Ожидался JSON-объект.")

            return data
        except (ValueError, UnicodeDecodeError):
            self.message.setText("Сервер вернул некорректный ответ.")
            self.access_token = ""
            self.login_button.setEnabled(True)
            return None
        finally:
            reply.deleteLater()

    def receive_token(self, reply: QNetworkReply) -> None:
        """Получает токен и запрашивает профиль пользователя"""
        data = self.read_response(reply)
        if data is None:
            return

        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            self.message.setText("Сервер не вернул токен доступа.")
            self.login_button.setEnabled(True)
            return

        self.access_token = token
        request = self.make_request("/auth/me")
        request.setRawHeader(
            QByteArray(b"Authorization"),
            QByteArray(f"Bearer {token}".encode("utf-8")),
        )
        profile_reply = self.network.get(request)
        profile_reply.finished.connect(
            lambda: self.receive_profile(profile_reply)
        )

    def receive_profile(self, reply: QNetworkReply) -> None:
        """Открывает главное окно после получения профиля."""
        data = self.read_response(reply)
        if data is None:
            return

        required_fields = ("id", "username", "full_name", "role")
        if (
                not isinstance(data.get("id"), int)
                or any(
            not isinstance(data.get(field), str)
            for field in required_fields[1:]
        )
        ):
            self.message.setText("Сервер вернул некорректный профиль.")
            self.access_token = ""
            self.login_button.setEnabled(True)
            return

        self.main_window = MainWindow(
            api_url=self.api_url,
            access_token=self.access_token,
            profile=data,
        )
        self.main_window.session_ended.connect(self.return_to_login)

        # Передача токена главному окну и скрыть его из окна входа
        self.access_token = ""
        self.password.clear()
        self.login_button.setEnabled(True)

        self.main_window.show()
        self.hide()

    def return_to_login(self) -> None:
        """Возвращает форму входа с причиной завершения сеанса"""
        message = "Сеанс завершён. Введите учётные данные."

        if self.main_window is not None:
            message = self.main_window.session_end_message

        self.access_token = ""
        self.password.clear()
        self.message.setText(message)
        self.show()
        self.raise_()
        self.activateWindow()


def main() -> None:
    """Настраивает TLS и запускает прил-е"""
    application = QApplication(sys.argv)

    try:
        configure_tls()
    except (RuntimeError, ValueError):
        QMessageBox.critical(
            None,
            "Ошибка настройки HTTPS",
            str(sys.exc_info()[1]),
        )
        sys.exit(1)

    window = LoginWindow()
    window.show()
    sys.exit(application.exec())


if __name__ == "__main__":
    main()