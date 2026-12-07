import logging
import os
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest

from workstation_setup.core.config import SetupError, Uncertain
from workstation_setup.core.executor import run_queue
from workstation_setup.core.process import Processes
from workstation_setup.core.task import Context, Entry, Status
from workstation_setup.modules import system
from workstation_setup.registry import Module, pages


ROOT = Path(__file__).resolve().parents[1]
POLICY = {"policy": "RemoteSigned"}


def task(**fields):
    return system.parse({"id": "zone", "name": "Проверка", "script": "scripts/system/timezone.ps1", **fields})


@pytest.mark.parametrize("fields", [
    {"handler": "set_timezone"}, {"params": {}}, {"script": 12}, {"preflight": []},
    {"preflight": {"running_service": False}}, {"preflight": {"timezone_id": " "}},
    {"preflight": {"command": "Get-Date"}}, {"default_selected": 1},
])
def test_invalid_schema(fields):
    with pytest.raises(SetupError):
        task(**fields)


def test_migration(tmp_path):
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "system.toml").write_text('schema_version=1\n[[tasks]]\nhandler="sync_time"')
    page, = pages(tmp_path, (Module("system", "Настройки", "tasks", system.parse, 2),))
    assert not page.entries and "handler/params" in page.error and "README" in page.error


@pytest.mark.parametrize("requirement", [{"timezone_id": "UTC"}, {"running_service": "W32Time"}])
def test_preflight_blocks_entire_queue(requirement):
    ctx = Context(ROOT, Mock())
    ctx.processes.powershell.side_effect = [POLICY, POLICY, False]
    items = [Entry("system", task(id="first")), Entry("system", task(preflight=requirement))]
    results = run_queue(items, ctx, Event(), lambda *_: None, logging.getLogger("test"), dry_run=False, admin=True)
    assert results[items[0].key].status == Status.CANCELLED
    assert results[items[1].key].status == Status.FAILED
    ctx.processes.script_file.assert_not_called()


@pytest.mark.parametrize("code,output,status,stop,reboot", [
    (0, "", Status.NOT_VERIFIED, False, False),
    (0, "WS-RESULT verified", Status.SUCCEEDED, False, False),
    (0, "WS-RESULT already_configured", Status.SKIPPED, False, False),
    (0, "WS-RESULT verified\nWS-RESULT wrong", Status.NOT_VERIFIED, False, False),
    (7, "WS-RESULT verified", Status.FAILED, False, False),
    (3010, "", Status.REBOOT_REQUIRED, False, True),
    (1641, "", Status.REBOOT_REQUIRED, True, True),
])
def test_script_contract(code, output, status, stop, reboot):
    item = task(preflight={"timezone_id": "West Asia Standard Time"}, default_selected=True)
    ctx = Context(ROOT, Mock())
    ctx.processes.script_file.return_value = code, (output + "\nsecret\nWS-MESSAGE Диагностика").encode(), b"secret"
    result = item.execute(ctx)
    assert (result.status, result.code, result.stop, result.reboot) == (status, code, stop, reboot)
    assert item.info.default_selected and "secret" not in result.message and "Диагностика" in result.message
    ctx.processes.script_file.assert_called_once_with(ROOT / "scripts/system/timezone.ps1", ROOT,
                                                      ["-TimeZoneId", "West Asia Standard Time"], 120)


def test_lost_script_result_stops_session():
    ctx = Context(ROOT, Mock())
    ctx.processes.powershell.return_value = POLICY
    ctx.processes.script_file.side_effect = Uncertain("PID 123")
    items = [Entry("system", task(id=id_)) for id_ in ("one", "two")]
    results = run_queue(items, ctx, Event(), lambda *_: None, logging.getLogger("test"), dry_run=False, admin=True)
    assert results[items[0].key].stop and results[items[1].key].status == Status.CANCELLED
    assert ctx.processes.script_file.call_count == 1


@pytest.mark.skipif(os.name != "nt", reason="Парсер Windows PowerShell 5.1")
def test_native_preflight_never_executes(tmp_path):
    file = tmp_path / "scripts/system/probe.ps1"
    file.parent.mkdir(parents=True)
    ctx = Context(tmp_path, Processes())
    item = task(script="scripts/system/probe.ps1")
    for body, reason in [("param([string]$AppRoot)\n{", "синтаксиса"),
                         ("param([string]$Other)", "AppRoot"),
                         ("param($AppRoot,[Parameter(Mandatory)]$Other)", "Other")]:
        file.write_text(body, encoding="utf-8-sig")
        with pytest.raises(SetupError, match=reason):
            item.validate(ctx)
    file.write_text("param($AppRoot)\nthrow 'MustNeverExecute'", encoding="utf-8-sig")
    policy = ctx.processes.powershell("Политика", "(Get-ExecutionPolicy).ToString()", use_script_policy=True)
    if policy == "Restricted":
        with pytest.raises(SetupError, match="Restricted"):
            item.validate(ctx)
        result = item.execute(ctx)  # безвредный файл, реальный отказ PowerShell
        assert result.status == Status.FAILED and result.code != 0
    else:
        assert policy in item.validate(ctx)
