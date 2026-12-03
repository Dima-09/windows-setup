from dataclasses import dataclass, replace
from pathlib import Path

from ...core.config import COMMON, Info, SetupError, Uncertain, field, keys
from ...core.paths import expand, external, relative
from ...core.task import Result, Status
from .installers import ExeInstaller, MsiInstaller, msi_args
from .sources import SOURCES, IsoSource


@dataclass(frozen=True)
class Application:
    info: Info
    source_type: str
    kind: str
    path: str
    entrypoint: str | None
    cwd: str | None
    installer: ExeInstaller | MsiInstaller
    unmount: bool

    def source(self, ctx):
        path = external(ctx.root, self.path)
        return SOURCES[self.source_type](path, ctx.processes)

    def validate(self, ctx):
        source = self.source(ctx)
        if self.source_type == "iso":
            if source.path.suffix.lower() != ".iso" or not source.path.is_file():
                raise SetupError(f"Отсутствует образ ISO: {source.path}")
            return f"{source.path} → {self.entrypoint}. Содержимое проверяется после подключения."
        ready = source.prepare(self.entrypoint, self.cwd, self.kind)
        return f"{ready.installer} (рабочая папка {ready.cwd})"

    def check(self, ctx):
        return None  # Общей достоверной проверки установки произвольного продукта нет.

    def execute(self, ctx):
        source = self.source(ctx)
        result = None
        try:
            ready = source.prepare(self.entrypoint, self.cwd, self.kind)
            result = self.installer.run(ctx, ready)
        except (SetupError, OSError) as exc:
            result = Result(Status.FAILED, str(exc), stop=isinstance(exc, Uncertain))
        finally:
            if isinstance(source, IsoSource) and source.owned:
                if result is not None and not result.stop and self.unmount:
                    try:
                        source.release()
                    except (SetupError, OSError) as exc:
                        result = replace(result, status=Status.FAILED,
                                         message=f"{result.message} Ошибка отключения {source.path}: {exc}",
                                         stop=isinstance(exc, Uncertain))
                elif result is not None:
                    result = replace(result, message=f"{result.message} ISO оставлен подключённым: {source.path}")
        return result

    def verify(self, ctx, result):
        return result


def parse(data):
    keys(data, COMMON | {"source_type", "installer_type", "path", "entrypoint", "working_directory",
                         "args", "success_codes", "synchronous", "unmount_after_install"})
    source = field(data, "source_type", str)
    kind = field(data, "installer_type", str)
    if source not in SOURCES or kind not in ("exe", "msi"):
        raise SetupError("source_type / installer_type: неизвестный тип")
    if ("entrypoint" in data) != (source != "file"):
        raise SetupError("entrypoint: обязателен для каталога/ISO и запрещён для файла")
    entry = field(data, "entrypoint", str) if source != "file" else None
    cwd = field(data, "working_directory", str) if "working_directory" in data else None
    for value in (entry, cwd):
        if value is not None:
            relative(value)
    path = field(data, "path", str)
    if Path(entry or path).suffix.casefold() != "." + kind:
        raise SetupError("entrypoint/path: расширение установщика не соответствует installer_type")
    if source != "iso" and "unmount_after_install" in data:
        raise SetupError("unmount_after_install применяется только к ISO")
    args = field(data, "args", list, [])
    codes = field(data, "success_codes", list, [0, 3010, 1641] if kind == "msi" else [0])
    if any(type(arg) is not str or "\x00" in arg for arg in args):
        raise SetupError("args: требуется массив строк без NUL")
    for arg in args:
        expand(arg, Path("."), Path("."))
    if not codes or any(type(code) is not int for code in codes):
        raise SetupError("success_codes: требуется непустой массив целых")
    if kind == "msi":
        if "synchronous" in data:
            raise SetupError("synchronous применяется только к EXE")
        msi_args(args)
        installer = MsiInstaller(tuple(args), tuple(codes))
    else:
        if "synchronous" in data:
            field(data, "synchronous", bool)  # Совместимость со старыми записями EXE версии 1.
        installer = ExeInstaller(tuple(args), tuple(codes))
    return Application(Info.parse(data), source, kind, path, entry, cwd, installer,
                       field(data, "unmount_after_install", bool, True))
