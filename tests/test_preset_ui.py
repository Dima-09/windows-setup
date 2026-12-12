import logging
import os
from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton

from workstation_setup.core.config import Info
from workstation_setup.core.preset_store import load_presets, save_presets
from workstation_setup.core.presets import Preset
from workstation_setup.core.task import Context, Entry
from workstation_setup.registry import Module, Page
from workstation_setup.ui.presets import PresetEditor
from workstation_setup.ui.window import Window

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def make_window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    windows = []
    root = tmp_path / "Носитель 1"
    root.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    monkeypatch.setattr(QMessageBox, "information", Mock())
    monkeypatch.setattr(QMessageBox, "question", Mock(return_value=QMessageBox.No))

    def build(title="Прежнее имя"):
        pages = []
        for module in ("applications", "printers", "system", "future"):
            entry = Entry(
                module, Mock(info=Info("one", title, module == "applications"))
            )
            pages.append(Page(Module(module, module, "items", None), (entry,)))
        window = Window(
            pages, Context(root, Mock()), logging.getLogger(), root / "log", True
        )
        windows.append(window)
        return window

    yield build
    for window in windows:
        window.close()
        window.deleteLater()
    app.processEvents()


def test_editor_lifecycle(make_window, monkeypatch):
    window = make_window()
    panel = window.presets
    window.tabs.widget(1).select_all(True)
    editor = PresetEditor(panel, None, "Создать")
    editor.name.setText("Первый")
    editor.description.setText("С печатью")
    editor.accept()
    original = panel.current
    assert original.tasks == {("applications", "one"), ("printers", "one")}
    assert load_presets(panel.path) == (original,)

    window.tabs.widget(2).select_all(True)
    assert "отличается" in panel.status.text()
    assert load_presets(panel.path) == (original,)
    editor = PresetEditor(panel, original, "Изменить")
    editor.name.setText("Второй")
    editor.set_tasks(panel.selection)
    editor.items[("printers", "one")].setCheckState(0, Qt.Unchecked)
    editor.accept()
    changed = panel.current
    assert changed.id == original.id and changed.name == "Второй"
    assert changed.tasks == {("applications", "one"), ("system", "one")}
    assert len(window.selected()) == 3
    assert load_presets(panel.path) == (changed,)

    monkeypatch.setattr(PresetEditor, "exec", PresetEditor.accept)
    panel.copy_action.trigger()
    copy = panel.current
    assert copy.id != changed.id and copy.tasks == changed.tasks
    assert copy.description == "С печатью"
    panel.delete_action.trigger()
    assert load_presets(panel.path) == (changed, copy)
    QMessageBox.question.return_value = QMessageBox.Yes
    panel.delete_action.trigger()
    assert load_presets(panel.path) == (changed,)
    assert panel.current is None


def test_apply_selection_only_and_protect_manual_edits(make_window, monkeypatch):
    queue = Mock()
    monkeypatch.setattr("workstation_setup.ui.window.run_queue", queue)
    first = make_window()
    a = Preset(uuid4(), "А", "", frozenset({("printers", "one"), ("system", "one")}))
    b = Preset(uuid4(), "Б", "", frozenset({("future", "one")}))
    save_presets(first.presets.path, (a, b))
    window = make_window("Новое имя")
    panel = window.presets
    panel.combo.setCurrentIndex(0)
    assert window.selected()[0].module == "applications"
    panel.apply_button.click()
    assert [e.module for e in window.selected()] == ["printers", "system"]
    assert window.count.text() == "Выбрано: 2"
    assert window.start.isEnabled()
    window.tabs.widget(1).select_all(False)
    assert "отличается" in panel.status.text()
    panel.combo.setCurrentIndex(1)
    panel.apply_button.click()
    QMessageBox.question.assert_called_once()
    assert [e.module for e in window.selected()] == ["system"]
    QMessageBox.question.return_value = QMessageBox.Yes
    panel.apply_button.click()
    assert [e.module for e in window.selected()] == ["future"]
    assert load_presets(panel.path) == (a, b)
    assert window.worker is None
    assert not window.context.processes.mock_calls
    queue.assert_not_called()
    for entry, _, _ in window.rows.values():
        assert not entry.task.mock_calls
    window.worker = Mock()
    window.refresh()
    assert not panel.isEnabled()
    window.worker = None


