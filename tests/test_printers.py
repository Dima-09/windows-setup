import logging
from threading import Event
from unittest.mock import Mock
import pytest

from workstation_setup.core.config import SetupError, Uncertain, load_catalog
from workstation_setup.core.executor import run_queue
from workstation_setup.core.task import Context, Entry, Status
from workstation_setup.modules import printers


def row(**extra):
    return dict(dict(id="p", name="Тест", driver_name="Driver", ip="192.0.2.11", driver_inf="тест/test.inf"), **extra)


def state(**extra):
    return dict(dict(driver=False, port=False, queue=False, ip="192.0.2.11", number=9100, protocol=1,
                     queueDriver="Driver", queuePort="WS_192.0.2.11_9100"), **extra)


@pytest.mark.parametrize("bad", [dict(ip="::1"), dict(port=0), dict(port=True), dict(protocol="lpr")])
def test_schema(bad):
    with pytest.raises(SetupError):
        printers.parse(row(**bad))


def test_printer_catalog_optional_scanner(tmp_path, monkeypatch):
    catalog = tmp_path / "printers.toml"
    first = '[[printers]]\nid="p1"\nname="A"\nip="192.0.2.1"\ndriver_name="D"\ndriver_inf="x.inf"\n'
    catalog.write_text("schema_version=1\n" + first + first.replace("p1", "p2")
                       + 'scanner_script="scripts/scanners/missing.ps1"\n')
    plain, mfp = load_catalog(catalog, "printers", printers.parse)
    (tmp_path / "x.inf").touch()
    monkeypatch.setattr(printers, "check_catalog", lambda _: None)
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.return_value = state()
    entries = [Entry("printers", item) for item in (plain, mfp)]
    results = run_queue(entries, ctx, Event(), lambda *_: None, logging.getLogger("test"), dry_run=False, admin=True)
    assert plain.scanner_script is None and mfp.scanner_script
    assert results[entries[0].key].status == Status.CANCELLED
    assert results[entries[1].key].status == Status.FAILED and "missing.ps1" in results[entries[1].key].message
    ctx.processes.installer.assert_not_called()
    ctx.processes.script_file.assert_not_called()


@pytest.mark.parametrize("missing_inf", [False, True])
def test_scanner_policy_reported_in_preview(tmp_path, monkeypatch, missing_inf):
    item = printers.parse(row(driver_inf="x.inf", scanner_script="scripts/scanners/probe.ps1"))
    file = tmp_path / "scripts/scanners/probe.ps1"
    file.parent.mkdir(parents=True)
    file.touch()
    if not missing_inf:
        (tmp_path / "x.inf").touch()
    monkeypatch.setattr(printers, "check_catalog", lambda _: None)
    ctx = Context(tmp_path, Mock())
    def probe(operation, script, **params):
        if script == printers.STATE:
            return state(driver=True, queue=True, port=True)
        assert params == dict(file=str(file), names=["AppRoot", "IpAddress"], use_script_policy=True)
        return "Политика Restricted запрещает выполнение PS1"
    ctx.processes.powershell.side_effect = probe
    entry = Entry("printers", item)
    result = run_queue([entry], ctx, Event(), lambda *_: None, logging.getLogger("test"),
                       dry_run=True, admin=False)[entry.key]
    assert result.status == Status.FAILED
    assert "probe.ps1" in result.message and "Restricted" in result.message
    assert ("INF" in result.message) == missing_inf
    ctx.processes.script_file.assert_not_called()
    ctx.processes.installer.assert_not_called()


def test_partial_retry_and_verify(tmp_path, monkeypatch):
    monkeypatch.setattr(printers, "system_dir", lambda: tmp_path)
    ctx = Context(tmp_path, Mock())
    task = printers.parse(row())
    inf = tmp_path / task.inf
    inf.parent.mkdir()
    inf.touch()
    monkeypatch.setattr(printers, "check_catalog", lambda path: None)
    ops = []
    current = state()
    def ps(op, script, **params):
        ops.append(op)
        if script == printers.STATE:
            return current.copy()
        if script == printers.REGISTER_DRIVER:
            assert params["inf"] == str(inf)
            current["driver"] = True
        elif op == "Создание TCP/IP-порта":
            assert params["number"] == 9100
            current["port"] = True
        else:
            if ops.count(op) == 1:
                raise SetupError("сбой очереди")
            current["queue"] = True
    ctx.processes.powershell.side_effect = ps
    ctx.processes.installer.return_value = 0
    assert "RAW" in task.validate(ctx) and not task.check(ctx)
    with pytest.raises(SetupError, match="сбой"):
        task.execute(ctx)
    result = task.verify(ctx, task.execute(ctx))
    assert result.verified and task.check(ctx)
    assert ops.count("Создание TCP/IP-порта") == 1
    ctx.processes.installer.assert_called_once_with([str(tmp_path / "pnputil.exe"), "/add-driver", str(inf)], tmp_path)


