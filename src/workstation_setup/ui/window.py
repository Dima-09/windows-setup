from threading import Event

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QThread, Signal, Slot
from PySide6.QtGui import QColor, QPalette, QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.executor import run_queue
from ..core.task import Status
from .chrome import Backdrop, TaskCheckBox, TaskTabs
from .presets import PresetPanel
from .theme import (
    ACCENT,
    ERROR,
    GAP,
    MUTED,
    RAIL,
    ROW_HEIGHT,
    TEXT,
    TITLE,
    WARNING,
    icon,
)

TAB_ICONS = {"applications": "applications", "printers": "printers", "system": "system"}
STATUS_COLORS = {
    Status.SUCCEEDED: ACCENT, Status.FAILED: ERROR, Status.PARTIAL: WARNING,
    Status.NOT_VERIFIED: WARNING, Status.REBOOT_REQUIRED: WARNING,
    Status.PENDING: MUTED, Status.CANCELLED: MUTED, Status.SKIPPED: MUTED,
}


def symbol(name: str, size: int) -> QLabel:
    label = QLabel()
    label.setPixmap(icon(name + ".svg").pixmap(QSize(size, size), label.devicePixelRatioF()))
    return label


def show_status(label: QLabel, status: Status | None) -> None:
    label.setText(LABEL[status] if status else "")
    palette = label.palette()
    palette.setColor(QPalette.WindowText, QColor(STATUS_COLORS.get(status, TEXT)))
    label.setPalette(palette)


LABEL = {
    Status.PENDING: "Ожидает", Status.RUNNING: "Выполняется", Status.SUCCEEDED: "Подтверждено",
    Status.SKIPPED: "Пропущено", Status.FAILED: "Ошибка", Status.REBOOT_REQUIRED: "Перезагрузка",
    Status.CANCELLED: "Остановлено", Status.NOT_VERIFIED: "Не подтверждено",
    Status.PARTIAL: "Частичный успех",
}


class Worker(QThread):
    update = Signal(object, object)
    summary = Signal(object)
    failure = Signal(str)

    def __init__(self, entries, context, logger, dry, admin, parent):
        super().__init__(parent)
        self.entries = tuple(entries)
        self.context = context
        self.logger = logger
        self.dry = dry
        self.admin = admin
        self.cancel = Event()

    def run(self):
        try:
            results = run_queue(self.entries, self.context, self.cancel, self.update.emit,
                                self.logger, dry_run=self.dry, admin=self.admin)
            self.summary.emit(tuple(results.values()))
        except Exception as exc:
            self.logger.error("Аварийная остановка: %s", type(exc).__name__)
            self.failure.emit("Внутренняя ошибка. Проверьте состояние текущей операции и журнал.")


class TaskPage(QWidget):
    def __init__(self, page, changed):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(GAP, 4, GAP, 0)
        panel = QFrame(objectName="panel")
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(GAP, 10, GAP, 10)
        layout.setSpacing(8)
        buttons = QHBoxLayout()
        buttons.addWidget(symbol("box", 28))
        buttons.addWidget(QLabel(page.module.title, objectName="section"), 1)
        self.rows = {}
        for title, value in (("Выбрать все", True), ("Снять все", False)):
            button = QPushButton(title)
            button.clicked.connect(lambda _, value=value: self.select_all(value))
            buttons.addWidget(button)
        layout.addLayout(buttons)

        content = QWidget(objectName="rows")
        rows = QVBoxLayout(content)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        status_width = max(self.fontMetrics().horizontalAdvance(name) for name in LABEL.values()) + 24
        if page.entries:
            columns = QFrame(objectName="columns")
            headings = QHBoxLayout(columns)
            headings.setContentsMargins(42, 5, 12, 5)
            headings.addWidget(QLabel("Задача", objectName="heading"), 1)
            heading = QLabel("Статус", objectName="heading")
            heading.setFixedWidth(status_width)
            headings.addWidget(heading)
            layout.addWidget(columns)
        for entry in page.entries:
            check = TaskCheckBox(entry.task.info.name)
            check.setChecked(entry.task.info.default_selected)
            check.toggled.connect(changed)
            status = QLabel()
            status.setFixedWidth(status_width)
            frame = QFrame(objectName="row")
            frame.setMinimumHeight(ROW_HEIGHT)
            row = QHBoxLayout(frame)
            row.setContentsMargins(12, 3, 12, 3)
            row.addWidget(check, 1)
            row.addWidget(status)
            rows.addWidget(frame)
            self.rows[entry.key] = (entry, check, status)
        if page.error or not self.rows:
            rows.addStretch()
            rows.addWidget(symbol("warning" if page.error else "empty", 36), 0, Qt.AlignCenter)
            rows.addSpacing(8)
            label = QLabel(page.error or "Каталог пока пуст. Добавьте запись в TOML и откройте программу заново.",
                           objectName="problem" if page.error else "muted")
            label.setTextFormat(Qt.PlainText)
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
            rows.addWidget(label)
        rows.addStretch()
        scroll = QScrollArea()
        scroll.setMinimumHeight(42)
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        if page.entries:
            bar = scroll.verticalScrollBar()
            bar.rangeChanged.connect(lambda _, end: headings.setContentsMargins(
                42, 5, 12 + (bar.sizeHint().width() if end else 0), 5))
        layout.addWidget(scroll)

    def select_all(self, value):
        for _, check, _ in self.rows.values():
            check.setChecked(value)


