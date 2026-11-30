from pathlib import Path
from unittest.mock import Mock
import pytest

from workstation_setup.core.config import SetupError, Uncertain
from workstation_setup.core.task import Context, Status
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
    ctx.processes.installer.return_value = 0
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
    ctx.processes.installer.assert_not_called()
    result = task.execute(ctx)
    argv, cwd = ctx.processes.installer.call_args.args
    assert argv == ([str(target)] if kind == "exe" else [str(tmp_path / "msiexec.exe"), "/i", str(target)]) + [
        f"--config={tmp_path}/путь с пробелом", str(root)] + (["/norestart"] if kind == "msi" else [])
    assert cwd == target.parent
    assert result.status == Status.NOT_VERIFIED and result.stop == (kind == "exe")


@pytest.mark.parametrize("data", [config(entrypoint="setup.exe"), config(unmount_after_install=False),
                                  config("iso", entrypoint="../setup.exe"), config(kind="msi", synchronous=True),
                                  config(kind="msi", args=["REBOOT=Force"]), config(success_codes=[True]),
                                  config(args=["{unknown}"]), config("iso", working_directory="X:/")])
def test_invalid(data):
    with pytest.raises(SetupError):
        apps.parse(data)


@pytest.mark.parametrize("code,stop", [(3010, False), (1641, True)])
def test_msi_reboot(tmp_path, monkeypatch, code, stop):
    ctx = Context(tmp_path, Mock())
    (tmp_path / "setup.msi").touch()
    monkeypatch.setattr(installers, "system_dir", lambda: tmp_path)
    ctx.processes.installer.return_value = code
    result = apps.parse(config(kind="msi", args=["/norestart"])).execute(ctx)
    assert result.reboot and result.stop == stop and result.code == code
    assert ctx.processes.installer.call_args.args[0].count("/norestart") == 1


@pytest.mark.parametrize("attached,synchronous,unmount,outcome,release", [
    (False, True, True, 0, True), (True, True, True, 0, False),
    (False, True, False, 0, False), (False, False, True, 0, False),
    (False, True, True, Uncertain("timeout"), False), (False, True, True, 5, True)])
def test_lifecycle(tmp_path, monkeypatch, attached, synchronous, unmount, outcome, release):
    ctx = Context(tmp_path, Mock())
    ops = []
    def script(op, text, **params):
        ops.append(op)
        assert params["path"] == str(tmp_path / "носитель.iso")
        return {"Состояние ISO": attached, "Монтирование ISO": True, "Том ISO": {"letters": ["H"], "ready": True}}.get(op)
    ctx.processes.powershell.side_effect = script
    def prepare(self, *args):
        assert self.root() == Path("H:/")
        return sources.Prepared(tmp_path, tmp_path / "setup.exe", tmp_path)
    monkeypatch.setattr(sources.IsoSource, "prepare", prepare)
    if isinstance(outcome, Exception):
        ctx.processes.installer.side_effect = outcome
    else:
        ctx.processes.installer.return_value = outcome
    task = apps.parse(config("iso", synchronous=synchronous, unmount_after_install=unmount))
    result = task.execute(ctx)
    assert ("Монтирование ISO" in ops) == (not attached)
    assert ("Отключение ISO" in ops) == release
    assert result.stop == (isinstance(outcome, Exception) or not synchronous)


@pytest.mark.parametrize("letters", [[], ["X","Y"], [""]])
def test_ambiguous_and_cleanup_error(tmp_path, monkeypatch, letters):
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.side_effect = [False, True, {"letters": letters, "ready": False}, SetupError("cleanup")]
    monkeypatch.setattr(sources, "monotonic", iter([0, 20]).__next__)
    result = apps.parse(config("iso")).execute(ctx)
    assert result.status == Status.FAILED and "том" in result.message and "cleanup" in result.message
    ctx.processes.installer.assert_not_called()


def test_unknown_mount(tmp_path):
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.side_effect = [False, SetupError("mount")]
    result = apps.parse(config("iso")).execute(ctx)
    assert result.stop and "mount" in result.message
    assert ctx.processes.powershell.call_count == 2
