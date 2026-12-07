import logging
import os
import time
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from workstation_setup.core.task import Entry, Result, Status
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


@pytest.mark.parametrize("stop", [False, True])
def test_partial_scanner_summary_and_next_task(tmp_path, stop):
    app = QApplication.instance() or QApplication([])
    items = entries()
    items[0].task.outcome = Result(Status.PARTIAL, "Печать подтверждена, ошибка сканера", stop=stop)
    page = Page(Module("module", "Принтеры", "printers", None), tuple(items))
    window = Window([page], None, logging.getLogger("test"), tmp_path / "log", True)
    window.tabs.widget(0).select_all(True)
    window.begin(False)
    until = time.monotonic() + 5
    while window.worker is not None and time.monotonic() < until:
        app.processEvents()
        time.sleep(.005)
    assert window.worker is None and window.unsafe == stop
    assert window.start.isEnabled() != stop
    assert window.rows[items[0].key][2].text() == "Частичный успех"
    assert window.rows[items[1].key][2].text() == ("Остановлено" if stop else "Подтверждено")
    assert "ошибка сканера" in window.log.toPlainText() and "Частичный успех — 1" in window.log.toPlainText()
    window.close()