class Window(QMainWindow):
    def __init__(self, pages, context, logger, log_path, admin):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setWindowIcon(icon("window.ico"))
        screen = self.screen().availableGeometry()
        self.resize(min(1160, screen.width() - 32), min(780, screen.height() - 72))
        self.context, self.logger, self.admin = context, logger, admin
        self.log_path = log_path
        self.worker = None
        self.unsafe = False
        self.config_error = any(page.error for page in pages)
        self._build_layout(pages, screen)
        self._message(f"Журнал: {log_path or 'запись недоступна, запуск заблокирован'}", MUTED if log_path else ERROR)
        if self.presets and self.presets.error:
            self._message(self.presets.error, ERROR)
        if not admin:
            self._message("Для выполнения откройте программу от имени администратора.", WARNING)
        for page in pages:
            if page.error:
                self._message(page.error, ERROR)
                logger.error("%s", page.error)
        self.refresh()

    def _build_layout(self, pages, screen) -> None:
        header = QWidget()
        titles = QVBoxLayout(header)
        titles.setContentsMargins(RAIL + 20, 10, GAP, 12)
        titles.setSpacing(2)
        titles.addWidget(QLabel(TITLE, objectName="title"))
        self.presets = None
        if self.context is not None:
            self.presets = PresetPanel(self.context.root / "presets.json", pages)
            self.presets.applied.connect(self.apply_selection)
            titles.addWidget(self.presets)
        elif screen.height() >= 600:
            subtitle = QLabel("Установка приложений  •  Настройка принтеров  •  Системные параметры",
                              objectName="muted")
            subtitle.setWordWrap(True)
            titles.addWidget(subtitle)
        host = Backdrop(header)
        self.setCentralWidget(host)
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addSpacing(10)
        self.tabs = TaskTabs()
        self.rows = {}
        for page in pages:
            widget = TaskPage(page, self.refresh)
            image = TAB_ICONS.get(page.module.id, "box")
            self.tabs.addTab(widget, icon(image + ".svg"), page.module.title)
            self.rows.update(widget.rows)
        layout.addWidget(self.tabs, 3)

        bottom = QHBoxLayout()
        bottom.setSpacing(0)
        layout.addLayout(bottom, 2)
        rail = QWidget()
        rail.setFixedWidth(RAIL)
        footer = QVBoxLayout(rail)
        footer.setContentsMargins(24, 0, 0, 22)
        footer.addStretch()
        self.count = QLabel(objectName="counter")
        footer.addWidget(self.count)
        bottom.addWidget(rail)
        controls = QVBoxLayout()
        controls.setContentsMargins(GAP, GAP, GAP, GAP)
        controls.setSpacing(7 if screen.height() < 600 else 12)
        bottom.addLayout(controls, 1)
        controls.addLayout(self._actions(screen.width() < 940))
        controls.addWidget(self._progress_panel())
        controls.addWidget(self._journal(), 1)

    def _actions(self, compact: bool) -> QHBoxLayout:
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.preview = QPushButton(icon("preview.svg"), "Предварительная проверка", objectName="action")
        self.start = QPushButton(icon("start.svg"), "Запустить выбранное", objectName="start")
        self.stop = QPushButton(icon("stop.svg"), "Остановить очередь", objectName="stop")
        self.preview.clicked.connect(lambda: self.begin(True))
        self.start.clicked.connect(lambda: self.begin(False))
        self.stop.clicked.connect(self.cancel)
        for button in (self.start, self.preview, self.stop):
            button.setIconSize(QSize(18, 18))
            button.setProperty("compact", compact)
            actions.addWidget(button)
        actions.addStretch()
        return actions

    def _progress_panel(self) -> QFrame:
        progress_panel = QFrame(objectName="progress")
        bars = QVBoxLayout(progress_panel)
        bars.setContentsMargins(12, 9, 12, 9)
        bars.setSpacing(4)
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addWidget(QLabel("Выполнение", objectName="heading"))
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setFormat("%p%   ·   %v из %m")
        self.progress.setMinimumHeight(21)
        line.addWidget(self.progress, 1)
        bars.addLayout(line)
        self.activity = QProgressBar()
        self.activity.setRange(0, 0)
        self.activity.setTextVisible(False)
        self.activity.setFixedHeight(8)
        self.activity.hide()
        bars.addWidget(self.activity)
        return progress_panel

    def _journal(self) -> QFrame:
        journal = QFrame(objectName="panel")
        box = QVBoxLayout(journal)
        box.setContentsMargins(4, 4, 4, 5)
        box.setSpacing(2)
        title = QFrame(objectName="logHeader")
        caption = QHBoxLayout(title)
        caption.setContentsMargins(12, 6, 12, 6)
        caption.addWidget(symbol("journal", 20))
        caption.addWidget(QLabel("Журнал выполнения", objectName="heading"), 1)
        box.addWidget(title)
        self.log = QPlainTextEdit(objectName="log")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(48)
        self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        box.addWidget(self.log, 1)
        return journal

    def _message(self, message: str, color: str = TEXT) -> None:
        self.log.appendPlainText(message)
        cursor = QTextCursor(self.log.document().lastBlock())
        cursor.select(QTextCursor.BlockUnderCursor)
        style = cursor.charFormat()
        style.setForeground(QColor(color))
        cursor.mergeCharFormat(style)

    def selected(self):
        return tuple(entry for entry, check, _ in self.rows.values() if check.isChecked())

    def apply_selection(self, keys):
        if self.worker is not None:
            return
        for key, (_, check, _) in self.rows.items():
            with QSignalBlocker(check):
                check.setChecked(key in keys)
        self.refresh()

    def refresh(self):
        selected = self.selected()
        count = len(selected)
        self.count.setText(f"Выбрано: {count}")
        idle = self.worker is None
        ready = idle and count > 0 and not self.config_error
        self.preview.setEnabled(ready)
        self.start.setEnabled(ready and self.admin and bool(self.log_path) and not self.unsafe)
        self.stop.setEnabled(not idle)
        self.tabs.setEnabled(idle)
        if self.presets:
            self.presets.setEnabled(idle and not self.presets.error)
            self.presets.refresh(frozenset(entry.key for entry in selected))

    def begin(self, dry):
        if not (self.preview if dry else self.start).isEnabled():
            return
        entries = self.selected()
        self.progress.setRange(0, len(entries))
        self.progress.setValue(0)
        for entry, _, label in self.rows.values():
            show_status(label, Status.PENDING if entry in entries else None)
        self.worker = Worker(entries, self.context, self.logger, dry, self.admin, self)
        self.worker.update.connect(self.on_update)
        self.worker.summary.connect(self.on_summary)
        self.worker.failure.connect(self.on_failure)
        self.worker.finished.connect(self.finished)
        self.refresh()
        self.worker.start()

    @Slot(object, object)
    def on_update(self, entry, result):
        text = LABEL[result.status]
        show_status(self.rows[entry.key][2], result.status)
        self._message(f"{entry.task.info.name} — {text}. {result.message}", STATUS_COLORS.get(result.status, TEXT))
        self.activity.setVisible(result.status == Status.RUNNING)
        if result.status != Status.RUNNING:
            self.progress.setValue(self.progress.value() + 1)
        self.unsafe |= result.stop and not self.worker.dry

    @Slot(object)
    def on_summary(self, results):
        counts = {}
        for result in results:
            label = LABEL[result.status]
            counts[label] = counts.get(label, 0) + 1
        self._message("Итог: " + ", ".join(f"{k} — {v}" for k, v in counts.items()))
        if any(result.reboot for result in results):
            self._message("Требуется перезагрузка. Проверьте журнал перед ручной перезагрузкой.", WARNING)
        if self.unsafe:
            self._message("Дальнейший запуск заблокирован. Проверьте процессы и ресурсы перед новой сессией.", ERROR)

    @Slot(str)
    def on_failure(self, detail):
        self.unsafe = True
        self._message(detail, ERROR)

    @Slot()
    def finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.activity.hide()
        self.refresh()

    def cancel(self):
        if self.worker:
            self.worker.cancel.set()
            self.stop.setEnabled(False)
            self._message("Запрошена остановка после текущей задачи.", WARNING)

    def closeEvent(self, event):
        if self.worker:
            event.ignore()
            result = QMessageBox.question(self, "Выполнение задач",
                                          "Остановить очередь после текущей задачи и оставить окно открытым?")
            if result == QMessageBox.StandardButton.Yes:
                self.cancel()
        else:
            super().closeEvent(event)
