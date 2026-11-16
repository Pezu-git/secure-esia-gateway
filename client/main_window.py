"""Главное окно клиентского приложения"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QFormLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from client.audit_widget import AuditWidget
from client.constants import ROLE_NAMES
from client.users_widget import UsersWidget
from client.profiles_widget import ProfilesWidget
from client.service_clients_widget import ServiceClientsWidget
from client.storage_keys_widget import StorageKeysWidget


class MainWindow(QMainWindow):
    """Показывает разделы, доступные текущей роли"""

    session_ended = Signal()

    def __init__(
        self,
        api_url: str,
        access_token: str,
        profile: dict,
    ) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self.api_url = api_url
        self.access_token = access_token
        self.users_widget: UsersWidget | None = None
        self.audit_widget: AuditWidget | None = None
        self.profiles_widget: ProfilesWidget | None = None
        self.service_clients_widget: ServiceClientsWidget | None = None
        self.storage_keys_widget: StorageKeysWidget | None = None

        self.setWindowTitle("Защищённое хранилище")
        self.resize(1000, 600)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        profile_page = QWidget()
        profile_layout = QFormLayout(profile_page)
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

        self.tabs.addTab(profile_page, "Личный кабинет")

        if role_code == "security_admin":
            self.users_widget = UsersWidget(
                api_url=api_url,
                token=access_token,
                current_user_id=profile["id"],
                parent=self,
            )
            self.tabs.addTab(self.users_widget, "Пользователи")

        if role_code == "security_admin":
            self.service_clients_widget = ServiceClientsWidget(
                api_url=api_url,
                token=access_token,
                parent=self,
            )
            self.tabs.addTab(
                self.service_clients_widget,
                "Сервисные клиенты",
            )

        if role_code == "security_admin":
            self.storage_keys_widget = StorageKeysWidget(
                api_url=api_url,
                token=access_token,
                parent=self,
            )
            self.tabs.addTab(
                self.storage_keys_widget,
                "Ключи хранилища",
            )

        if role_code in {"security_admin", "operator"}:
            self.profiles_widget = ProfilesWidget(
                api_url=api_url,
                token=access_token,
                parent=self,
            )
            self.tabs.addTab(self.profiles_widget, "Профили")

        if role_code in {"security_admin", "auditor"}:
            self.audit_widget = AuditWidget(
                api_url=api_url,
                token=access_token,
                parent=self,
            )
            self.tabs.addTab(self.audit_widget, "Журнал аудита")


        logout_button = QPushButton("Выйти из учётной записи")
        logout_button.clicked.connect(self.close)
        layout.addWidget(logout_button)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Останавливает запросы и возвращает окно входа."""
        if self.users_widget is not None:
            self.users_widget.stop()

        if self.audit_widget is not None:
            self.audit_widget.stop()

        if self.profiles_widget is not None:
            self.profiles_widget.stop()

        if self.service_clients_widget is not None:
            self.service_clients_widget.stop()

        if self.storage_keys_widget is not None:
            self.storage_keys_widget.stop()

        self.access_token = ""
        self.session_ended.emit()
        super().closeEvent(event)