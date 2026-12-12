"""Точка входа Workstation Setup."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from pathlib import Path
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from workstation_setup.core.logger import session_logger
from workstation_setup.core.process import Processes, elevated
from workstation_setup.core.task import Context
from workstation_setup.modules import applications, printers, system
from workstation_setup.registry import Module, pages
from workstation_setup.ui.theme import TITLE, apply_theme
from workstation_setup.ui.window import Window


MODULES = (
    Module("applications", "Приложения", "applications", applications.parse),
    Module("printers", "Принтеры", "printers", printers.parse),
    Module("system", "Настройки ПК", "tasks", system.parse, version=2),
)


def app_root() -> Path:
    entry = sys.executable if getattr(sys, "frozen", False) else __file__
    return Path(entry).resolve().parent


@contextmanager
def single_instance():
    # Две повышенные копии не должны одновременно проверять и монтировать один ISO.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    ctypes.set_last_error(0)
    handle = create(None, False, r"Global\WorkstationSetup.V1")
    already_open = ctypes.get_last_error() == 183
    try:
        yield bool(handle) and not already_open
    finally:
        if handle:
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle(handle)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Workstation Setup")
    apply_theme(app)
    with single_instance() as available:
        if not available:
            QMessageBox.warning(None, TITLE, "Проверьте, не открыта ли другая копия программы.")
            return 1
        root = app_root()
        logger, log_path = session_logger(root)
        window = Window(pages(root, MODULES), Context(root, Processes(logger)), logger, log_path, elevated())
        window.show()
        return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
