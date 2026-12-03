import logging
import os
from pathlib import Path
import sys
from threading import Event
from unittest.mock import Mock
import pytest

from workstation_setup.core.config import SetupError, Uncertain
from workstation_setup.core.executor import run_queue
from workstation_setup.core.process import Processes
from workstation_setup.core.task import Context, Entry, Status
from workstation_setup.modules import applications as apps
from workstation_setup.modules.applications import installers, sources


def config(source="file", kind="exe", **extra):
    data = dict(id="app", name="Программа", source_type=source, installer_type=kind,
                path={"file": "setup." + kind, "directory": "дистрибутив", "iso": "носитель.iso"}[source])
    if source != "file":
        data["entrypoint"] = "Tools/setup." + kind
    return dict(data, **extra)


@pytest.mark.parametrize("source", ["file", "directory", "iso"])
@pytest.mark.parametrize("kind", ["exe", "msi"])
def test_all_pairs(tmp_path, monkeypatch, source, kind):
    ctx = Context(tmp_path, Mock())
    ctx.processes.application_installer.return_value = 0
    monkeypatch.setattr(installers, "system_dir", lambda: tmp_path)
    args = ["--config={app_root}/путь с пробелом", "{source_root}"]
    data = config(source, kind, args=args)
    root = tmp_path
    if source == "directory":
        root /= data["path"]
    if source == "iso":
        (tmp_path / data["path"]).touch()
        root /= "virtual"
        monkeypatch.setattr(sources.IsoSource, "root", lambda self: root)
    target = root / data.get("entrypoint", data["path"])
    target.parent.mkdir(exist_ok=True, parents=True)
    target.touch()
    task = apps.parse(data)
    assert task.validate(ctx)
    ctx.processes.application_installer.assert_not_called()
    result = task.execute(ctx)
    argv, cwd = ctx.processes.application_installer.call_args.args
    assert argv == ([str(target)] if kind == "exe" else [str(tmp_path / "msiexec.exe"), "/i", str(target)]) + [
        f"--config={tmp_path}/путь с пробелом", str(root)] + (["/norestart"] if kind == "msi" else [])
    assert cwd == target.parent
    assert result.status == Status.NOT_VERIFIED and not result.stop


@pytest.mark.parametrize("data", [config(entrypoint="setup.exe"), config(unmount_after_install=False),
                                  config("iso", entrypoint="../setup.exe"), config(kind="msi", synchronous=True),
                                  config(synchronous="false"), config(kind="msi", args=["REBOOT=Force"]), config(success_codes=[True]),
                                  config(args=["{unknown}"]), config("iso", working_directory="X:/")])
def test_invalid(data):
    with pytest.raises(SetupError):
        apps.parse(data)


@pytest.mark.parametrize("code,stop", [(3010, False), (1641, True)])
def test_msi_reboot(tmp_path, monkeypatch, code, stop):
    ctx = Context(tmp_path, Mock())
    (tmp_path / "setup.msi").touch()
    monkeypatch.setattr(installers, "system_dir", lambda: tmp_path)
    ctx.processes.application_installer.return_value = code
    result = apps.parse(config(kind="msi", args=["/norestart"])).execute(ctx)
    assert result.reboot and result.stop == stop and result.code == code
    assert ctx.processes.application_installer.call_args.args[0].count("/norestart") == 1


@pytest.mark.parametrize("attached,unmount,outcome,release", [
    (False, True, 0, True), (True, True, 0, False), (False, False, 0, False),
    (False, True, Uncertain("timeout"), False), (False, True, 5, True),
    (False, True, 1641, False), (False, True, 3010, True)])
