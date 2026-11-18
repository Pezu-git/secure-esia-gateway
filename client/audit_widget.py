"""Просмотр и экспорт журналов аудита"""

import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils.exceptions import IllegalCharacterError
from openpyxl.utils import get_column_letter

from PySide6.QtCore import (
    QDateTime,
    QIODevice,
    QSaveFile,
    QTimeZone,
    QUrl,
    QUrlQuery,
    Qt
)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QComboBox,
    QFileDialog,
    QMessageBox,
    QCheckBox,
    QDateTimeEdit,
)


ACTION_NAMES = {
    "user.created": "Создание пользователя",
    "user.blocked": "Блокировка пользователя",
    "user.unblocked": "Разблокировка пользователя",
    "user.password_changed": "Смена собственного пароля",

    "profile.created": "Загрузка нового профиля",
    "profile.updated": "Обновление профиля",
    "profile.viewed": "Просмотр содержимого профиля",
    "profile.reencrypted": "Перешифрование профиля",

    "client.created": "Создание сервисного клиента",
    "client.enabled": "Включение сервисного клиента",
    "client.disabled": "Отключение сервисного клиента",
    "client.key_rotated": "Перевыпуск API-ключа",

    "grant.allowed": "Разрешение доступа к профилю",
    "grant.denied": "Запрет доступа к профилю",

    "key.created": "Создание версии ключа",
    "key.activated": "Выбор ключа для новых записей",
    "key.reencrypted": "Перешифрование пакета профилей",
}

RESULT_NAMES = {
    "success": "Успешно",
    "profile_access_denied": "Нет доступа к профилю",
    "section_access_denied": "Разделы не разрешены",
    "profile_missing": "Профиль не найден",
    "storage_error": "Ошибка хранилища",
}


JOURNAL_PATHS = {
    "users": "/audit",
    "profiles": "/audit/profiles",
    "exchange": "/audit/exchange",
    "service_clients": "/audit/service-clients",
    "profile_grants": "/audit/profile-grants",
    "storage_keys": "/audit/storage-keys",
}


JOURNAL_COLUMNS = {
    "users": [
        ("id", "ID"),
        ("created_at", "Время (UTC)"),
        ("action", "Действие"),
        ("actor_id", "ID инициатора"),
        ("target_user_id", "ID пользователя"),
    ],
    "profiles": [
        ("id", "ID"),
        ("created_at", "Время (UTC)"),
        ("action", "Действие"),
        ("actor_id", "ID инициатора"),
        ("profile_id", "UUID профиля"),
    ],
    "exchange": [
        ("id", "ID"),
        ("created_at", "Время (UTC)"),
        ("client_id", "UUID клиента"),
        ("profile_id", "UUID профиля"),
        ("requested_sections", "Запрошенные разделы"),
        ("result", "Результат"),
        ("http_status", "HTTP-статус"),
    ],
    "service_clients": [
        ("id", "ID"),
        ("created_at", "Время (UTC)"),
        ("action", "Действие"),
        ("actor_id", "ID инициатора"),
        ("client_id", "UUID клиента"),
    ],
    "profile_grants": [
        ("id", "ID"),
        ("created_at", "Время (UTC)"),
        ("action", "Действие"),
        ("actor_id", "ID инициатора"),
        ("client_id", "UUID клиента"),
        ("profile_id", "UUID профиля"),
    ],
    "storage_keys": [
        ("id", "ID"),
        ("created_at", "Время (UTC)"),
        ("action", "Действие"),
        ("actor_id", "ID инициатора"),
        ("key_version", "Версия ключа"),
    ],
}


def format_event_value(field: str, value) -> str:
    """Подготавливает значение события для отображения."""
    if field == "created_at":
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError("Отсутствует часовой пояс.")
        return timestamp.astimezone(timezone.utc).strftime(
            "%d.%m.%Y %H:%M:%S"
        )

    if field == "action":
        return ACTION_NAMES.get(value, value)

    if field == "result":
        return RESULT_NAMES.get(value, value)

    if field == "requested_sections":
        if (
            not isinstance(value, list)
            or any(not isinstance(section, str) for section in value)
        ):
            raise ValueError("Некорректный список разделов.")
        return ", ".join(value)

    return str(value)


