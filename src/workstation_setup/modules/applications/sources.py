from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep

from ...core.config import SetupError, Uncertain
from ...core.paths import inside


@dataclass(frozen=True)
class Prepared:
    root: Path
    installer: Path
    cwd: Path


class Source:
    def __init__(self, path: Path, processes):
        self.path = path
        self.processes = processes

    def root(self) -> Path:
        return self.path

    def prepare(self, entrypoint, working_directory, kind):
        root = self.root()
        installer = inside(root, entrypoint) if entrypoint is not None else inside(root, self.path.name)
        if installer.suffix.lower() != "." + kind or not installer.is_file():
            raise SetupError(f"Установщик .{kind} отсутствует или имеет неверный тип: {installer}")
        cwd = installer.parent if working_directory is None else inside(root, working_directory)
        if not cwd.is_dir():
            raise SetupError(f"Рабочая папка отсутствует: {cwd}")
        return Prepared(root, installer, cwd)


class FileSource(Source):
    def root(self):
        return self.path.parent


class DirectorySource(Source):
    pass


class IsoSource(Source):
    def __init__(self, path, processes):
        super().__init__(path, processes)
        self.owned = False

    def root(self):
        ps = self.processes.powershell
        attached = ps("Состояние ISO", "(Get-DiskImage -ImagePath $p.path).Attached", path=str(self.path))
        if type(attached) is not bool:
            raise SetupError(f"Не удалось определить состояние ISO: {self.path}")
        if not attached:
            try:
                ok = ps("Монтирование ISO",
                        "(Mount-DiskImage -ImagePath $p.path -PassThru).Attached", path=str(self.path))
            except (Uncertain, SetupError) as exc:
                raise Uncertain(f"{exc}. Проверьте подключение образа {self.path}") from exc
            if ok is not True:
                raise Uncertain(f"Владение образом не подтверждено: {self.path}")
            self.owned = True
        deadline = monotonic() + 15
        while True:
            volumes = ps("Том ISO", """
$v = @(Get-DiskImage -ImagePath $p.path | Get-Volume)
$letters = @($v | ForEach-Object { [string]$_.DriveLetter })
$ready = $letters.Count -eq 1 -and $letters[0] -match '^[A-Za-z]$' -and
    (Test-Path -LiteralPath ($letters[0] + ':/') -PathType Container)
[pscustomobject]@{ letters = $letters; ready = $ready }
""", path=str(self.path))
            letters = volumes["letters"]
            if len(letters) > 1:
                raise SetupError(f"У образа несколько томов: {self.path}")
            if volumes["ready"] and len(letters) == 1 and letters[0] in tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"):
                return Path(letters[0] + ":/")
            if monotonic() >= deadline:
                raise SetupError(f"У тома ISO не появилась буква диска: {self.path}")
            sleep(.25)

    def release(self):
        self.processes.powershell("Отключение ISO", "Dismount-DiskImage -ImagePath $p.path | Out-Null",
                                  path=str(self.path))
        self.owned = False


SOURCES = {"file": FileSource, "directory": DirectorySource, "iso": IsoSource}
