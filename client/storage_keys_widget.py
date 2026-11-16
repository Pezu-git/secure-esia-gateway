"""Просмотр версий ключей и создание нового ключа"""

import json
from datetime import datetime
from urllib.parse import quote

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtNetwork import (
    QNetworkAccessManager,
    QNetworkReply,
    QNetworkRequest,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QSpinBox,
)


FILE_STATUS_NAMES = {
    "available": "Доступен",
    "missing": "Отсутствует",
    "invalid": "Некорректный формат",
    "unreadable": "Ошибка чтения",
}


def prepare_key_row(key: dict) -> list[str]:
    """Проверяет метаданные ключа и готовит строку таблицы"""
    if not isinstance(key, dict):
        raise ValueError("Ожидался объект ключа.")

    version = key["version"]
    actor_id = key["created_by_id"]
    profile_count = key["profile_count"]
    used_for_new_profiles = key["used_for_new_profiles"]
    file_status = key["file_status"]

    if (
        not isinstance(version, str)
        or not version
        or (actor_id is not None and type(actor_id) is not int)
        or type(profile_count) is not int
        or profile_count < 0
        or type(used_for_new_profiles) is not bool
        or not isinstance(file_status, str)
        or file_status not in FILE_STATUS_NAMES
    ):
        raise ValueError("Некорректные метаданные ключа.")

    registered_at = datetime.fromisoformat(
        key["registered_at"].replace("Z", "+00:00")
    )
    if registered_at.tzinfo is None:
        raise ValueError("Не указан часовой пояс.")

    return [
        version,
        "Да" if used_for_new_profiles else "Нет",
        str(profile_count),
        FILE_STATUS_NAMES[file_status],
        str(actor_id) if actor_id is not None else "Служебная регистрация",
        registered_at.astimezone().strftime(
            "%d.%m.%Y %H:%M:%S %z"
        ),
    ]


