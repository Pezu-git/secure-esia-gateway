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
    QDialog,
    QMessageBox
)

from client.audit_widget import AuditWidget
from client.constants import ROLE_NAMES
from client.users_widget import UsersWidget
from client.profiles_widget import ProfilesWidget
from client.service_clients_widget import ServiceClientsWidget
from client.storage_keys_widget import StorageKeysWidget
from client.change_password_dialog import ChangePasswordDialog
from client.help_dialog import HelpDialog
from client.monitoring_widget import MonitoringWidget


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
        self.password_dialog: ChangePasswordDialog | None = None
        self.closing = False
        self.session_end_message = (
            "Сеанс завершён. Введите учётные данные."
        )
        self.role_code = profile["role"]
        self.help_dialog: HelpDialog | None = None
        self.monitoring_widget: MonitoringWidget | None = None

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

        change_password_button = QPushButton("Изменить пароль")
        change_password_button.clicked.connect(
            self.open_change_password_dialog
        )
        profile_layout.addRow(change_password_button)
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

        if role_code == "security_admin":
            self.monitoring_widget = MonitoringWidget(
                api_url=api_url,
                token=access_token,
                parent=self,
            )
            self.tabs.addTab(
                self.monitoring_widget,
                "Мониторинг",
            )


        logout_button = QPushButton("Выйти из учётной записи")
        logout_button.clicked.connect(self.close)
        layout.addWidget(logout_button)
        self.create_menus()
        self.tabs.currentChanged.connect(self.update_menu_actions)
        self.update_menu_actions()

    def open_change_password_dialog(self) -> None:
        """Открывает смену пароля текущего пользователя."""
        if self.closing or self.password_dialog is not None:
            return

        self.password_dialog = ChangePasswordDialog(
            api_url=self.api_url,
            token=self.access_token,
            parent=self,
        )
        self.password_dialog.finished.connect(
            self.finish_password_change
        )
        self.password_dialog.open()

    def finish_password_change(self, result: int) -> None:
        """Завершает сеанс при необходимости повторного входа"""
        dialog = self.password_dialog
        self.password_dialog = None

        if self.closing:
            return

        if result == QDialog.DialogCode.Accepted:
            if dialog is not None and dialog.completion_message:
                self.session_end_message = dialog.completion_message

            self.close()

    def create_menus(self) -> None:
        """Создаёт меню управления и вызов справки"""
        management = self.menuBar().addMenu("Управление")

        account_action = management.addAction("Личный кабинет")
        account_action.triggered.connect(
            lambda: self.tabs.setCurrentIndex(0)
        )

        self.refresh_action = management.addAction(
            "Обновить текущий раздел"
        )
        self.refresh_action.setShortcut("F5")
        self.refresh_action.triggered.connect(
            self.refresh_current_section
        )

        password_action = management.addAction("Изменить пароль")
        password_action.triggered.connect(
            self.open_change_password_dialog
        )

        connection_action = management.addAction(
            "Сведения о подключении"
        )
        connection_action.triggered.connect(
            self.show_connection_info
        )

        management.addSeparator()

        logout_action = management.addAction(
            "Выйти из учётной записи"
        )
        logout_action.triggered.connect(self.close)

        help_menu = self.menuBar().addMenu("Справка")
        help_action = help_menu.addAction("Справка по системе")
        help_action.setShortcut("F1")
        help_action.triggered.connect(self.open_help)

    def refreshable_widgets(self) -> tuple:
        """Возвращает доступные текущей роли разделы с загрузкой данных"""
        return tuple(
            widget
            for widget in (
                self.users_widget,
                self.service_clients_widget,
                self.storage_keys_widget,
                self.profiles_widget,
                self.audit_widget,
                self.monitoring_widget,
            )
            if widget is not None
        )

    def update_menu_actions(self) -> None:
        """Разрешает обновление только для разделов с данными"""
        current = self.tabs.currentWidget()

        self.refresh_action.setEnabled(
            not self.closing
            and current in self.refreshable_widgets()
        )

    def refresh_current_section(self) -> None:
        """Обновляет текущий раздел с первой страницы"""
        if self.closing:
            return

        widget = self.tabs.currentWidget()

        if widget not in self.refreshable_widgets():
            return

        if widget.reply is not None:
            self.statusBar().showMessage(
                "Дождитесь завершения текущего запроса.",
                4000,
            )
            return

        widget.load(0)

    def show_connection_info(self) -> None:
        """Показывает параметры подключения без токена доступа"""
        if self.closing:
            return

        dialog = QMessageBox(self)
        dialog.setWindowTitle("Сведения о подключении")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setIcon(QMessageBox.Icon.Information)
        dialog.setText(
            f"Адрес API: {self.api_url}\n"
            f"Роль: {ROLE_NAMES.get(self.role_code, self.role_code)}\n\n"
            "Это параметры текущего сеанса. "
            "Доступность сервера проверяется при выполнении запросов."
        )
        dialog.setStandardButtons(QMessageBox.StandardButton.Ok)
        dialog.exec()

    def open_help(self) -> None:
        """Открывает единственный экземпляр окна справки"""
        if self.closing:
            return

        if self.help_dialog is not None:
            self.help_dialog.raise_()
            self.help_dialog.activateWindow()
            return

        self.help_dialog = HelpDialog(
            role_code=self.role_code,
            parent=self,
        )
        self.help_dialog.finished.connect(self.finish_help)
        self.help_dialog.open()

    def finish_help(self, result: int) -> None:
        """Освобождает ссылку на закрытое окно справки"""
        self.help_dialog = None

    def closeEvent(self, event: QCloseEvent) -> None:
        """Останавливает запросы и возвращает окно входа."""

        self.closing = True

        if self.help_dialog is not None:
            self.help_dialog.reject()

        if self.password_dialog is not None:
            self.password_dialog.reject()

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

        if self.monitoring_widget is not None:
            self.monitoring_widget.stop()

        self.access_token = ""
        self.session_ended.emit()
        super().closeEvent(event)