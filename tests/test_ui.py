import logging
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from workstation_setup.core.task import Entry
from workstation_setup.registry import Module, Page
from workstation_setup.ui.window import Window
from test_executor import entries


def test_selection_worker_and_result(tmp_path):
    app = QApplication.instance() or QApplication([])
    tasks = entries()
    pages = [Page(Module(str(i), str(i), "tasks", None), (Entry(str(i), task.task),))
             for i, task in enumerate(tasks)]
    window = Window(pages, None, logging.getLogger("test"), tmp_path / "log", True)
    assert not window.start.isEnabled()
    window.tabs.widget(0).select_all(True)
    window.tabs.setCurrentIndex(1)
    window.tabs.widget(1).select_all(True)
    assert len(window.selected()) == 2
    window.begin(True)
    assert not window.start.isEnabled()
    until = time.monotonic() + 5
    while window.worker is not None and time.monotonic() < until:
        app.processEvents()
        time.sleep(.005)
    assert window.worker is None
    assert window.progress.value() == 2
    assert "Итог" in window.log.toPlainText()
    assert all(op == "validate" for op, _ in tasks[0].task.calls)
    window.close()
