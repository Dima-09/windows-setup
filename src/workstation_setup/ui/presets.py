"""Панель пресетов управляет только выбором задач."""

from html import escape
from pathlib import Path
from uuid import UUID, uuid4

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.config import SetupError
from ..core.preset_store import load_presets, save_presets
from ..core.presets import (
    DESCRIPTION_LIMIT,
    NAME_LIMIT,
    Preset,
    TaskKey,
    merge_presets,
)
from ..registry import Page


def confirm(parent: QWidget, message: str) -> bool:
    # Имена и идентификаторы из импорта не должны интерпретироваться как HTML.
    message = "<p>" + escape(message).replace("\n", "<br>") + "</p>"
    return (
        QMessageBox.question(
            parent, "Пресеты", message, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        == QMessageBox.Yes
    )


def missing_notice(missing: set[TaskKey]) -> str:
    lines = [f"{module} / {task}"[:120] for module, task in sorted(missing)[:8]]
    if len(missing) > len(lines):
        lines.append(f"…и ещё {len(missing) - len(lines)}")
    return "Недоступные задачи останутся в пресете:\n" + "\n".join(lines)


class PresetEditor(QDialog):
    """Модальный черновик. До сохранения основное окно остаётся без изменений."""

    def __init__(self, panel: "PresetPanel", preset: Preset | None, title: str):
        super().__init__(panel)
        self.panel = panel
        self.preset_id = preset.id if preset else uuid4()
        self.setWindowTitle(title)
        self.resize(510, 460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(preset.name if preset else "")
        self.name.setMaxLength(2 * NAME_LIMIT)  # Qt считает кодовые единицы UTF-16.
        self.description = QLineEdit(preset.description if preset else "")
        self.description.setMaxLength(2 * DESCRIPTION_LIMIT)
        self.description.setPlaceholderText("Необязательно")
        form.addRow("Название", self.name)
        form.addRow("Описание", self.description)
        layout.addLayout(form)
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("Состав пресета", objectName="heading"), 1)
        use_selection = QPushButton("Взять текущий выбор")
        use_selection.setAutoDefault(False)
        use_selection.clicked.connect(lambda: self.set_tasks(panel.selection))
        toolbar.addWidget(use_selection)
        layout.addLayout(toolbar)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        layout.addWidget(self.tree)
        self.items = {}
        for page in panel.pages:
            if page.entries:
                group = QTreeWidgetItem(self.tree, [page.module.title])
                for entry in page.entries:
                    item = QTreeWidgetItem(group, [entry.task.info.name])
                    item.setToolTip(0, escape(entry.task.info.id))
                    self.items[entry.key] = item
        tasks = preset.tasks if preset else panel.selection
        missing = tasks - panel.registered
        if missing:
            group = QTreeWidgetItem(
                self.tree, ["Недоступны · снимите галочку для удаления"]
            )
            for module, task in sorted(missing):
                item = QTreeWidgetItem(group, [f"{module} / {task}"])
                item.setCheckState(0, Qt.Checked)
                self.items[module, task] = item
        self.set_tasks(tasks)
        if self.tree.topLevelItemCount():
            self.tree.topLevelItem(0).setSizeHint(
                0, QSize(0, max(30, self.fontMetrics().height() + 10))
            )
        self.tree.expandAll()
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        save = QPushButton("Сохранить")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        actions.addWidget(save)
        layout.addLayout(actions)
        self.name.selectAll()

    def set_tasks(self, tasks: frozenset[TaskKey]) -> None:
        for key, item in self.items.items():
            if key in self.panel.registered:
                item.setCheckState(0, Qt.Checked if key in tasks else Qt.Unchecked)

    def accept(self) -> None:
        checked = {
            k for k, item in self.items.items() if item.checkState(0) == Qt.Checked
        }
        try:
            preset = Preset(
                self.preset_id,
                self.name.text().strip(),
                self.description.text().strip(),
                frozenset(checked),
            )
            self.panel.save(preset)
        except SetupError as exc:
            QMessageBox.warning(self, "Пресет не сохранён", str(exc))
            return
        super().accept()


class PresetPanel(QWidget):
    applied = Signal(object)

    def __init__(self, path: Path, pages: list[Page]):
        super().__init__()
        self.path = path
        self.pages = pages
        self.registered = {entry.key for page in pages for entry in page.entries}
        self.selection = frozenset()
        self.baseline = None
        self.presets = ()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(QLabel("Пресет", objectName="heading"))
        self.combo = QComboBox()
        self.combo.setPlaceholderText("Выберите пресет")
        self.combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.combo.setMinimumWidth(125)
        self.combo.setMaximumWidth(360)
        row.addWidget(self.combo, 1)
        self.apply_button = QPushButton("Применить")
        self.apply_button.clicked.connect(self.apply)
        row.addWidget(self.apply_button)
        create = QPushButton("Создать")
        create.clicked.connect(lambda: self.edit(None, "Новый пресет"))
        row.addWidget(create)
        more = QPushButton("Ещё")
        more.setObjectName("presetMenu")
        menu = QMenu(more)
        self.edit_action = menu.addAction(
            "Изменить…", lambda: self.edit(self.current, "Изменить пресет")
        )
        self.copy_action = menu.addAction("Дублировать…", self.duplicate)
        self.delete_action = menu.addAction("Удалить…", self.delete)
        menu.addSeparator()
        menu.addAction("Импортировать…", self.import_file)
        self.export_action = menu.addAction(
            "Экспортировать выбранный…", self.export_file
        )
        self.export_all = menu.addAction(
            "Экспортировать все…", lambda: self.export_file(True)
        )
        more.setMenu(menu)
        row.addWidget(more)
        self.status = QLabel(objectName="presetStatus")
        row.addWidget(self.status)
        self.combo.currentIndexChanged.connect(self.update_state)
        self.error = ""
        try:
            self.presets = load_presets(path, missing_ok=True)
        except SetupError as exc:
            self.error = f"Пресеты недоступны ({path}). {exc}"
            self.setDisabled(True)
            self.combo.setPlaceholderText("Ошибка чтения")
        self.populate(None)

    @property
    def current(self) -> Preset | None:
        index = self.combo.currentIndex()
        return self.presets[index] if index >= 0 else None

    def populate(self, select: UUID | None) -> None:
        self.combo.clear()
        for p in self.presets:
            self.combo.addItem(p.name)
            if p.id == select:
                self.combo.setCurrentIndex(self.combo.count() - 1)
        self.update_state()

    def refresh(self, selection: frozenset[TaskKey]) -> None:
        self.selection = selection
        if self.baseline is None:
            self.baseline = selection
        self.update_state()

    def update_state(self) -> None:
        preset = self.current
        for action in (
            self.edit_action,
            self.copy_action,
            self.delete_action,
            self.export_action,
        ):
            action.setEnabled(preset is not None)
        self.export_all.setEnabled(bool(self.presets))
        self.apply_button.setEnabled(preset is not None)
        if preset is None:
            self.combo.setToolTip("")
            self.status.clear()
            return
        available = preset.available(self.registered)
        missing = len(preset.tasks) - len(available)
        tooltip = (
            f"{preset.name}\n{preset.description}\nДоступно задач: {len(available)}"
        )
        self.combo.setToolTip(escape(tooltip.strip()))
        state = "Выбор отличается" if available != self.selection else "Совпадает"
        if missing:
            state += f"\nНедоступно: {missing}"
        self.status.setText(state)

    def apply(self) -> None:
        preset = self.current
        if not preset or not self.isEnabled():
            return
        available = preset.available(self.registered)
        missing = preset.tasks - self.registered
        warnings = []
        if self.selection != self.baseline and self.selection != available:
            warnings.append(
                "Текущий выбор изменён вручную. Его заменят без сохранения."
            )
        if missing:
            warnings.append(missing_notice(missing))
        if warnings:
            question = (
                f"Применить доступные задачи ({len(available)})?"
                if available
                else "Снять все галочки?"
            )
            if not confirm(self, "\n\n".join([*warnings, question])):
                return
        self.baseline = available
        self.applied.emit(available)

    def commit(self, presets: tuple[Preset, ...], select: UUID | None) -> None:
        if load_presets(self.path, missing_ok=True) != self.presets:
            raise SetupError("Файл пресетов изменился. Откройте программу заново.")
        save_presets(self.path, presets)
        self.presets = presets
        self.populate(select)

    def save(self, preset: Preset) -> None:
        updated = {p.id: p for p in self.presets}
        updated[preset.id] = preset
        self.commit(tuple(updated.values()), preset.id)
        if preset.available(self.registered) == self.selection:
            self.baseline = self.selection

    def edit(self, preset: Preset | None, title: str) -> None:
        editor = PresetEditor(self, preset, title)
        editor.exec()
        editor.deleteLater()

    def duplicate(self) -> None:
        copy = self.current.duplicate({p.name.casefold() for p in self.presets})
        self.edit(copy, "Дублировать пресет")

    def delete(self) -> None:
        preset = self.current
        if not confirm(self, f"Удалить пресет «{preset.name}»?"):
            return
        try:
            self.commit(tuple(p for p in self.presets if p != preset), None)
        except SetupError as exc:
            QMessageBox.warning(self, "Пресет не удалён", str(exc))

    def import_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Импорт пресетов", str(self.path.parent), "JSON (*.json)"
        )
        if not filename:
            return
        try:
            incoming = load_presets(Path(filename))
            merged = merge_presets(self.presets, incoming)
            added = merged[len(self.presets) :]
            if not added:
                QMessageBox.information(self, "Пресеты", "Нет новых пресетов.")
                return
            missing = {
                key for p in added for key in p.tasks if key not in self.registered
            }
            if missing and not confirm(
                self, missing_notice(missing) + "\n\nПродолжить импорт?"
            ):
                return
            self.commit(merged, added[0].id)
            QMessageBox.information(
                self, "Пресеты", f"Добавлено пресетов: {len(added)}."
            )
        except SetupError as exc:
            QMessageBox.warning(self, "Ошибка импорта", str(exc))

    def export_file(self, export_all: bool = False) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Экспорт пресетов",
            str(self.path.with_name("VDeploy.presets.json")),
            "JSON (*.json)",
        )
        if not filename:
            return
        path = Path(filename)
        try:
            if path.suffix.lower() != ".json" or path.resolve() == self.path.resolve():
                raise SetupError("Выберите отдельный файл с расширением .json.")
            save_presets(path, self.presets if export_all else (self.current,))
        except (OSError, SetupError) as exc:
            QMessageBox.warning(self, "Ошибка экспорта", str(exc))
