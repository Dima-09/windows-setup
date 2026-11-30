from unittest.mock import Mock
import pytest

from workstation_setup.core.config import SetupError
from workstation_setup.core.task import Context, Status
from workstation_setup.modules import system


def task(handler, **params):
    return system.parse(dict(id="a", name="Настройка", handler=handler, params=params))


@pytest.mark.parametrize("name,params", [("custom", {}), ("sync_time", {"server":"example"}),
                                         ("set_timezone", {}), ("set_timezone", {"timezone": False})])
def test_schema(name, params):
    with pytest.raises(SetupError):
        task(name, **params)


def test_timezone():
    ctx = Context(None, Mock())
    item = task("set_timezone", timezone="Example")
    ctx.processes.powershell.side_effect = [True, "Old", None, "Example"]
    assert item.validate(ctx) and not item.check(ctx)
    assert item.verify(ctx, item.execute(ctx)).verified
    assert ctx.processes.powershell.call_args_list[2].kwargs == {"zone": "Example"}


@pytest.mark.parametrize("before,after,expected", [
    ({"time":"1"}, {"time":"2", "recent":True}, Status.SUCCEEDED),
    ({"time":"1"}, {"time":"2", "recent":False}, Status.NOT_VERIFIED),
    ({"time":"1"}, {"time":"1", "recent":True}, Status.NOT_VERIFIED), (None, None, Status.NOT_VERIFIED)])
def test_sync(before, after, expected):
    ctx = Context(None, Mock())
    item = task("sync_time")
    ctx.processes.powershell.side_effect = [True, before, 0, after]
    assert item.validate(ctx)
    assert item.verify(ctx, item.execute(ctx)).status == expected


def test_service_and_policy():
    ctx = Context(None, Mock())
    item = task("sync_time")
    ctx.processes.powershell.side_effect = [False, None, 5]
    with pytest.raises(SetupError, match="Служба"):
        item.validate(ctx)
    assert item.execute(ctx).status == Status.FAILED
