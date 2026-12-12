"""Именованные снимки выбора. Ключ совпадает с Entry.key."""

from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from uuid import UUID, uuid4

from .config import SetupError

TaskKey = tuple[str, str]
NAME_LIMIT = 100
DESCRIPTION_LIMIT = 500


@dataclass(frozen=True)
class Preset:
    id: UUID
    name: str
    description: str
    tasks: frozenset[TaskKey]

    def __post_init__(self) -> None:
        if (
            not self.name.strip()
            or len(self.name) > NAME_LIMIT
            or not self.name.isprintable()
        ):
            raise SetupError(f"Укажите название длиной от 1 до {NAME_LIMIT} символов.")
        if (
            len(self.description) > DESCRIPTION_LIMIT
            or not self.description.isprintable()
        ):
            raise SetupError(
                f"Описание должно занимать одну строку до {DESCRIPTION_LIMIT} символов."
            )
        for key in self.tasks:
            for part in key:
                if (
                    not part.strip()
                    or not part.isprintable()
                    or any(c in part for c in r"\/:")
                ):
                    raise SetupError("Неверный идентификатор модуля или задачи.")

    def available(self, registered: AbstractSet[TaskKey]) -> frozenset[TaskKey]:
        return self.tasks.intersection(registered)

    def duplicate(self, names: set[str]) -> "Preset":
        return replace(self, id=uuid4(), name=unique_name(self.name, names))


def unique_name(name: str, names: set[str]) -> str:
    candidate = name
    number = 1
    while candidate.casefold() in names:
        number += 1
        suffix = f" ({number})"
        candidate = name[: NAME_LIMIT - len(suffix)] + suffix
    return candidate


def merge_presets(
    current: tuple[Preset, ...], incoming: tuple[Preset, ...]
) -> tuple[Preset, ...]:
    """Сохранить локальные записи при совпадении имени или UUID."""
    result = {p.id: p for p in current}
    names = {p.name.casefold() for p in current}
    for preset in incoming:
        if result.get(preset.id) == preset:
            continue
        if preset.id in result:
            preset = preset.duplicate(names)
        else:
            preset = replace(preset, name=unique_name(preset.name, names))
        result[preset.id] = preset
        names.add(preset.name.casefold())
    return tuple(result.values())
