"""Главное окно клиентского приложения"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QFormLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from client.constants import ROLE_NAMES
from client.users_widget import UsersWidget

class MainWindow(QMainWindow):
    """Показывает профиль вошедшего пользователя"""

    session_ended = Signal()

    def __init__(
        self,
        api_url: str,
        access_token: str,
        profile: dict,
    ) -> None:
        super().__init__()
        self.api_url = api_url
        self.access_token = access_token

        self.setWindowTitle("Защищённое хранилище")
        self.resize(800, 500)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)

        heading = QLabel("Личный кабинет")
        layout.addWidget(heading)

        profile_layout = QFormLayout()
        layout.addLayout(profile_layout)

        role_code = profile["role"]
        fields = [
            ("Пользователь", profile["full_name"]),
            ("Логин", profile["username"]),
            ("Роль", ROLE_NAMES.get(role_code, role_code)),
            ("Адрес API", api_url),
        ]

        for title, value in fields:
            label = QLabel(value)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            profile_layout.addRow(title, label)

        self.users_widget: UsersWidget | None = None

        if role_code == "security_admin":
            self.users_widget = UsersWidget(
                api_url=self.api_url,
                token=self.access_token,
                current_user_id=profile["id"],
                parent=self,
            )
            layout.addWidget(self.users_widget)

        layout.addStretch()

        logout_button = QPushButton("Выйти из учётной записи")
        logout_button.clicked.connect(self.close)
        layout.addWidget(logout_button)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Останавливает запросы и возвращает окно входа."""
        if self.users_widget is not None:
            self.users_widget.stop()

        self.access_token = ""
        self.session_ended.emit()
        super().closeEvent(event)