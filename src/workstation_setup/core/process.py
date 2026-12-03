import base64
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread

from .config import SetupError, Uncertain


def system_dir() -> Path:
    if os.name != "nt":
        raise SetupError("Требуется Windows 10/11 x64")
    buf = ctypes.create_unicode_buffer(32768)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf)):
        raise SetupError("Не удалось определить системный каталог Windows")
    return Path(buf.value)


def elevated() -> bool:
    return os.name == "nt" and bool(ctypes.windll.shell32.IsUserAnAdmin())


def spawn(argv: list[str], **options):
    if not getattr(sys, "frozen", False):
        return subprocess.Popen(argv, shell=False, **options)
    # Windows наследует путь поиска DLL из родителя. Qt нужен каталог сборки,
    # внешнему установщику — его собственные библиотеки и системные пути.
    kernel = ctypes.windll.kernel32
    original = ctypes.create_unicode_buffer(32768)
    length = kernel.GetDllDirectoryW(len(original), original)
    if length >= len(original) or not kernel.SetDllDirectoryW(None):
        raise SetupError("Не удалось подготовить пути библиотек дочернего процесса")
    try:
        env = os.environ.copy()
        bundled = Path(sys._MEIPASS)
        env["PATH"] = os.pathsep.join(part for part in env.get("PATH", "").split(os.pathsep)
                                      if part and not Path(part.strip('"')).is_relative_to(bundled))
        return subprocess.Popen(argv, shell=False, env=env, **options)
    finally:
        if not kernel.SetDllDirectoryW(original.value or None):
            raise Uncertain("Не удалось восстановить пути библиотек после запуска процесса")


class Processes:
    def installer(self, argv: list[str], cwd: Path, timeout: int = 7200) -> int:
        # Установщик может оставаться интерактивным. Не перенаправляем его в pipe.
        proc = spawn(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            return proc.wait(timeout)
        except subprocess.TimeoutExpired as exc:
            Thread(target=proc.wait, daemon=True).start()
            raise Uncertain(f"Истекло ожидание установщика (PID {proc.pid}). Проверьте процесс.") from exc

    def powershell(self, operation: str, script: str, **params):
        # В команду попадает только фиксированный код, данные читаются отдельно.
        prefix = """
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$p = [Console]::In.ReadToEnd() | ConvertFrom-Json
try {
$result = & {
"""
        suffix = """
}
# Windows PowerShell 5.1 не выводит JSON для пустого результата.
if ($null -eq $result) {
    'null'
} else {
    ConvertTo-Json -InputObject $result -Depth 5 -Compress
}
} catch {
[Console]::Error.WriteLine($_.Exception.GetType().Name + ' / ' + $_.FullyQualifiedErrorId)
exit 1
}
"""
        encoded = base64.b64encode((prefix + script + suffix).encode("utf-16-le")).decode("ascii")
        system = system_dir()
        exe = system / "WindowsPowerShell/v1.0/powershell.exe"
        proc = spawn([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive",
                                 "-EncodedCommand", encoded], cwd=system,
                                creationflags=subprocess.CREATE_NO_WINDOW,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            out, err = proc.communicate(json.dumps(params, ensure_ascii=True).encode("ascii"), timeout=120)
        except subprocess.TimeoutExpired as exc:
            Thread(target=proc.communicate, daemon=True).start()
            raise Uncertain(f"{operation}: время ожидания истекло, PID {proc.pid}") from exc
        if proc.returncode:
            # Только класс ошибки и идентификатор, без исходного скрипта или входных данных.
            detail = err.decode("utf-8", "replace").strip().splitlines()
            diagnostic = next((line for line in detail if " / " in line and "<" not in line), "")
            raise SetupError(f"{operation}: код {proc.returncode}. {diagnostic[:300]}")
        try:
            return json.loads(out.decode("utf-8-sig"))
        except (UnicodeError, ValueError) as exc:
            raise Uncertain(f"{operation}: Windows вернула нечитаемый результат") from exc
