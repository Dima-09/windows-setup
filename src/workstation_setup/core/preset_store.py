"""Проверка формата и атомарная запись переносимых пресетов."""

import json
import os
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from .config import SetupError, field
from .presets import Preset

MAX_BYTES = 4 * 1024 * 1024


def _object(pairs: list[tuple]) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise SetupError("Повторяющееся поле JSON.")
    return data


def _record(data: object, allowed: set[str]) -> None:
    if not isinstance(data, dict) or data.keys() - allowed:
        raise SetupError("Ожидается объект JSON без посторонних полей.")


def _parse(data: dict) -> Preset:
    _record(data, {"id", "name", "description", "tasks"})
    tasks = set()
    for ref in field(data, "tasks", list):
        _record(ref, {"module", "id"})
        key = field(ref, "module", str), field(ref, "id", str)
        if key in tasks:
            raise SetupError("Задача указана дважды.")
        tasks.add(key)
    description = data.get("description", "")
    if not isinstance(description, str):
        raise SetupError("Описание должно быть строкой.")
    return Preset(
        UUID(field(data, "id", str)),
        field(data, "name", str).strip(),
        description,
        frozenset(tasks),
    )


def _check_unique(presets: tuple[Preset, ...]) -> None:
    if len({p.id for p in presets}) != len(presets):
        raise SetupError("Повторяющийся UUID пресета.")
    if len({p.name.casefold() for p in presets}) != len(presets):
        raise SetupError("Названия пресетов должны быть уникальными.")


def load_presets(path: Path, *, missing_ok: bool = False) -> tuple[Preset, ...]:
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise SetupError("Файл пресетов превышает 4 МиБ.")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object)
        _record(data, {"schema_version", "presets"})
        if field(data, "schema_version", int) != 1:
            raise SetupError("Поддерживается только версия 1 файла пресетов.")
        presets = tuple(_parse(item) for item in field(data, "presets", list))
        _check_unique(presets)
        return presets
    except OSError as exc:
        if missing_ok and isinstance(exc, FileNotFoundError):
            return ()
        raise SetupError(f"Не удалось прочитать {path}: {exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise SetupError(
            "Проверьте формат JSON, кодировку UTF-8 и UUID пресетов."
        ) from exc


def save_presets(path: Path, presets: tuple[Preset, ...]) -> None:
    _check_unique(presets)
    records = [
        {
            "id": str(p.id),
            "name": p.name,
            "description": p.description,
            "tasks": [{"module": m, "id": i} for m, i in sorted(p.tasks)],
        }
        for p in presets
    ]
    raw = json.dumps(
        {"schema_version": 1, "presets": records}, ensure_ascii=False, indent=2
    )
    payload = raw.encode("utf-8")
    if len(payload) > MAX_BYTES:
        raise SetupError("Файл пресетов превышает 4 МиБ.")
    temporary = None
    try:
        with NamedTemporaryFile(
            dir=path.parent, prefix=".presets-", suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    except OSError as exc:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink()
        raise SetupError(
            f"Не удалось сохранить {path}. Проверьте права и место на диске. {exc}"
        ) from exc
