from dataclasses import dataclass
from logging import getLogger
from threading import Event

import pytest

from workstation_setup.core.config import Info, SetupError, Uncertain
from workstation_setup.core.executor import run_queue
from workstation_setup.core.task import Entry, Result, Status


@dataclass
class Dummy:
    info: Info
    calls: list
    outcome: object = None
    invalid: bool = False
    already: bool = False

    def validate(self, ctx):
        self.calls.append(("validate", self.info.id))
        if self.invalid:
            raise SetupError("ресурс отсутствует")
        return "ok"

    def check(self, ctx):
        return self.already

    def execute(self, ctx):
        self.calls.append(("execute", self.info.id))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome or Result(Status.SUCCEEDED, "ok")

    def verify(self, ctx, result):
        return result


def entries():
    calls = []
    return [Entry("module", Dummy(Info(str(i), "Test", False), calls)) for i in range(2)]


def run(items, dry=False, admin=True, event=None, callback=lambda *_: None):
    return list(run_queue(items, None, event or Event(), callback, getLogger("test"),
                          dry_run=dry, admin=admin).values())


def test_preflight_all_before_any_change():
    items = entries()
    items[1].task.invalid = True
    assert [r.status for r in run(items)] == [Status.FAILED, Status.CANCELLED]
    assert items[0].task.calls == [("validate", "0"), ("validate", "1")]


@pytest.mark.parametrize("cause,second", [(SetupError("local"), Status.SUCCEEDED),
                                           (Uncertain("timeout"), Status.CANCELLED)])
def test_errors(cause, second):
    items = entries()
    items[0].task.outcome = cause
    assert [r.status for r in run(items)] == [Status.FAILED, second]


def test_order_skip_and_cancel():
    items = entries()
    items[0].task.already = True
    event = Event()
    result = run(items, event=event, callback=lambda e, r: event.set() if r.verified else None)
    assert [r.status for r in result] == [Status.SKIPPED, Status.CANCELLED]


def test_dry_and_privileges():
    items = entries()
    assert all(r.status == Status.SKIPPED for r in run(items, dry=True, admin=False))
    assert all(r.status == Status.FAILED for r in run(items, admin=False))
    assert all(op == "validate" for op, _ in items[0].task.calls)
