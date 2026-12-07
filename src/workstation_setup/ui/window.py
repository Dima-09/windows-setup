from threading import Event

from PySide6.QtCore import QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from ..core.executor import run_queue
from ..core.task import Status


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
        layout = QVBoxLayout(self)
        buttons = QHBoxLayout()
        self.rows = {}
        for title, value in (("Выбрать все", True), ("Снять все", False)):
            button = QPushButton(title)
            button.clicked.connect(lambda _, value=value: self.select_all(value))
            buttons.addWidget(button)
        buttons.addStretch()
        layout.addLayout(buttons)
        content = QWidget()
        rows = QVBoxLayout(content)
        for entry in page.entries:
            check = QCheckBox(entry.task.info.name)
            check.setChecked(entry.task.info.default_selected)
            check.toggled.connect(changed)
            status = QLabel()
            row = QHBoxLayout()
            row.addWidget(check, 1)
            row.addWidget(status)
            rows.addLayout(row)
            self.rows[entry.key] = (entry, check, status)
        if page.error or not self.rows:
            label = QLabel(page.error or "Каталог пока пуст. Добавьте запись в TOML и откройте программу заново.")
            label.setWordWrap(True)
            rows.addWidget(label)
        rows.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        layout.addWidget(scroll)

    def select_all(self, value):
        for _, check, _ in self.rows.values():
            check.setChecked(value)


class Window(QMainWindow):
    def __init__(self, pages, context, logger, log_path, admin):
        super().__init__()
        self.setWindowTitle("Workstation Setup")
        self.resize(850, 580)
        self.context, self.logger, self.admin = context, logger, admin
        self.log_path = log_path
        self.worker = None
        self.unsafe = False
        self.config_error = any(page.error for page in pages)
        host = QWidget()
        self.setCentralWidget(host)
        layout = QVBoxLayout(host)
        self.tabs = QTabWidget()
        self.rows = {}
        for page in pages:
            widget = TaskPage(page, self.refresh)
            self.tabs.addTab(widget, page.module.title)
            self.rows.update(widget.rows)
        layout.addWidget(self.tabs, 2)
        actions = QHBoxLayout()
        self.count = QLabel()
        actions.addWidget(self.count)
        actions.addStretch()
        self.preview = QPushButton("Предварительная проверка")
        self.start = QPushButton("Запустить выбранное")
        self.stop = QPushButton("Остановить очередь")
        self.preview.clicked.connect(lambda: self.begin(True))
        self.start.clicked.connect(lambda: self.begin(False))
        self.stop.clicked.connect(self.cancel)
        for button in (self.preview, self.start, self.stop):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.activity = QProgressBar()
        self.activity.setRange(0, 0)
        self.activity.hide()
        layout.addWidget(self.progress)
        layout.addWidget(self.activity)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log, 1)
        self.log.appendPlainText(f"Журнал: {log_path or 'запись недоступна, запуск заблокирован'}")
        if not admin:
            self.log.appendPlainText("Для выполнения откройте программу от имени администратора.")
        for page in pages:
            if page.error:
                self.log.appendPlainText(page.error)
                logger.error("%s", page.error)
        self.refresh()

    def selected(self):
        return tuple(entry for entry, check, _ in self.rows.values() if check.isChecked())

    def refresh(self):
        count = len(self.selected())
        self.count.setText(f"Выбрано: {count}")
        idle = self.worker is None
        ready = idle and count > 0 and not self.config_error
        self.preview.setEnabled(ready)
        self.start.setEnabled(ready and self.admin and bool(self.log_path) and not self.unsafe)
        self.stop.setEnabled(not idle)
        self.tabs.setEnabled(idle)

    def begin(self, dry):
        if not (self.preview if dry else self.start).isEnabled():
            return
        entries = self.selected()
        self.progress.setRange(0, len(entries))
        self.progress.setValue(0)
        for entry, _, label in self.rows.values():
            label.setText(LABEL[Status.PENDING] if entry in entries else "")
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
        self.rows[entry.key][2].setText(text)
        self.log.appendPlainText(f"{entry.task.info.name} — {text}. {result.message}")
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
        self.log.appendPlainText("Итог: " + ", ".join(f"{k} — {v}" for k, v in counts.items()))
        if any(result.reboot for result in results):
            self.log.appendPlainText("Требуется перезагрузка. Проверьте журнал перед ручной перезагрузкой.")
        if self.unsafe:
            self.log.appendPlainText("Дальнейший запуск заблокирован. Проверьте процессы и ресурсы перед новой сессией.")

    @Slot(str)
    def on_failure(self, detail):
        self.unsafe = True
        self.log.appendPlainText(detail)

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
            self.log.appendPlainText("Запрошена остановка после текущей задачи.")

    def closeEvent(self, event):
        if self.worker:
            event.ignore()
            result = QMessageBox.question(self, "Выполнение задач",
                                          "Остановить очередь после текущей задачи и оставить окно открытым?")
            if result == QMessageBox.StandardButton.Yes:
                self.cancel()
        else:
            super().closeEvent(event)
