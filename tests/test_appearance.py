"""Проверка только отрисовки и выбора. Нет контекста выполнения и системных процессов."""
import logging
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSize
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QScrollArea, QTabWidget

from workstation_setup.core.config import Info
from workstation_setup.core.task import Entry, Status
from workstation_setup.registry import Module, Page
from workstation_setup.ui.theme import ASSETS, apply_theme, icon
from workstation_setup.ui.window import LABEL, Window, show_status


def test_local_icons(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = QApplication.instance() or QApplication([])
    sizes = {QSize(n, n) for n in (16, 24, 32, 48, 64, 128, 256)}
    image = icon("vdeploy.ico")
    assert set(image.availableSizes()) == sizes
    for size in sizes:
        frame = image.pixmap(size, 1.0).toImage()
        assert frame.size() == size
        n = size.width()
        # Между двумя штрихами V виден фон, подложки нет.
        assert frame.pixelColor(n // 2, n // 4).alpha() == 0
        for x in (n // 4, 3 * n // 4):
            assert frame.pixelColor(x, n // 4).alpha() > 200
    logo = icon("logo.svg").pixmap(QSize(160, 124), 1.0).toImage()
    assert logo.pixelColor(80, 25).alpha() == 0
    assert logo.pixelColor(30, 6).alpha() > 180
    assert logo.pixelColor(30, 20).alpha() < 100
    for file in ASSETS.glob("*.svg"):
        assert not icon(file.name).pixmap(32, 32).isNull(), file.name


@pytest.mark.parametrize("scale", ["1", "1.25", "1.5"])
def test_scaled_window(scale, tmp_path):
    # Масштаб Qt задаётся до создания QApplication в отдельном процессе.
    src = Path(__file__).resolve().parents[1] / "src"
    env = dict(os.environ, PYTHONPATH=str(src), QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale)
    subprocess.run([sys.executable, str(Path(__file__).resolve())], env=env,
                   cwd=tmp_path, check=True, timeout=20)


def render_window():
    app = QApplication([])
    # У offscreen под Windows нет системной базы шрифтов.
    if sys.platform == "win32" and not QFontDatabase.families():
        for face in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["SystemRoot"]) / "Fonts" / face))
    apply_theme(app)
    modules = [Module(key, title, "tasks", None) for key, title in (
        ("applications", "Приложения"), ("printers", "Принтеры"), ("system", "Настройки ПК"))]
    tasks = tuple(Entry("applications", SimpleNamespace(info=Info(str(i), name, i == 0)))
                  for i, name in enumerate(["Длинное название программы " * 6, "А" * 160] + ["Задача"] * 15))
    pages = [Page(modules[0], tasks), Page(modules[1], ()), Page(modules[2], ())]
    window = Window(pages, None, logging.getLogger(), Path("test.log"), False)
    window.resize(850, 580)
    window.show()
    app.processEvents()
    assert window.windowTitle() == app.applicationDisplayName() == "V Deploy"
    expected = icon("vdeploy.ico").pixmap(32, 32).toImage()
    assert not expected.isNull()
    for owner in (app, window, QDialog(window), QMessageBox()):
        assert owner.windowIcon().pixmap(32, 32).toImage() == expected
    assert window.tabs.tabPosition() == QTabWidget.West
    assert window.preview.isEnabled() and not window.start.isEnabled()
    assert window.selected() == tasks[:1]
    scroll = window.tabs.currentWidget().findChild(QScrollArea)
    assert scroll.verticalScrollBar().maximum() > 0
    assert scroll.horizontalScrollBar().maximum() == 0
    for (_, check, status), state in zip(window.rows.values(), Status):
        show_status(status, state)
        assert status.text() == LABEL[state]
        assert status.width() >= status.fontMetrics().horizontalAdvance(status.text())
        assert check.geometry().right() < status.geometry().left()
        assert check.height() >= check.heightForWidth(check.width())
    for button in (window.start, window.preview, window.stop):
        assert button.width() >= button.sizeHint().width()
    for index in (0, 1, 2, 0):
        window.tabs.setCurrentIndex(index)
        app.processEvents()
        image = window.grab()
        assert not image.isNull()
        assert image.devicePixelRatio() == pytest.approx(float(os.environ["QT_SCALE_FACTOR"]))
    assert window.selected() == tasks[:1]
    window.close()

    pages[1] = Page(modules[1], (), "Ошибка чтения конфигурации")
    blocked = Window(pages, None, logging.getLogger(), None, True)
    blocked.tabs.setCurrentIndex(1)
    blocked.show()
    app.processEvents()
    assert not blocked.start.isEnabled() and not blocked.preview.isEnabled()
    assert pages[1].error in blocked.log.toPlainText()
    assert not blocked.grab().isNull()
    blocked.close()


if __name__ == "__main__":
    render_window()
