from importlib.util import module_from_spec, spec_from_file_location
import logging
from pathlib import Path
from threading import Event
from unittest.mock import Mock

from workstation_setup.core.executor import run_queue
from workstation_setup.core.task import Context, Status
from workstation_setup.registry import pages


ROOT = Path(__file__).resolve().parents[1]
spec = spec_from_file_location("setup_main", ROOT / "main.py")
main = module_from_spec(spec)
spec.loader.exec_module(main)


def test_templates_and_source_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main.app_root() == ROOT
    loaded = pages(ROOT, main.MODULES)
    assert [p.module.title for p in loaded] == ["Приложения", "Принтеры", "Настройки ПК"]
    assert all(not p.error for p in loaded)
    assert not any(e.task.info.default_selected for p in loaded for e in p.entries)
    items = loaded[2].entries
    ctx = Context(ROOT, Mock())
    ctx.processes.powershell.side_effect = [{"policy": "RemoteSigned"}, True] * 2
    results = run_queue(items, ctx, Event(), lambda *_: None, logging.getLogger("tests"),
                        dry_run=True, admin=False)
    assert len(results) == 2 and all(r.status == Status.SKIPPED for r in results.values())
    assert ctx.processes.powershell.call_count == 4
    ctx.processes.script_file.assert_not_called()


def test_frozen_root_on_other_drives(monkeypatch):
    monkeypatch.setattr(main.sys, "frozen", True, raising=False)
    for drive in ("F", "Y"):
        path = Path(f"{drive}:/комплект с пробелом/WorkstationSetup.exe")
        monkeypatch.setattr(main.sys, "executable", str(path))
        assert main.app_root() == path.resolve().parent


def test_source_entrypoint_offscreen(tmp_path):
    import os
    import shutil
    import subprocess
    import sys
    import pytest
    if os.name != "nt":
        pytest.skip("Точка входа использует штатный Windows mutex")
    shutil.copytree(ROOT / "configs", tmp_path / "configs")
    # Проверяем только инициализацию окна и собственный цикл событий Qt.
    script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import main
from PySide6.QtCore import QTimer
original = main.Window.show
def show(window):
    original(window)
    assert window.tabs.count() == 3 and not window.selected()
    QTimer.singleShot(10, window.close)
main.Window.show = show
main.app_root = lambda: Path(sys.argv[2])
raise SystemExit(main.main())
"""
    subprocess.run([sys.executable, "-c", script, str(ROOT), str(tmp_path)], cwd=tmp_path,
                   env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), check=True, timeout=15)
    assert len(list((tmp_path / "logs").glob("*.log"))) == 1
