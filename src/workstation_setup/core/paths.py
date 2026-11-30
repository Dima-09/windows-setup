from pathlib import Path, PureWindowsPath
import re

from .config import SetupError


def external(root: Path, value: str) -> Path:
    win = PureWindowsPath(value)
    if win.anchor and not win.is_absolute():
        raise SetupError(f"Неоднозначный путь: {value}")
    return (root / value).resolve()


def relative(value: str) -> None:
    path = PureWindowsPath(value)
    if path.anchor or ".." in path.parts or ":" in value:
        raise SetupError(f"Ожидается путь внутри источника: {value}")


def inside(root: Path, value: str) -> Path:
    relative(value)
    candidate = (root / value).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise SetupError(f"Ссылка ведёт за пределы источника: {value}")
    return candidate


def expand(argument: str, app_root: Path, source_root: Path) -> str:
    values = {"{app_root}": str(app_root), "{source_root}": str(source_root)}
    def replace(match):
        if match.group() not in values:
            raise SetupError("args: неизвестная подстановка в фигурных скобках")
        return values[match.group()]
    return re.sub(r"\{[^{}]*\}|[{}]", replace, argument)