def test_lifecycle(tmp_path, monkeypatch, attached, unmount, outcome, release):
    ctx = Context(tmp_path, Mock())
    kind = "msi" if outcome in (1641, 3010) else "exe"
    monkeypatch.setattr(installers, "system_dir", lambda: tmp_path)
    (tmp_path / "носитель.iso").touch()
    (tmp_path / "next.exe").touch()
    ops = []
    def script(op, text, **params):
        ops.append(op)
        assert params["path"] == str(tmp_path / "носитель.iso")
        return {"Состояние ISO": attached, "Монтирование ISO": True, "Том ISO": {"letters": ["H"], "ready": True}}.get(op)
    ctx.processes.powershell.side_effect = script
    def prepare(self, *args):
        assert self.root() == Path("H:/")
        return sources.Prepared(tmp_path, tmp_path / ("setup." + kind), tmp_path)
    monkeypatch.setattr(sources.IsoSource, "prepare", prepare)
    ctx.processes.application_installer.side_effect = [outcome, 0]
    task = apps.parse(config("iso", kind, unmount_after_install=unmount))
    next_task = apps.parse(config(id="next", path="next.exe"))
    result, next_result = run_applications(ctx, task, next_task)
    assert ("Монтирование ISO" in ops) == (not attached)
    assert ("Отключение ISO" in ops) == release
    assert result.stop == (isinstance(outcome, Uncertain) or outcome == 1641)
    assert next_result.status == (Status.CANCELLED if result.stop else Status.NOT_VERIFIED)
    assert ctx.processes.application_installer.call_count == (1 if result.stop else 2)
    if not attached and not release:
        assert str(tmp_path / "носитель.iso") in result.message


def run_applications(ctx, *tasks):
    entries = [Entry("applications", task) for task in tasks]
    return run_queue(entries, ctx, Event(), lambda *_: None, logging.getLogger("test"),
                     dry_run=False, admin=True).values()


@pytest.mark.parametrize("legacy", [False, True])
def test_legacy_exe_continues_after_custom_success_code(tmp_path, legacy):
    ctx = Context(tmp_path, Mock())
    (tmp_path / "setup.exe").touch()
    task = apps.parse(config(synchronous=legacy, success_codes=[12]))
    ctx.processes.application_installer.return_value = 12
    result = task.execute(ctx)
    assert result.status == Status.NOT_VERIFIED and result.code == 12 and not result.stop


@pytest.mark.skipif(os.name != "nt", reason="Ожидание дерева в Windows PowerShell 5.1")
def test_next_application_sees_child_finished(tmp_path):
    marker = tmp_path / "готово"
    parent = tmp_path / "parent.py"
    child = tmp_path / "child.py"
    child.write_text("import sys, time\nfrom pathlib import Path\n"
                     "time.sleep(2)\nPath(sys.argv[1]).touch()\n", encoding="utf-8")
    parent.write_text("import subprocess, sys\n"
                      "subprocess.Popen([sys.executable, *sys.argv[1:]])\n"
                      "sys.exit(23)\n", encoding="utf-8")
    # Родитель тестового дерева — сам Python, без промежуточного запуска через .venv.
    exe = sys._base_executable
    first = apps.parse(config(path=exe, args=[str(parent), str(child), str(marker)], success_codes=[23]))
    check = "import pathlib, sys; sys.exit(0 if pathlib.Path(sys.argv[1]).is_file() else 1)"
    second = apps.parse(config(id="next", path=exe, args=["-c", check, str(marker)]))
    results = run_applications(Context(tmp_path, Processes()), first, second)
    assert [(r.status, r.code) for r in results] == [(Status.NOT_VERIFIED, 23), (Status.NOT_VERIFIED, 0)]


@pytest.mark.parametrize("letters", [[], ["X","Y"], [""]])
def test_ambiguous_and_cleanup_error(tmp_path, monkeypatch, letters):
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.side_effect = [False, True, {"letters": letters, "ready": False}, SetupError("cleanup")]
    monkeypatch.setattr(sources, "monotonic", iter([0, 20]).__next__)
    result = apps.parse(config("iso")).execute(ctx)
    assert result.status == Status.FAILED and "том" in result.message and "cleanup" in result.message
    ctx.processes.application_installer.assert_not_called()


def test_unknown_mount(tmp_path):
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.side_effect = [False, SetupError("mount")]
    result = apps.parse(config("iso")).execute(ctx)
    assert result.stop and "mount" in result.message
    assert ctx.processes.powershell.call_count == 2