@pytest.mark.parametrize("conflict", [state(port=True, protocol=2), state(port=True, ip="192.0.2.12"),
                                     state(queue=True, queueDriver="Other"), state(queue=True, queuePort="Other")])
def test_conflict_before_changes(tmp_path, conflict):
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.return_value = conflict
    with pytest.raises(SetupError):
        printers.parse(row()).execute(ctx)
    ctx.processes.installer.assert_not_called()
    assert ctx.processes.powershell.call_count == 1


def test_driver_error(tmp_path, monkeypatch):
    monkeypatch.setattr(printers, "system_dir", lambda: tmp_path)
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.return_value = state()
    ctx.processes.installer.return_value = 7
    result = printers.parse(row()).execute(ctx)
    assert result.status == Status.FAILED and result.code == 7


@pytest.mark.parametrize("already,stage,expected,stop", [
    (True, "verified", Status.SUCCEEDED, False), (False, "verified", Status.SUCCEEDED, False),
    (False, "already_configured", Status.SUCCEEDED, False), (True, "already_configured", Status.SKIPPED, False),
    (True, "", Status.NOT_VERIFIED, False), (True, 17, Status.PARTIAL, False),
    (False, 3010, Status.REBOOT_REQUIRED, False), (True, 1641, Status.REBOOT_REQUIRED, True),
    (True, "timeout", Status.PARTIAL, True),
])
def test_scanner_after_confirmed_print(tmp_path, monkeypatch, caplog, already, stage, expected, stop):
    ctx = Context(tmp_path, Mock())
    file = tmp_path / "scripts/scanners/сканер с пробелом.ps1"
    file.parent.mkdir(parents=True)
    file.touch()
    item = printers.parse(row(scanner_script=file.relative_to(tmp_path).as_posix()))
    inf = tmp_path / item.inf
    inf.parent.mkdir()
    inf.touch()
    monkeypatch.setattr(printers, "check_catalog", lambda _: None)
    current = state(driver=True, port=True, queue=already)
    def ps(op, script, **params):
        if script == printers.STATE:
            return current.copy()
        if op == "Создание очереди":
            assert not current["queue"]
            current["queue"] = True
        else:
            assert params["names"] == ["AppRoot", "IpAddress"]
            return {"policy": "RemoteSigned"}
    ctx.processes.powershell.side_effect = ps
    def scanner(*args):
        assert args == (file, tmp_path, ["-IpAddress", item.ip], 7200)
        assert current["queue"]
        if stage == "timeout":
            raise Uncertain("PID PowerShell 17")
        if isinstance(stage, int):
            return stage, b"", b"private"
        return 0, f"WS-RESULT {stage}".encode(), b""
    ctx.processes.script_file.side_effect = scanner
    entry = Entry("printers", item)
    def run(dry):
        return run_queue([entry], ctx, Event(), lambda *_: None, logging.getLogger("test"),
                         dry_run=dry, admin=True)[entry.key]
    assert run(True).status == Status.SKIPPED
    assert current["queue"] == already
    ctx.processes.script_file.assert_not_called()
    with caplog.at_level(logging.INFO):
        result = run(False)
    assert result.status == expected and result.stop == stop
    assert result.reboot == (stage in (3010, 1641))
    assert "RAW" in result.message and "private" not in result.message
    assert file.name in result.message and result.message in caplog.text
    assert "private" not in caplog.text
    if isinstance(stage, int):
        assert f"код={stage}," in caplog.text
    if stage == "timeout":
        assert "PID PowerShell 17" in caplog.text
    assert ctx.processes.script_file.call_count == 1
    ctx.processes.installer.assert_not_called()


@pytest.mark.parametrize("code", [5, 1641, 3010, 0])
def test_scanner_waits_for_print_verification(tmp_path, monkeypatch, code):
    item = printers.parse(row(scanner_script="scripts/scanners/example.ps1"))
    ctx = Context(tmp_path, Mock())
    ctx.processes.powershell.return_value = state()
    ctx.processes.installer.return_value = code
    monkeypatch.setattr(printers, "system_dir", lambda: tmp_path)
    if code == 0:
        with pytest.raises(SetupError, match="Конечная"):
            item.execute(ctx)
    else:
        assert item.execute(ctx).code == code
    ctx.processes.script_file.assert_not_called()
