"""Файловый запуск PS1 только при действующей разрешающей политике; системные команды подменены."""
import json
import os
from pathlib import Path

import pytest

from workstation_setup.core.process import Processes
from workstation_setup.core.config import SetupError
from workstation_setup.core.scripts import Script
from workstation_setup.core.task import Context


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts/system"


@pytest.mark.skipif(os.name != "nt", reason="Штатный парсер PS1")
@pytest.mark.parametrize("filename,parameters", [("timezone.ps1", ["TimeZoneId"]), ("time_sync.ps1", [])])
def test_shipped_file_parses_without_execution(filename, parameters):
    ctx = Context(SCRIPTS.parents[1], Processes())
    script = Script.parse(f"scripts/system/{filename}", "system")
    policy = ctx.processes.powershell("Политика", "(Get-ExecutionPolicy).ToString()", use_script_policy=True)
    if policy == "Restricted":
        with pytest.raises(SetupError, match="Restricted"):
            script.validate(ctx, *parameters)
    else:
        assert policy in script.validate(ctx, *parameters)


@pytest.fixture(scope="module")
def processes():
    if os.name != "nt":
        pytest.skip("Требуется Windows PowerShell 5.1")
    process = Processes()
    policy = process.powershell("Политика", "(Get-ExecutionPolicy).ToString()", use_script_policy=True)
    if policy in {"Restricted", "AllSigned"}:
        pytest.skip(f"Политика {policy} запрещает запуск неподписанного тестового PS1")
    return process


def test_scanner_receives_ip_root_and_cwd(processes, tmp_path, monkeypatch):
    kit = tmp_path / "Папка [А] & Б"
    file = kit / "scripts/scanners/проверка.ps1"
    file.parent.mkdir(parents=True)
    file.write_text("""
param([Parameter(Mandatory)][string]$AppRoot, [Parameter(Mandatory)][string]$IpAddress)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $AppRoot
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
ConvertTo-Json -Compress -InputObject @($AppRoot, $IpAddress, (Get-Location).Path)
exit 3010
""", encoding="utf-8-sig")
    monkeypatch.chdir(tmp_path)
    result = processes.script_file(file, kit, ["-IpAddress", "192.0.2.12"], 10)
    code, out, err = result
    assert code == 3010 and not err
    assert json.loads(out.decode("utf-8")) == [str(kit), "192.0.2.12", str(kit)]


@pytest.mark.parametrize("initial,ignore_set,expected,code", [
    ("Test", False, "WS-RESULT already_configured", 0),
    ("Old", False, "WS-RESULT verified", 0),
    ("Old", True, "WS-MESSAGE", 1),
])
def test_timezone_script(processes, tmp_path, initial, ignore_set, expected, code):
    body = (SCRIPTS / "timezone.ps1").read_text(encoding="utf-8-sig")
    mocks = """
$script:zone = '%s'
function Get-TestZone { @{ Id = $script:zone } }
function Set-TestZone($Id) { %s }
""" % (initial, "" if ignore_set else "$script:zone = $Id")
    body = body.replace("Get-TimeZone", "Get-TestZone").replace("Set-TimeZone", "Set-TestZone")
    file = tmp_path / "проверка пояса.ps1"
    file.write_text(body.replace("if ((Get-TestZone)", mocks + "\nif ((Get-TestZone)", 1), encoding="utf-8-sig")
    actual, out, _ = processes.script_file(file, tmp_path, ["-TimeZoneId", "Test"], 10)
    assert actual == code and expected in out.decode("utf-8")


@pytest.mark.parametrize("before,after,resync,expected,code", [
    (-5, 0, 0, "WS-RESULT verified", 0), (0, 0, 0, "WS-MESSAGE", 0),
    (-150, -130, 0, "WS-MESSAGE", 0), (None, 0, 0, "WS-MESSAGE", 0),
    (0, None, 0, "WS-MESSAGE", 0), (-5, 0, 5, "WS-MESSAGE", 5),
    ("error", 0, 0, "WS-MESSAGE", 7), (-5, "error", 0, "WS-MESSAGE", 7),
])
def test_sync_script(processes, tmp_path, before, after, resync, expected, code):
    body = (SCRIPTS / "time_sync.ps1").read_text(encoding="utf-8-sig")
    native = "$w32tm = Join-Path ([Environment]::SystemDirectory) 'w32tm.exe'"
    assert body.count(native) == 1
    mock = """
$w32tm = 'Invoke-TestClock'
$script:now = Get-Date
$script:offset = %s
function Invoke-TestClock {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq '/resync') {
        $script:offset = %s
        $global:LASTEXITCODE = %d
    } elseif ($script:offset -is [string]) {
        $global:LASTEXITCODE = 7
    } elseif ($null -ne $script:offset) {
        $label = if ($script:offset -eq 0) { 'Время последней успешной синхронизации' } else { 'Last Successful Sync Time' }
        $label + ': ' + $script:now.AddSeconds($script:offset).ToString('G')
    }
}
""" % (repr(before) if before is not None else "$null", repr(after) if after is not None else "$null", resync)
    file = tmp_path / "проверка времени.ps1"
    file.write_text(body.replace(native, mock), encoding="utf-8-sig")
    actual, out, _ = processes.script_file(file, tmp_path, [], 10)
    assert actual == code and expected in out.decode("utf-8")
