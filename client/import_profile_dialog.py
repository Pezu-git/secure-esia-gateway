"""Импорт профиля подписанта из JSON-файла."""

import json
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)


class ImportProfileDialog(QDialog):
    """Проверяет файл и отправляет полный профиль в API."""

    MAX_FILE_BYTES = 2 * 1024 * 1024

    def __init__(self, api_url: str, token: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Импорт профиля из JSON")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(520, 280)

        self.api_url = api_url
        self.token = token
        self.payload: dict | None = None
        self.reply: QNetworkReply | None = None
        self.stopped = False

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_result)

        self.file_path = QLineEdit()
        self.file_path.setReadOnly(True)
        self.file_path.setPlaceholderText("Файл не выбран")

        self.select_button = QPushButton("Выбрать JSON-файл")
        self.select_button.clicked.connect(self.select_file)

        self.summary = QLabel("Выберите файл с вымышленным профилем.")
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)

        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.import_button = self.buttons.button(
            QDialogButtonBox.StandardButton.Save
        )
        self.import_button.setText("Импортировать")
        self.import_button.setEnabled(False)
        self.buttons.button(
            QDialogButtonBox.StandardButton.Cancel
        ).setText("Отмена")

        self.buttons.accepted.connect(self.submit)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.file_path)
        layout.addWidget(self.select_button)
        layout.addWidget(self.summary)
        layout.addWidget(self.message)
        layout.addStretch()
        layout.addWidget(self.buttons)

    def select_file(self) -> None:
        """Читает файл и проверяет основные элементы структуры."""
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Выбрать профиль",
            "",
            "JSON-файлы (*.json)",
        )
        if not filename:
            return

        self.payload = None
        self.import_button.setEnabled(False)
        self.file_path.setText(filename)
        self.summary.setText("")
        self.message.setText("")

        try:
            with Path(filename).open("rb") as source:
                raw = source.read(self.MAX_FILE_BYTES + 1)

            if len(raw) > self.MAX_FILE_BYTES:
                raise ValueError("Размер файла превышает 2 МиБ.")

            data = json.loads(raw.decode("utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("В корне JSON должен быть объект.")

            token_data = data.get("token_data")
            documents = data.get("documentInfo")

            if (
                not isinstance(token_data, dict)
                or not isinstance(data.get("personInfo"), dict)
                or not isinstance(documents, list)
                or any(not isinstance(item, dict) for item in documents)
            ):
                raise ValueError(
                    "Ожидаются token_data, personInfo и массив documentInfo."
                )

            oid = token_data.get("oid")
            if type(oid) is not int or oid <= 0:
                raise ValueError("OID должен быть положительным целым числом.")

            # Проверяем возможность отправки стандартного JSON.
            json.dumps(data, allow_nan=False)

        except OSError:
            self.message.setText("Не удалось прочитать файл.")
            return
        except UnicodeDecodeError:
            self.message.setText("Файл должен быть сохранён в UTF-8.")
            return
        except json.JSONDecodeError:
            self.message.setText("Файл содержит некорректный JSON.")
            return
        except ValueError as error:
            self.message.setText(str(error))
            return

        self.payload = data
        self.summary.setText(
            f"OID: {oid}\n"
            f"Документов: {len(documents)}\n"
            "В хранилище будет передан полный JSON."
        )
        self.import_button.setEnabled(True)

    def submit(self) -> None:
        """Отправляет профиль без удаления дополнительных полей."""
        if self.payload is None or self.reply is not None or self.stopped:
            return

        request = QNetworkRequest(
            QUrl(f"{self.api_url}/profiles/import")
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
            self.payload,
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")

        self.select_button.setEnabled(False)
        self.import_button.setEnabled(False)
        self.message.setText("Загрузка профиля…")
        self.reply = self.network.post(request, QByteArray(body))

    def receive_result(self, reply: QNetworkReply) -> None:
        """Подтверждает импорт или показывает ошибку сервера."""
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
                result = json.loads(bytes(reply.readAll()))
                if not isinstance(result, dict):
                    raise ValueError("Ожидался объект результата.")

                UUID(result["profile_id"])
                if type(result["created"]) is not bool:
                    raise ValueError("Некорректный признак создания.")

                self.accept()
                return

            messages = {
                400: "Профиль не прошёл проверку. Проверьте токены, OID и timestamp.",
                401: "Срок входа истёк. Закройте форму и войдите заново.",
                403: "Нет прав на загрузку профилей.",
                409: "Конфликт обновления. Возможно, сохранён более новый профиль.",
                422: "Сервер отклонил структуру запроса.",
                503: "Хранилище недоступно. Проверьте состояние ключей на сервере.",
            }
            self.message.setText(
                messages.get(
                    status_code,
                    "Не получено подтверждение загрузки. "
                    "Обновите реестр перед повторной попыткой.",
                )
            )
        except (ValueError, TypeError, KeyError, AttributeError):
            self.message.setText(
                "Получен некорректный ответ. Обновите реестр для проверки."
            )
        finally:
            reply.deleteLater()
            if not self.stopped:
                self.select_button.setEnabled(True)
                self.import_button.setEnabled(self.payload is not None)

    def done(self, result: int) -> None:
        """Очищает профиль из памяти диалога и отменяет запрос."""
        self.stopped = True
        self.token = ""
        self.payload = None

        if self.reply is not None:
            self.reply.abort()

        super().done(result)