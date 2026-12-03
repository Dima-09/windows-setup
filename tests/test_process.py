import base64
import json
import os
import subprocess
from unittest.mock import Mock
import pytest

from workstation_setup.core import process
from workstation_setup.core.config import SetupError, Uncertain


def test_installer_timeout_leaves_process(monkeypatch, tmp_path):
    child = Mock(pid=123)
    child.wait.side_effect = subprocess.TimeoutExpired("setup", 1)
    spawn = Mock(return_value=child)
    thread = Mock()
    monkeypatch.setattr(subprocess, "Popen", spawn)
    monkeypatch.setattr(process, "Thread", thread)
    with pytest.raises(Uncertain, match="123"):
        process.Processes().installer(["D:/setup.exe", "два слова"], tmp_path, timeout=1)
    assert spawn.call_args.kwargs["shell"] is False
    assert spawn.call_args.kwargs["cwd"] == tmp_path
    child.kill.assert_not_called()
    child.terminate.assert_not_called()
    thread.assert_called_once_with(target=child.wait, daemon=True)


def test_ps_keeps_parameters_separate(monkeypatch, tmp_path):
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    proc = Mock(returncode=0)
    proc.communicate.return_value = (b'{"checked":true}', b"")
    popen = Mock(return_value=proc)
    monkeypatch.setattr(subprocess, "Popen", popen)
    val = "Папка 'отдел А' & архив"
    assert process.Processes().powershell("Проверка", "$p.file", file=val) == {"checked": True}
    argv = popen.call_args.args[0]
    script = base64.b64decode(argv[-1]).decode("utf-16-le")
    assert val not in script and "$p.file" in script
    assert json.loads(proc.communicate.call_args.args[0]) == {"file": val}
    assert popen.call_args.kwargs["shell"] is False


@pytest.mark.skipif(os.name != "nt", reason="Штатный Windows PowerShell")
def test_read_only_powershell_transport():
    val = "Имя с пробелом 'A' & B"
    assert process.Processes().powershell("Проверка передачи", "$p.name", name=val) == val


@pytest.mark.skipif(os.name != "nt", reason="Штатный Windows PowerShell")
def test_powershell_without_output():
    assert process.Processes().powershell("Без данных", "1 | Out-Null") is None


@pytest.mark.parametrize(("returncode", "stdout", "error", "message"), [
    (0, b"invalid JSON", Uncertain, "нечитаемый результат"),
    (1, b"", SetupError, "код 1"),
])
def test_powershell_result_errors(monkeypatch, tmp_path, returncode, stdout, error, message):
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    proc = Mock(returncode=returncode)
    proc.communicate.return_value = stdout, b""
    monkeypatch.setattr(process, "spawn", Mock(return_value=proc))
    with pytest.raises(error, match=message):
        process.Processes().powershell("Проверка", "1 | Out-Null")
