from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .core.config import SetupError, load_catalog
from .core.task import Entry


@dataclass(frozen=True)
class Module:
    id: str
    title: str
    group: str
    parser: Callable
    version: int = 1


@dataclass(frozen=True)
class Page:
    module: Module
    entries: tuple[Entry, ...]
    error: str = ""


def pages(root: Path, modules: tuple[Module, ...]) -> list[Page]:
    loaded = []
    for module in modules:
        try:
            tasks = load_catalog(root / "configs" / f"{module.id}.toml", module.group,
                                 module.parser, module.version)
            loaded.append(Page(module, tuple(Entry(module.id, task) for task in tasks)))
        except SetupError as exc:
            loaded.append(Page(module, (), str(exc)))
    return loaded