def test_import_unknown_export_and_preserve_on_edit(make_window, tmp_path, monkeypatch):
    window = make_window()
    panel = window.presets
    missing = ("legacy", "lost")
    known = ("printers", "one")
    original = Preset(uuid4(), "Перенос", "", frozenset({missing, known}))
    source, target = tmp_path / "other.json", tmp_path / "export.json"
    save_presets(source, (original,))
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", Mock(return_value=(str(source), ""))
    )
    panel.import_file()
    assert not panel.path.exists()
    QMessageBox.question.return_value = QMessageBox.Yes
    panel.import_file()
    assert panel.current == original
    assert "Недоступно" in panel.status.text()
    panel.apply_button.click()
    assert "lost" in QMessageBox.question.call_args.args[2]
    assert [e.key for e in window.selected()] == [known]
    editor = PresetEditor(panel, original, "Изменить")
    editor.set_tasks(frozenset())
    editor.accept()
    assert panel.current.tasks == {missing}
    panel.save(Preset(uuid4(), "Другой", "", frozenset()))
    panel.combo.setCurrentIndex(0)
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", Mock(return_value=(str(target), ""))
    )
    panel.export_action.trigger()
    assert load_presets(target) == (panel.current,)
    panel.export_all.trigger()
    assert load_presets(target) == load_presets(panel.path)
    QFileDialog.getSaveFileName.return_value = str(panel.path), ""
    panel.export_action.trigger()
    assert len(load_presets(panel.path)) == 2
    QMessageBox.warning.assert_called_once()


def test_corrupt_file_does_not_block_tasks(make_window):
    path = make_window().presets.path
    path.write_bytes(b"broken")
    window = make_window()
    assert not window.presets.isEnabled()
    assert window.start.isEnabled() and window.preview.isEnabled()
    assert "Пресеты недоступны" in window.log.toPlainText()
    assert path.read_bytes() == b"broken"


def test_failed_save_keeps_editor_and_catalog(make_window, monkeypatch):
    panel = make_window().presets
    preset = Preset(uuid4(), "Исходный", "", frozenset())
    panel.save(preset)
    editor = PresetEditor(panel, preset, "Изменить")
    editor.name.setText("Новое имя")
    monkeypatch.setattr(
        "workstation_setup.core.preset_store.NamedTemporaryFile",
        Mock(side_effect=PermissionError),
    )
    editor.accept()
    assert not editor.result() and editor.name.text() == "Новое имя"
    assert panel.current == preset
    assert load_presets(panel.path) == (preset,)
    QMessageBox.warning.assert_called_once()


def test_external_change_and_duplicate_name_are_not_overwritten(make_window):
    panel = make_window().presets
    preset = Preset(uuid4(), "Имя", "", frozenset())
    panel.save(preset)
    editor = PresetEditor(panel, None, "Создать")
    editor.name.setText("ИМЯ")
    editor.accept()
    assert load_presets(panel.path) == (preset,)
    external = replace(preset, name="Изменён снаружи")
    save_presets(panel.path, (external,))
    editor.name.setText("Другое")
    editor.accept()
    assert load_presets(panel.path) == (external,)
    assert QMessageBox.warning.call_count == 2


def test_create_button_and_cancel_edit(make_window, monkeypatch):
    window = make_window()
    panel = window.presets

    def create(editor):
        editor.name.setText("Рабочее место")
        editor.accept()

    monkeypatch.setattr(PresetEditor, "exec", create)
    next(b for b in panel.findChildren(QPushButton) if b.text() == "Создать").click()
    original = panel.current
    assert original.tasks == {("applications", "one")}

    def cancel(editor):
        editor.name.setText("Черновик")
        editor.set_tasks(frozenset())
        editor.reject()

    monkeypatch.setattr(PresetEditor, "exec", cancel)
    panel.edit_action.trigger()
    assert panel.current == original
    assert load_presets(panel.path) == (original,)


def test_missing_only_requires_confirmation_and_explicit_removal(make_window):
    window = make_window()
    panel = window.presets
    key = ("old", "removed")
    preset = Preset(uuid4(), "Архив", "", frozenset({key}))
    panel.save(preset)
    panel.apply_button.click()
    assert window.selected()
    QMessageBox.question.return_value = QMessageBox.Yes
    panel.apply_button.click()
    assert not window.selected() and not window.start.isEnabled()
    assert load_presets(panel.path) == (preset,)
    editor = PresetEditor(panel, preset, "Изменить")
    editor.items[key].setCheckState(0, Qt.Unchecked)
    editor.accept()
    assert load_presets(panel.path) == (replace(preset, tasks=frozenset()),)
