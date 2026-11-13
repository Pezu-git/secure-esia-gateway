"""Просмотр расшифрованных сведений профиля."""

import json

from PySide6.QtCore import Qt, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)


def append_json(parent: QTreeWidgetItem, name: str, value) -> None:
    """Добавляет значение JSON и его вложенные элементы в дерево."""
    item = QTreeWidgetItem(parent, [name, ""])

    if isinstance(value, dict):
        item.setText(1, f"Объект: {len(value)} полей")
        for key, child in value.items():
            append_json(item, key, child)
    elif isinstance(value, list):
        item.setText(1, f"Массив: {len(value)} элементов")
        for index, child in enumerate(value):
            append_json(item, f"[{index}]", child)
    else:
        item.setText(1, json.dumps(value, ensure_ascii=False))


class ProfileDetailsDialog(QDialog):
    """Загружает и показывает сведения о человеке и документах."""

    def __init__(
        self,
        api_url: str,
        token: str,
        profile_id: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Просмотр профиля")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(850, 600)

        self.api_url = api_url
        self.token = token
        self.profile_id = profile_id
        self.stopped = False
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_profile)

        identifier = QLabel(f"UUID: {profile_id}")
        identifier.setTextFormat(Qt.TextFormat.PlainText)
        identifier.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self.person_tree = QTreeWidget()
        self.person_tree.setHeaderLabels(["Поле", "Значение"])

        self.documents_tree = QTreeWidget()
        self.documents_tree.setHeaderLabels(["Поле", "Значение"])

        self.tabs = QTabWidget()
        self.tabs.addTab(self.person_tree, "Сведения о человеке")
        self.tabs.addTab(self.documents_tree, "Документы")

        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        self.refresh_button = QPushButton("Загрузить повторно")
        self.refresh_button.clicked.connect(self.load)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close
        )
        buttons.button(
            QDialogButtonBox.StandardButton.Close
        ).setText("Закрыть")
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(identifier)
        layout.addWidget(self.tabs)
        layout.addWidget(self.message)
        layout.addWidget(self.refresh_button)
        layout.addWidget(buttons)

        self.load()

    def load(self) -> None:
        """Запрашивает содержимое выбранного профиля."""
        if self.reply is not None or self.stopped:
            return

        self.person_tree.clear()
        self.documents_tree.clear()
        self.message.setText("Загрузка профиля…")
        self.refresh_button.setEnabled(False)

        request = QNetworkRequest(
            QUrl(f"{self.api_url}/profiles/{self.profile_id}/details")
        )
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )
        self.reply = self.network.get(request)

    def receive_profile(self, reply: QNetworkReply) -> None:
        """Проверяет ответ и заполняет деревья данных."""
        self.reply = None

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )
            if reply.error() != QNetworkReply.NetworkError.NoError:
                messages = {
                    401: "Срок входа истёк. Войдите заново.",
                    403: "Нет прав на просмотр профиля.",
                    404: "Профиль не найден. Обновите реестр.",
                    503: "Сервер не смог расшифровать профиль.",
                }
                self.message.setText(
                    messages.get(
                        status_code,
                        "Не удалось загрузить профиль. Проверьте соединение.",
                    )
                )
                return

            data = json.loads(bytes(reply.readAll()))
            if not isinstance(data, dict):
                raise ValueError("Ожидался объект профиля.")

            person = data.get("personInfo")
            documents = data.get("documentInfo")
            if (
                data.get("profile_id") != self.profile_id
                or not isinstance(person, dict)
                or not isinstance(documents, list)
                or any(not isinstance(document, dict) for document in documents)
            ):
                raise ValueError("Некорректная структура профиля.")

            person_root = self.person_tree.invisibleRootItem()
            for key, value in person.items():
                append_json(person_root, key, value)

            documents_root = self.documents_tree.invisibleRootItem()
            for index, document in enumerate(documents, start=1):
                append_json(
                    documents_root,
                    f"Документ {index}",
                    document,
                )

            self.person_tree.expandToDepth(0)
            self.documents_tree.expandToDepth(1)
            self.person_tree.resizeColumnToContents(0)
            self.documents_tree.resizeColumnToContents(0)

            self.message.setText(
                f"Профиль загружен. Документов: {len(documents)}. "
                "Обращение зарегистрировано сервером."
            )
        except (ValueError, TypeError, KeyError, RecursionError):
            self.person_tree.clear()
            self.documents_tree.clear()
            self.message.setText("Сервер вернул некорректные данные профиля.")
        finally:
            reply.deleteLater()
            if not self.stopped:
                self.refresh_button.setEnabled(True)

    def done(self, result: int) -> None:
        """Очищает данные окна и отменяет незавершённый запрос."""
        self.stopped = True
        self.token = ""
        self.person_tree.clear()
        self.documents_tree.clear()

        if self.reply is not None:
            self.reply.abort()

        super().done(result)