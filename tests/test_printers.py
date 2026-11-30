from unittest.mock import Mock
import pytest

from workstation_setup.core.config import SetupError
from workstation_setup.core.task import Context, Status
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
