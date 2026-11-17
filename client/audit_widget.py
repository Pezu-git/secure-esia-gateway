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
        """Сохраняет показанную страницу журнала в Excel"""
        if self.reply is not None or self.stopped:
            return

        if self.table.rowCount() == 0:
            return

        page_number = self.offset // self.PAGE_SIZE + 1
        journal_code = self.journal_kind.currentData()
        export_period = dict(self.loaded_period)
        suggested_name = f"audit_{journal_code}_page_{page_number}.xlsx"

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить страницу журнала",
            suggested_name,
            "Книга Excel (*.xlsx)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return

        path = Path(filename)
        if path.suffix.lower() != ".xlsx":
            path = Path(str(path) + ".xlsx")

        if path.exists():
            answer = QMessageBox.question(
                self,
                "Заменить файл",
                f"Файл {path.name} уже существует. Заменить его?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        if self.stopped:
            return

        try:
            workbook = Workbook()
            events_sheet = workbook.active
            events_sheet.title = "События"

            # Все значения таблицы сохраняем как текст,
            # включая строки, начинающиеся со знака равенства
            for column in range(self.table.columnCount()):
                header = self.table.horizontalHeaderItem(column)
                cell = events_sheet.cell(
                    row=1,
                    column=column + 1,
                    value=header.text() if header is not None else "",
                )
                cell.data_type = "s"
                cell.font = Font(bold=True)

            for row in range(self.table.rowCount()):
                for column in range(self.table.columnCount()):
                    item = self.table.item(row, column)
                    cell = events_sheet.cell(
                        row=row + 2,
                        column=column + 1,
                        value=item.text() if item is not None else "",
                    )
                    cell.data_type = "s"

            events_sheet.freeze_panes = "A2"
            events_sheet.auto_filter.ref = events_sheet.dimensions

            widths = [12, 24] + [42] * (self.table.columnCount() - 2)
            for column_number, width in enumerate(widths, start=1):
                column_letter = get_column_letter(column_number)
                events_sheet.column_dimensions[column_letter].width = width

            info_sheet = workbook.create_sheet("Параметры отчёта")
            info_sheet.append(["Параметр", "Значение"])
            info_sheet.append(["Журнал", self.journal_kind.currentText()])
            info_sheet.append(["Номер страницы", page_number])
            info_sheet.append(["Количество событий", self.table.rowCount()])
            info_sheet.append([
                "Сформирован, UTC",
                datetime.now(timezone.utc).strftime("%d.%m.%Y %H:%M:%S"),
            ])
            info_sheet.append(["Часовой пояс событий", "UTC"])
            info_sheet.append([
                "Область выгрузки",
                "Только текущая страница журнала, показанная в приложении.",
            ])
            info_sheet.append([
                "Начало, UTC, включительно",
                export_period.get("start_at", "Не ограничено"),
            ])
            info_sheet.append([
                "Конец, UTC, не включая",
                export_period.get("end_at", "Не ограничено"),
            ])
            info_sheet.column_dimensions["A"].width = 26
            info_sheet.column_dimensions["B"].width = 70
            info_sheet["A1"].font = Font(bold=True)
            info_sheet["B1"].font = Font(bold=True)
            info_sheet["B7"].alignment = Alignment(wrap_text=True)
            info_sheet.row_dimensions[7].height = 32

            with BytesIO() as buffer:
                workbook.save(buffer)
                content = buffer.getvalue()
            workbook.close()

            # Записываем через временный файл с последующим commit.
            output = QSaveFile(str(path))
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())

            if output.write(content) != len(content):
                output.cancelWriting()
                raise OSError("Не удалось записать файл полностью.")

            if not output.commit():
                raise OSError(output.errorString())

        except (OSError, ValueError, IllegalCharacterError):
            QMessageBox.warning(
                self,
                "Ошибка экспорта",
                "Не удалось сохранить отчёт. Проверьте путь, доступ к папке "
                "и закройте файл, если он открыт в Excel.",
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

    def stop(self) -> None:
        """Отменяет загрузку и очищает данные при выходе."""
        self.stopped = True
        self.token = ""
        self.table.setRowCount(0)

        if self.reply is not None:
            self.reply.abort()