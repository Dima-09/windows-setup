from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from .config import Info
from .process import Processes


class Status(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    SKIPPED = "skipped"
    FAILED = "failed"
    PARTIAL = "partial"
    REBOOT_REQUIRED = "reboot_required"
    CANCELLED = "cancelled"
    NOT_VERIFIED = "not_verified"


@dataclass(frozen=True)
class Context:
    root: Path
    processes: Processes


@dataclass(frozen=True)
class Result:
    status: Status
    message: str
    code: int | None = None
    verified: bool = False
    stop: bool = False
    reboot: bool = False
    duration: float = 0.0


class Task(Protocol):
    info: Info

    def validate(self, ctx: Context) -> str: ...
    def check(self, ctx: Context) -> bool | None: ...
    def execute(self, ctx: Context) -> Result: ...
    def verify(self, ctx: Context, result: Result) -> Result: ...


@dataclass(frozen=True)
class Entry:
    module: str
    task: Task

    @property
    def key(self) -> tuple[str, str]:
        return self.module, self.task.info.id