class StorageKeysWidget(QWidget):
    """Работает с метаданными ключей без получения их содержимого"""

    PAGE_SIZE = 50

    def __init__(
        self,
        api_url: str,
        token: str,
        parent=None,
    ) -> None:
        super().__init__(parent)

        self.api_url = api_url
        self.token = token
        self.offset = 0
        self.requested_offset = 0
        self.has_next = False
        self.stopped = False

        # После неопределённого результата POST сначала обновляем список.
        self.mutation_uncertain = False

        self.operation = ""
        self.activation_version = ""
        self.reencryption_version = ""
        self.requested_batch_size = 0
        self.reply: QNetworkReply | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_response)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            "Версия",
            "Для новых профилей",
            "Профилей",
            "Файл ключа",
            "ID создателя",
            "Зарегистрирован, местное время",
        ])
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.horizontalHeader().setStretchLastSection(True)

        description = QLabel(
            "Ключи хранятся на сервере. Выбранный активный ключ "
            "используется для новых и обновляемых профилей. "
            "Остальные профили читаются своими прежними ключами."
        )
        description.setWordWrap(True)

        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        self.refresh_button = QPushButton("Обновить")
        self.create_button = QPushButton("Создать версию ключа")
        self.previous_button = QPushButton("Назад")
        self.next_button = QPushButton("Далее")
        self.activate_button = QPushButton(
            "Использовать для новых записей"
        )

        self.batch_size = QSpinBox()
        self.batch_size.setRange(1, 50)
        self.batch_size.setValue(20)

        self.reencrypt_button = QPushButton(
            "Перешифровать пакет на выбранный активный ключ"
        )
        self.reencrypt_button.clicked.connect(self.reencrypt_batch)

        self.reencryption_result = QLabel()
        self.reencryption_result.setTextFormat(Qt.TextFormat.PlainText)
        self.reencryption_result.setWordWrap(True)

        self.refresh_button.clicked.connect(lambda: self.load(0))
        self.create_button.clicked.connect(self.create_key)
        self.previous_button.clicked.connect(
            lambda: self.load(max(0, self.offset - self.PAGE_SIZE))
        )
        self.next_button.clicked.connect(
            lambda: self.load(self.offset + self.PAGE_SIZE)
        )
        self.activate_button.clicked.connect(self.activate_key)
        self.table.itemSelectionChanged.connect(self.update_buttons)

        buttons = QHBoxLayout()
        buttons.addWidget(self.refresh_button)
        buttons.addWidget(self.create_button)
        buttons.addWidget(self.activate_button)
        buttons.addStretch()
        buttons.addWidget(self.previous_button)
        buttons.addWidget(self.next_button)

        reencryption_controls = QHBoxLayout()
        reencryption_controls.addWidget(QLabel("Размер пакета:"))
        reencryption_controls.addWidget(self.batch_size)
        reencryption_controls.addWidget(self.reencrypt_button)
        reencryption_controls.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(description)
        layout.addWidget(self.table)
        layout.addWidget(self.message)
        layout.addLayout(buttons)
        layout.addLayout(reencryption_controls)
        layout.addWidget(self.reencryption_result)

        self.load(0)

    def update_buttons(self) -> None:
        """Обновляет доступность действий с выбранным ключом"""
        idle = self.reply is None and not self.stopped
        key = self.selected_key()
        can_change = idle and not self.mutation_uncertain

        self.refresh_button.setEnabled(idle)
        self.create_button.setEnabled(can_change)
        self.activate_button.setEnabled(
            can_change
            and key is not None
            and not key["used_for_new_profiles"]
            and key["file_status"] == "available"
        )
        self.batch_size.setEnabled(can_change)
        self.reencrypt_button.setEnabled(
            can_change
            and key is not None
            and key["used_for_new_profiles"]
            and key["file_status"] == "available"
        )

        self.previous_button.setEnabled(idle and self.offset > 0)
        self.next_button.setEnabled(idle and self.has_next)
        self.table.setEnabled(idle)

    def make_request(self, path: str) -> QNetworkRequest:
        """Создаёт запрос с текущим токеном авторизации"""
        request = QNetworkRequest(QUrl(f"{self.api_url}{path}"))
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )
        return request

    def load(self, offset: int) -> None:
        """Запрашивает страницу и дополнительную запись для навигации"""
        if self.stopped or self.reply is not None:
            return

        self.operation = "list"
        self.requested_offset = offset
        self.has_next = False
        self.table.setRowCount(0)

        request = self.make_request(
            "/storage-keys"
            f"?offset={offset}&limit={self.PAGE_SIZE + 1}"
        )

        self.message.setText("Загрузка реестра ключей…")
        self.reply = self.network.get(request)
        self.update_buttons()

    def create_key(self) -> None:
        """Отправляет запрос создания после подтверждения пользователя"""
        if (
            self.stopped
            or self.reply is not None
            or self.mutation_uncertain
        ):
            return

        answer = QMessageBox.question(
            self,
            "Создать ключ",
            "Создать новую версию ключа на сервере?\n\n"
            "Текущий ключ шифрования останется прежним.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        # За время работы диалога состояние приложения могло измениться.
        if (
            answer != QMessageBox.StandardButton.Yes
            or self.stopped
            or self.reply is not None
        ):
            return

        self.operation = "create"
        self.mutation_uncertain = True
        self.message.setText("Создание новой версии ключа…")

        self.reply = self.network.post(
            self.make_request("/storage-keys"),
            QByteArray(),
        )
        self.update_buttons()

    def receive_response(self, reply: QNetworkReply) -> None:
        """Обрабатывает просмотр, создание и переключение ключей"""
        operation = self.operation
        self.reply = None
        reload_page = False

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )
            expected_status = 201 if operation == "create" else 200

            if (
                status_code != expected_status
                or reply.error() != QNetworkReply.NetworkError.NoError
            ):
                messages = {
                    401: "Срок входа истёк. Войдите заново.",
                    403: "Нет прав на управление ключами.",
                    404: "Выбранная версия ключа не найдена.",
                    409: (
                        "Состояние хранилища изменилось или не настроено. "
                        "Обновите реестр ключей."
                    ),
                    422: "Сервер отклонил параметры операции.",
                    503: "Операция с ключами временно недоступна.",
                }

                message = messages.get(
                    status_code,
                    "Не удалось получить ответ сервера.",
                )

                if operation in {"create", "activate", "reencrypt"}:
                    message += (
                        " Обновите список и журнал перед повторной "
                        "попыткой: операция могла выполниться."
                    )

                self.message.setText(message)
                return

            data = json.loads(bytes(reply.readAll()))

            if operation == "create":
                prepare_key_row(data)
                reload_page = True

            elif operation == "activate":
                if (
                    not isinstance(data, dict)
                    or data.get("active_key_version")
                    != self.activation_version
                    or type(data.get("changed")) is not bool
                ):
                    raise ValueError(
                        "Некорректное подтверждение переключения."
                    )

                reload_page = True

            elif operation == "reencrypt":
                if not isinstance(data, dict):
                    raise ValueError("Ожидался результат обработки.")

                processed = data.get("processed_count")
                remaining = data.get("remaining_count")
                target_version = data.get("target_key_version")

                if (
                    target_version != self.reencryption_version
                    or type(processed) is not int
                    or not 0 <= processed <= self.requested_batch_size
                    or type(remaining) is not int
                    or remaining < 0
                ):
                    raise ValueError(
                        "Некорректный результат перешифрования."
                    )

                result_text = (
                    f"Ключ назначения: {target_version}. "
                    f"В пакете обработано: {processed}. "
                    f"Осталось на момент подсчёта: {remaining}."
                )

                if remaining == 0:
                    result_text += (
                        " По ответу сервера профилей других версий "
                        "на момент подсчёта не осталось."
                    )
                elif processed == 0:
                    result_text += (
                        " Записи могли быть заняты другими запросами. "
                        "Повторите запуск позднее."
                    )
                else:
                    result_text += (
                        " Для продолжения запустите следующий пакет."
                    )

                self.reencryption_result.setText(result_text)
                reload_page = True

            elif operation == "list":
                if not isinstance(data, list):
                    raise ValueError("Ожидался список ключей.")

                page = data[:self.PAGE_SIZE]
                rows = [prepare_key_row(key) for key in page]

                self.table.setRowCount(len(rows))

                for row_number, values in enumerate(rows):
                    for column, value in enumerate(values):
                        self.table.setItem(
                            row_number,
                            column,
                            QTableWidgetItem(value),
                        )

                    # Метаданные нужны для действий с выбранной строкой
                    self.table.item(row_number, 0).setData(
                        Qt.ItemDataRole.UserRole,
                        page[row_number],
                    )

                self.offset = self.requested_offset
                self.has_next = len(data) > self.PAGE_SIZE
                self.mutation_uncertain = False
                self.table.resizeColumnsToContents()

                page_number = self.offset // self.PAGE_SIZE + 1

                self.message.setText(
                    f"Страница {page_number}. "
                    f"Версий на странице: {len(rows)}."
                )

            else:
                raise ValueError("Неизвестная операция.")

        except (ValueError, TypeError, KeyError, AttributeError):
            if operation in {"create", "activate", "reencrypt"}:
                self.message.setText(
                    "Получен некорректный ответ на изменение. "
                    "Обновите список и журнал перед повторной попыткой."
                )
            else:
                self.message.setText(
                    "Сервер вернул некорректный список ключей."
                )
        finally:
            reply.deleteLater()
            self.update_buttons()

        if reload_page and not self.stopped:
            self.load(0)


    def selected_key(self) -> dict | None:
        """Возвращает метаданные выбранной версии ключа"""
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None

        item = self.table.item(selected[0].row(), 0)
        if item is None:
            return None

        key = item.data(Qt.ItemDataRole.UserRole)
        return key if isinstance(key, dict) else None

    def activate_key(self) -> None:
        """Запрашивает переключение ключа после подтверждения"""
        if (
            self.stopped
            or self.reply is not None
            or self.mutation_uncertain
        ):
            return

        key = self.selected_key()

        if (
            key is None
            or key["used_for_new_profiles"]
            or key["file_status"] != "available"
        ):
            return

        version = key["version"]

        answer = QMessageBox.question(
            self,
            "Переключить ключ шифрования",
            f"Использовать {version} для новых и обновляемых профилей?\n\n"
            "Существующие профили не будут автоматически "
            "перешифрованы. Их прежние ключи необходимо сохранить.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if (
            answer != QMessageBox.StandardButton.Yes
            or self.stopped
            or self.reply is not None
            or self.mutation_uncertain
        ):
            return

        self.operation = "activate"
        self.activation_version = version
        self.mutation_uncertain = True

        self.message.setText(
            f"Переключение ключа на {version}…"
        )

        encoded_version = quote(version, safe="")

        self.reply = self.network.post(
            self.make_request(
                f"/storage-keys/{encoded_version}/activate"
            ),
            QByteArray(),
        )
        self.update_buttons()

    def reencrypt_batch(self) -> None:
        """Запускает один пакет после подтверждения пользователя"""
        if (
            self.stopped
            or self.reply is not None
            or self.mutation_uncertain
        ):
            return

        key = self.selected_key()

        if (
            key is None
            or not key["used_for_new_profiles"]
            or key["file_status"] != "available"
        ):
            return

        version = key["version"]
        batch_size = self.batch_size.value()

        answer = QMessageBox.question(
            self,
            "Перешифровать пакет профилей",
            f"Перешифровать не более {batch_size} профилей "
            f"на ключ {version}?\n\n"
            "Будут выбраны записи других версий. "
            "UUID, содержимое профилей и разрешения сохранятся.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if (
            answer != QMessageBox.StandardButton.Yes
            or self.stopped
            or self.reply is not None
            or self.mutation_uncertain
        ):
            return

        self.operation = "reencrypt"
        self.reencryption_version = version
        self.requested_batch_size = batch_size
        self.mutation_uncertain = True

        self.reencryption_result.setText(
            f"Запрошено перешифрование на {version}, "
            f"не более {batch_size} профилей."
        )
        self.message.setText("Обработка пакета профилей…")

        encoded_version = quote(version, safe="")
        request = self.make_request(
            f"/storage-keys/{encoded_version}/reencrypt"
        )
        request.setTransferTimeout(30_000)
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader,
            "application/json",
        )

        body = json.dumps({
            "batch_size": batch_size,
        }).encode("utf-8")

        self.reply = self.network.post(
            request,
            QByteArray(body),
        )
        self.update_buttons()

    def stop(self) -> None:
        """Очищает данные и отменяет запрос при выходе"""
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)
        self.reencryption_result.clear()
        self.reencryption_version = ""
        self.requested_batch_size = 0

        if self.reply is not None:
            self.reply.abort()

        self.update_buttons()