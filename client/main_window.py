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


ROLE_NAMES = {
    "security_admin": "Администратор ИБ",
    "operator": "Оператор",
    "auditor": "Аудитор",
}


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

        layout.addStretch()

        logout_button = QPushButton("Выйти из учётной записи")
        logout_button.clicked.connect(self.close)
        layout.addWidget(logout_button)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Завершает локальный сеанс и возвращает окно входа"""
        self.access_token = ""
        self.session_ended.emit()
        super().closeEvent(event)