"""Строгая схема внешних конфигураций."""
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import tomllib


class SetupError(Exception):
    """Диагностика, пригодная для оператора."""


class Uncertain(SetupError):
    """Процесс или системная операция ещё могут выполняться."""


def keys(data: dict, allowed: set[str]) -> None:
    extra = data.keys() - allowed
    if extra:
        raise SetupError("Неизвестные поля: " + ", ".join(sorted(extra)))


def field(data: dict, key: str, kind: type, default=...):
    value = data.get(key, default)
    if type(value) is not kind:
        raise SetupError(f"{key}: требуется значение типа {kind.__name__}")
    if kind is str and (not value.strip() or "\x00" in value):
        raise SetupError(f"{key}: требуется непустая строка без NUL")
    return value


@dataclass(frozen=True)
class Info:
    id: str
    name: str
    default_selected: bool

    @classmethod
    def parse(cls, data):
        return cls(field(data, "id", str), field(data, "name", str),
                   field(data, "default_selected", bool, False))


COMMON = {"id", "name", "default_selected"}


def load_catalog(path: Path, group: str, parser: Callable, version: int = 1) -> tuple:
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
        keys(data, {"schema_version", group})
        actual = field(data, "schema_version", int)
        if actual != version:
            hint = ""
            if group == "tasks" and actual == 1 and version == 2:
                hint = ". Перенесите handler/params в script и preflight по инструкции в README.md"
            raise SetupError(f"schema_version: требуется версия {version}{hint}")
        records = field(data, group, list, [])
        tasks = []
        seen = set()
        for index, record in enumerate(records, 1):
            if not isinstance(record, dict):
                raise SetupError(f"{group}[{index}]: требуется таблица")
            try:
                task = parser(record)
                if task.info.id in seen:
                    raise SetupError("id: повторяющийся идентификатор")
                seen.add(task.info.id)
                tasks.append(task)
            except SetupError as exc:
                raise SetupError(f"{group}[{index}] ({record.get('id', '?')}): {exc}") from exc
        return tuple(tasks)
    except (OSError, UnicodeError, ValueError, SetupError) as exc:
        raise SetupError(f"{path}: {exc}") from exc
