import os
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

from workstation_setup.core.config import SetupError
from workstation_setup.core.scripts import Script
from workstation_setup.core.task import Context


@pytest.mark.parametrize("path", [
    "C:/scripts/system/x.ps1", "F:scripts/system/x.ps1", "//host/share/scripts/system/x.ps1",
    "../scripts/system/x.ps1", "scripts/system/../scanners/x.ps1", "scripts/system/x.ps1:extra",
    "scripts/system/x.cmd", "scripts/scanners/x.ps1", "scripts/system/a./x.ps1", "scripts/system/NUL.ps1",
])
def test_invalid_script_path(path):
    with pytest.raises(SetupError):
        Script.parse(path, "system")


def test_revalidate_at_launch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path.parent)
    file = tmp_path / "scripts/system/два слова.ps1"
    file.parent.mkdir(parents=True)
    file.touch()
    script = Script.parse(r"scripts\system\два слова.ps1", "system")
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.return_value = {"policy": "RemoteSigned"}
    assert "5.1" in script.validate(ctx) and script.resolve(tmp_path) == file
    file.unlink()
    with pytest.raises(SetupError):
        script.run(ctx, [], 120)
    ctx.processes.script_file.assert_not_called()


@pytest.mark.parametrize("link_at", ["scripts", "scripts/system", "scripts/system/sub"])
def test_script_junction_escape(tmp_path, link_at):
    kit = tmp_path / "kit"
    link = kit / link_at
    link.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    if os.name == "nt":
        subprocess.run(["cmd", "/d", "/c", "mklink", "/j", str(link), str(outside)], check=True)
    else:
        link.symlink_to(outside, target_is_directory=True)
    name = Path("scripts/system/sub/test.ps1")
    file = outside / name.relative_to(link_at)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch()
    with pytest.raises(SetupError):
        Script.parse(str(name), "system").resolve(kit)
