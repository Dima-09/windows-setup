import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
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


@pytest.mark.parametrize("failure", [None, subprocess.TimeoutExpired("PS", 1), OSError("pipe")])
def test_external_script_process(tmp_path, monkeypatch, failure):
    monkeypatch.setattr(process.Processes, "script_policy_args", lambda self: [])
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    proc = Mock(pid=71, returncode=5)
    proc.communicate.side_effect = failure
    proc.communicate.return_value = b"one", b"two"
    spawn = Mock(return_value=proc)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    monkeypatch.setattr(process, "Thread", Mock())
    path = tmp_path / "имя & файл.ps1"
    args = ["-IpAddress", "192.0.2.12"]
    if failure:
        with pytest.raises(Uncertain, match="PID PowerShell 71"):
            process.Processes().script_file(path, tmp_path, args, 7200)
    else:
        assert process.Processes().script_file(path, tmp_path, args, 7200) == (5, b"one", b"two")
    assert spawn.call_args.args[0] == [str(tmp_path / "WindowsPowerShell/v1.0/powershell.exe"),
        "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(path), "-AppRoot", str(tmp_path), *args]
    assert spawn.call_args.kwargs["cwd"] == tmp_path and spawn.call_args.kwargs["shell"] is False
    proc.communicate.assert_called_once_with(None, timeout=7200)
    proc.kill.assert_not_called()


SCOPES = dict.fromkeys(("MachinePolicy", "UserPolicy", "Process", "CurrentUser", "LocalMachine"), "Undefined")


@pytest.mark.parametrize("scope", [None, *SCOPES])
def test_script_policy_preflight_and_launch(tmp_path, monkeypatch, scope, caplog):
    scopes = SCOPES.copy()
    if scope:
        scopes[scope] = "Restricted"
    expected = [] if scope else ["-ExecutionPolicy", "RemoteSigned"]
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    child = Mock(returncode=0)
    probe = json.dumps(scopes).encode()
    child.communicate.side_effect = [(probe, b""), (b'"ok"', b""), (probe, b""), (b"", b"")]
    spawn = Mock(return_value=child)
    monkeypatch.setattr(process, "spawn", spawn)
    processes = process.Processes()
    file = tmp_path / "scanner.ps1"
    processes.powershell("Проверка", "return 'ok'", use_script_policy=True)
    with caplog.at_level("INFO"):
        processes.script_file(file, tmp_path, [], 10)
    query1, check, query2, run = [call.args[0] for call in spawn.call_args_list]
    assert query1 == query2 and query1[4] == "-EncodedCommand"
    assert "Get-ExecutionPolicy -List" in base64.b64decode(query1[-1]).decode("utf-16-le")
    assert check[4:-1] == [*expected, "-EncodedCommand"]
    assert run[4:] == [*expected, "-File", str(file), "-AppRoot", str(tmp_path)]
    assert str(file) in caplog.text


@pytest.mark.parametrize("response", [None, {}, {**SCOPES, "Process": None}])
def test_incomplete_policy_prevents_launch(tmp_path, monkeypatch, response):
    processes = process.Processes()
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(processes, "powershell", Mock(return_value=response))
    spawn = Mock()
    monkeypatch.setattr(process, "spawn", spawn)
    with pytest.raises(SetupError, match="ExecutionPolicy"):
        processes.script_file(tmp_path / "scanner.ps1", tmp_path, [], 10)
    spawn.assert_not_called()


@pytest.mark.parametrize(("returncode", "stdout", "error", "message"), [
    (0, b"invalid JSON", Uncertain, "нечитаемый результат"),
    (1, b"", SetupError, "код PowerShell 1"),
])
def test_powershell_result_errors(monkeypatch, tmp_path, returncode, stdout, error, message):
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    proc = Mock(returncode=returncode)
    proc.communicate.return_value = stdout, b""
    monkeypatch.setattr(process, "spawn", Mock(return_value=proc))
    with pytest.raises(error, match=message):
        process.Processes().powershell("Проверка", "1 | Out-Null")


@pytest.mark.parametrize("args,arguments", [([], None), ([""], '""'), (["две части"], '"две части"')])
def test_installer_transport(monkeypatch, tmp_path, args, arguments):
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    proc = Mock(returncode=0)
    proc.communicate.return_value = b"-1", b""
    popen = Mock(return_value=proc)
    monkeypatch.setattr(subprocess, "Popen", popen)
    exe = str(tmp_path / "файл & $(пример).exe")
    assert process.Processes().application_installer([exe, *args], tmp_path) == 0xFFFFFFFF
    assert popen.call_args.kwargs["shell"] is False
    ps = popen.call_args.args[0]
    assert Path(ps[0]) == tmp_path / "WindowsPowerShell/v1.0/powershell.exe"
    assert exe not in base64.b64decode(ps[-1]).decode("utf-16-le")
    assert json.loads(proc.communicate.call_args.args[0]) == {
        "file": exe, "cwd": str(tmp_path), "arguments": arguments}
    assert proc.communicate.call_args.kwargs["timeout"] == 7200


@pytest.mark.parametrize("response", [(1, b""), (0, b"bad"), (0, b"null"), (0, b"true")])
def test_installer_unknown_result_stops(monkeypatch, tmp_path, response):
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    proc = Mock(returncode=response[0])
    proc.communicate.return_value = response[1], b""
    monkeypatch.setattr(process, "spawn", Mock(return_value=proc))
    with pytest.raises(Uncertain):
        process.Processes().application_installer(["setup.exe"], tmp_path)


def test_tree_timeout_keeps_powershell_alive(monkeypatch, tmp_path):
    monkeypatch.setattr(process, "system_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    proc = Mock(pid=321)
    proc.communicate.side_effect = subprocess.TimeoutExpired("powershell", 1)
    monkeypatch.setattr(process, "spawn", Mock(return_value=proc))
    thread = Mock()
    monkeypatch.setattr(process, "Thread", thread)
    with pytest.raises(Uncertain, match="PID PowerShell 321"):
        process.Processes().application_installer(["setup.exe"], tmp_path, timeout=1)
    proc.kill.assert_not_called()
    proc.terminate.assert_not_called()
    thread.assert_called_once_with(target=proc.communicate, daemon=True)


@pytest.mark.skipif(os.name != "nt", reason="Запуск штатным Windows PowerShell")
def test_native_installer_arguments_and_cwd(tmp_path):
    cwd = tmp_path / "Папка [А] & 'B'"
    cwd.mkdir()
    args = ["", 'значение "с кавычками"', "C:\\Два слова\\", "& $(exit 99); |", 'x\\"q', "a\tb"]
    capture = ("import json, os, pathlib, sys; "
               "pathlib.Path('received.json').write_text(json.dumps([os.getcwd(), sys.argv[1:]])); "
               "sys.exit(37)")
    code = process.Processes().application_installer([sys.executable, "-c", capture, *args], cwd)
    assert code == 37
    assert json.loads((cwd / "received.json").read_text()) == [str(cwd), args]


@pytest.mark.skipif(os.name != "nt", reason="Запуск штатным Windows PowerShell")
def test_native_installer_without_arguments_and_launch_failure(tmp_path):
    exe = tmp_path / "Тест [1] & B.exe"
    shutil.copyfile(process.system_dir() / "hostname.exe", exe)
    processes = process.Processes()
    assert processes.application_installer([str(exe)], tmp_path) == 0
    exe.unlink()
    with pytest.raises(SetupError, match="не запустила") as error:
        processes.application_installer([str(exe)], tmp_path)
    assert not isinstance(error.value, Uncertain)