class AuditWidget(QWidget):
    """Загружает страницы журнала через API"""

    PAGE_SIZE = 50

    def __init__(self, api_url: str, token: str, parent=None) -> None:
        super().__init__(parent)
        self.api_url = api_url
        self.token = token
        self.offset = 0
        self.requested_offset = 0
        # Выбранный период запросов
        self.applied_period: dict[str, str] = {}
        # Параметры выполняемого запр.
        self.requested_period: dict[str, str] = {}
        # Период успешно загруженной страницы. для экспорта
        self.loaded_period: dict[str, str] = {}

        self.has_next = False
        self.stopped = False
        self.reply: QNetworkReply | None = None
        self.export_request: tuple[str, str, dict[str, str]] | None = None

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.receive_events)

        self.journal_kind = QComboBox()
        self.journal_kind.addItem("Действия с пользователями", "users")
        self.journal_kind.addItem("Операции с профилями", "profiles")
        self.journal_kind.addItem(
            "Обмен с сервисными клиентами",
            "exchange",
        )
        self.journal_kind.addItem(
            "Управление сервисными клиентами",
            "service_clients",
        )
        self.journal_kind.addItem(
            "Изменения доступа к профилям",
            "profile_grants",
        )
        self.journal_kind.addItem(
            "Управление ключами хранилища",
            "storage_keys",
        )

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Время (UTC)", "Действие", "ID инициатора", "Объект"]
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.horizontalHeader().setStretchLastSection(True)


        self.message = QLabel()
        self.refresh_button = QPushButton("Обновить")
        self.export_button = QPushButton("Экспорт страницы в Excel")
        self.export_period_button = QPushButton("Экспорт периода в Excel")
        self.export_period_button.clicked.connect(self.export_period)
        self.previous_button = QPushButton("Назад")
        self.next_button = QPushButton("Далее")
        self.journal_kind.currentIndexChanged.connect(
            lambda: self.load(0)
        )
        # Обновление начинает просмотр с последних событий.
        self.refresh_button.clicked.connect(lambda: self.load(0))
        self.export_button.clicked.connect(self.export_page)
        self.previous_button.clicked.connect(
            lambda: self.load(max(0, self.offset - self.PAGE_SIZE))
        )
        self.next_button.clicked.connect(
            lambda: self.load(self.offset + self.PAGE_SIZE)
        )

        # Период.
        self.period_enabled = QCheckBox("Ограничить период, UTC")
        self.period_start = QDateTimeEdit()
        self.period_end = QDateTimeEdit()

        for editor in (self.period_start, self.period_end):
            editor.setTimeZone(QTimeZone(b"UTC"))
            editor.setDisplayFormat("dd.MM.yyyy HH:mm:ss")
            editor.setCalendarPopup(True)
            editor.setKeyboardTracking(False)

        now = QDateTime.currentDateTimeUtc()
        now = now.addMSecs(-now.time().msec())

        self.period_start.setDateTime(now.addDays(-1))
        self.period_end.setDateTime(now)

        self.apply_period_button = QPushButton("Применить")
        self.reset_period_button = QPushButton("Сбросить")

        self.apply_period_button.clicked.connect(self.apply_period)
        self.reset_period_button.clicked.connect(self.reset_period)
        self.period_enabled.toggled.connect(self.update_buttons)

        period_controls = QHBoxLayout()
        period_controls.addWidget(self.period_enabled)
        period_controls.addWidget(QLabel("С:"))
        period_controls.addWidget(self.period_start)
        period_controls.addWidget(QLabel("До, не включая:"))
        period_controls.addWidget(self.period_end)
        period_controls.addWidget(self.apply_period_button)
        period_controls.addWidget(self.reset_period_button)

        self.period_status = QLabel("Период не ограничен.")
        self.period_status.setTextFormat(Qt.TextFormat.PlainText)
        self.period_status.setWordWrap(True)

        period_hint = QLabel(
            "Изменения полей вступают в силу после нажатия «Применить». "
            "Все границы указаны в UTC."
        )
        period_hint.setWordWrap(True)

        buttons = QHBoxLayout()
        buttons.addWidget(self.refresh_button)
        buttons.addWidget(self.export_button)
        buttons.addWidget(self.export_period_button)
        buttons.addStretch()
        buttons.addWidget(self.previous_button)
        buttons.addWidget(self.next_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.journal_kind)
        # период
        layout.addLayout(period_controls)
        layout.addWidget(period_hint)
        layout.addWidget(self.period_status)

        layout.addWidget(self.table)
        layout.addWidget(self.message)
        layout.addLayout(buttons)

        self.load(0)

    def update_buttons(self) -> None:
        """Обновляет доступность кнопок загрузки."""
        idle = self.reply is None and not self.stopped
        self.export_period_button.setEnabled(
            idle and bool(self.applied_period)
        )
        self.export_button.setEnabled(
            idle and self.table.rowCount() > 0
        )
        self.journal_kind.setEnabled(idle)
        self.refresh_button.setEnabled(idle)
        self.previous_button.setEnabled(idle and self.offset > 0)
        self.next_button.setEnabled(idle and self.has_next)

        self.period_enabled.setEnabled(idle)
        self.apply_period_button.setEnabled(idle)
        self.reset_period_button.setEnabled(idle)
        edit_period = idle and self.period_enabled.isChecked()
        self.period_start.setEnabled(edit_period)
        self.period_end.setEnabled(edit_period)

    def load(self, offset: int) -> None:
        """Загружает страницу с периодом"""
        if self.reply is not None or self.stopped:
            return

        self.requested_offset = offset
        self.requested_period = dict(self.applied_period)
        self.has_next = False

        path = JOURNAL_PATHS[self.journal_kind.currentData()]
        url = QUrl(f"{self.api_url}{path}")

        query = QUrlQuery()
        query.addQueryItem("offset", str(offset))
        query.addQueryItem("limit", str(self.PAGE_SIZE + 1))

        for name, value in self.requested_period.items():
            query.addQueryItem(name, value)

        url.setQuery(query)

        request = QNetworkRequest(url)
        request.setTransferTimeout(10_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        if self.requested_period:
            self.period_status.setText(
                "Период запроса: "
                f"{self.requested_period['start_at']} включительно — "
                f"{self.requested_period['end_at']} не включая."
            )
        else:
            self.period_status.setText("Период не ограничен.")

        self.table.setRowCount(0)
        self.loaded_period = {}
        self.message.setText("Загрузка журнала…")
        self.reply = self.network.get(request)
        self.update_buttons()

    def receive_events(self, reply: QNetworkReply) -> None:
        """Загружает события выбранного журнала"""
        if self.export_request is not None:
            self.receive_period_export(reply)
            return
        self.reply = None

        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )
            if status_code in {401, 403}:
                self.table.setRowCount(0)
                if status_code == 401:
                    self.message.setText("Срок входа истёк. Войдите заново.")
                else:
                    self.message.setText("Нет прав на просмотр журнала.")
                return

            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.message.setText(
                    f"Не удалось загрузить журнал: {reply.errorString()}"
                )
                return

            events = json.loads(bytes(reply.readAll()))
            if not isinstance(events, list):
                raise ValueError("Ожидался список событий.")

            columns = JOURNAL_COLUMNS[self.journal_kind.currentData()]
            rows = []

            for event in events[:self.PAGE_SIZE]:
                if not isinstance(event, dict):
                    raise ValueError("Некорректное событие.")

                rows.append([
                    format_event_value(field, event[field])
                    for field, title in columns
                ])

            self.table.setRowCount(0)
            self.table.setColumnCount(len(columns))
            self.table.setHorizontalHeaderLabels(
                [title for field, title in columns]
            )
            self.table.setRowCount(len(rows))

            for row_number, values in enumerate(rows):
                for column, value in enumerate(values):
                    self.table.setItem(
                        row_number,
                        column,
                        QTableWidgetItem(value),
                    )

            self.offset = self.requested_offset
            self.loaded_period = dict(self.requested_period)
            self.has_next = len(events) > self.PAGE_SIZE
            self.table.resizeColumnsToContents()

            page_number = self.offset // self.PAGE_SIZE + 1
            self.message.setText(
                f"Страница {page_number}. Событий на странице: {len(rows)}."
            )
        except (ValueError, TypeError, KeyError, AttributeError):
            self.message.setText("Сервер вернул некорректные события.")
        finally:
            reply.deleteLater()
            self.update_buttons()

    def export_page(self) -> None:
        """Сохраняет показанную страницу журнала"""
        if self.reply is not None or self.stopped or not self.table.rowCount():
            return

        page_number = self.offset // self.PAGE_SIZE + 1
        journal_code = self.journal_kind.currentData()
        columns = JOURNAL_COLUMNS[journal_code]
        headers = [title for _, title in columns]

        rows = []
        for row in range(self.table.rowCount()):
            values = []
            for column in range(len(headers)):
                item = self.table.item(row, column)
                values.append(item.text() if item is not None else "")
            rows.append(values)

        self.save_audit_workbook(
            suggested_name=f"audit_{journal_code}_page_{page_number}.xlsx",
            headers=headers,
            rows=rows,
            metadata=[
                ("Журнал", self.journal_kind.currentText()),
                ("Номер страницы", page_number),
                ("Количество событий", len(rows)),
                ("Область выгрузки", "Текущая страница журнала"),
                (
                    "Начало, UTC, включительно",
                    self.loaded_period.get("start_at", "Не ограничено"),
                ),
                (
                    "Конец, UTC, не включая",
                    self.loaded_period.get("end_at", "Не ограничено"),
                ),
                ("Часовой пояс событий", "UTC"),
            ],
        )

    def save_audit_workbook(
            self,
            *,
            suggested_name: str,
            headers: list[str],
            rows: list[list[str]],
            metadata: list[tuple[str, str | int]],
    ) -> None:
        """Записывает страницу или полную выгрузку в Excel"""
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить журнал",
            suggested_name,
            "Книга Excel (*.xlsx)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename or self.stopped:
            self.message.setText("Сохранение отменено.")
            return

        path = Path(filename)
        if path.suffix.lower() != ".xlsx":
            path = Path(str(path) + ".xlsx")

        try:
            if path.exists():
                answer = QMessageBox.question(
                    self,
                    "Заменить файл",
                    f"Заменить существующий файл?\n{path.name}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    self.message.setText("Сохранение отменено.")
                    return

            if self.stopped:
                return

            workbook = Workbook()
            try:
                sheet = workbook.active
                sheet.title = "События"
                sheet.append(headers)

                for cell in sheet[1]:
                    cell.font = Font(bold=True)

                # Явный тип строки сохраняет значения Excel как текст.
                for row_number, values in enumerate(rows, start=2):
                    for column, value in enumerate(values, start=1):
                        cell = sheet.cell(row_number, column, value)
                        cell.data_type = "s"

                sheet.freeze_panes = "A2"
                sheet.auto_filter.ref = sheet.dimensions
                widths = [12, 24] + [42] * (len(headers) - 2)
                for column, width in enumerate(widths, start=1):
                    sheet.column_dimensions[get_column_letter(column)].width = width

                info = workbook.create_sheet("Параметры отчёта")
                info.append(["Параметр", "Значение"])
                for name, value in metadata:
                    info.append([name, value])
                    if isinstance(value, str):
                        info.cell(info.max_row, 2).data_type = "s"

                info.append([
                    "Файл сформирован, UTC",
                    datetime.now(timezone.utc).strftime("%d.%m.%Y %H:%M:%S"),
                ])
                info.column_dimensions["A"].width = 38
                info.column_dimensions["B"].width = 70
                info["A1"].font = Font(bold=True)
                info["B1"].font = Font(bold=True)

                with BytesIO() as buffer:
                    workbook.save(buffer)
                    content = buffer.getvalue()
            finally:
                workbook.close()

            output = QSaveFile(str(path))
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())

            if output.write(content) != len(content):
                output.cancelWriting()
                raise OSError("Не удалось записать файл полностью.")

            if not output.commit():
                raise OSError(output.errorString())

        except (OSError, ValueError, IllegalCharacterError):
            self.message.setText(
                "Не удалось сохранить отчёт. Проверьте папку "
                "и закройте файл, если он открыт в Excel."
            )
            return

        self.message.setText(f"Отчёт сохранён: {path}")

    def apply_period(self) -> None:
        """Применяет введенный период и открывает 1-ю страницу"""
        if self.stopped or self.reply is not None:
            return

        period = {}

        if self.period_enabled.isChecked():
            for editor in (self.period_start, self.period_end):
                editor.interpretText()

                if not editor.hasAcceptableInput():
                    self.message.setText(
                        "Введите корректные дату и время."
                    )
                    return

            start = self.period_start.dateTime().toUTC()
            end = self.period_end.dateTime().toUTC()

            if (
                not start.isValid()
                or not end.isValid()
                or start.toMSecsSinceEpoch() >= end.toMSecsSinceEpoch()
            ):
                self.message.setText(
                    "Начало периода должно быть раньше конца."
                )
                return

            period = {
                "start_at": start.toString(Qt.DateFormat.ISODate),
                "end_at": end.toString(Qt.DateFormat.ISODate),
            }

        self.applied_period = period
        self.load(0)

    def reset_period(self) -> None:
        """Снимает ограничение периода"""
        if self.stopped or self.reply is not None:
            return

        self.period_enabled.setChecked(False)
        self.applied_period = {}
        self.load(0)

    def export_period(self) -> None:
        """Запрашивает все события журнала за применённый период."""
        if self.stopped or self.reply is not None or not self.applied_period:
            return

        journal_code = self.journal_kind.currentData()
        journal_title = self.journal_kind.currentText()
        period = dict(self.applied_period)

        query = QUrlQuery()
        query.addQueryItem("journal_kind", journal_code)
        query.addQueryItem("start_at", period["start_at"])
        query.addQueryItem("end_at", period["end_at"])

        url = QUrl(f"{self.api_url}/audit/export")
        url.setQuery(query)

        request = QNetworkRequest(url)
        request.setTransferTimeout(30_000)
        request.setRawHeader(
            b"Authorization",
            f"Bearer {self.token}".encode("utf-8"),
        )

        self.export_request = (journal_code, journal_title, period)
        self.message.setText("Получение событий за период…")
        self.reply = self.network.get(request)
        self.update_buttons()

    def receive_period_export(self, reply: QNetworkReply) -> None:
        """Проверяет полную выгрузку и предлагает сохранить её."""
        try:
            if self.stopped:
                return

            status_code = reply.attribute(
                QNetworkRequest.Attribute.HttpStatusCodeAttribute
            )

            if (
                status_code != 200
                or reply.error() != QNetworkReply.NetworkError.NoError
            ):
                messages = {
                    401: "Сеанс недействителен. Войдите заново.",
                    403: "Нет прав на выгрузку журнала.",
                    413: "В периоде больше 10 000 событий. Сузьте период.",
                }
                self.message.setText(
                    messages.get(status_code, "Не удалось получить выгрузку.")
                )
                return

            journal_code, journal_title, period = self.export_request
            data = json.loads(bytes(reply.readAll()))

            if not isinstance(data, dict):
                raise ValueError("Ожидался объект выгрузки.")

            events = data["events"]
            count = data["event_count"]
            if (
                data["journal_kind"] != journal_code
                or not isinstance(events, list)
                or type(count) is not int
                or count != len(events)
                or count > 10_000
            ):
                raise ValueError("Некорректные параметры выгрузки.")

            # Сравниваем моменты времени, чтобы Z и +00:00 были равнозначны.
            for name in ("start_at", "end_at"):
                returned = datetime.fromisoformat(
                    data[name].replace("Z", "+00:00")
                )
                requested = datetime.fromisoformat(
                    period[name].replace("Z", "+00:00")
                )
                if returned != requested:
                    raise ValueError("Сервер вернул другой период.")

            columns = JOURNAL_COLUMNS[journal_code]
            headers = [title for _, title in columns]
            rows = []

            for event in events:
                if not isinstance(event, dict):
                    raise ValueError("Некорректное событие.")
                rows.append([
                    format_event_value(field, event[field])
                    for field, _ in columns
                ])

            exported_at = format_event_value("created_at", data["exported_at"])

            self.save_audit_workbook(
                suggested_name=f"audit_{journal_code}_period.xlsx",
                headers=headers,
                rows=rows,
                metadata=[
                    ("Журнал", journal_title),
                    ("Область выгрузки", "Все события выбранного периода"),
                    ("Количество событий", count),
                    ("Начало, UTC, включительно", period["start_at"]),
                    ("Конец, UTC, не включая", period["end_at"]),
                    ("Снимок сформирован сервером, UTC", exported_at),
                    ("Часовой пояс событий", "UTC"),
                ],
            )

        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            self.message.setText("Сервер вернул некорректную выгрузку.")
        finally:
            self.export_request = None
            self.reply = None
            reply.deleteLater()
            self.update_buttons()

    def stop(self) -> None:
        """Отменяет загрузку и очищает данные при выходе."""
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)

        if self.reply is not None:
            self.reply.abort()