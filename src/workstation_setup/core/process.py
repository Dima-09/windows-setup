import base64
import ctypes
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread

from .config import SetupError, Uncertain


_START_INSTALLER = """
$options = @{
    FilePath = [WildcardPattern]::Escape($p.file)
    WorkingDirectory = [WildcardPattern]::Escape($p.cwd)
}
if ($null -ne $p.arguments) { $options.ArgumentList = $p.arguments }
try {
    $process = Start-Process @options -Wait -PassThru
} catch {
    # Ошибки разрешения пути и запуска EXE в Windows PowerShell 5.1.
    if ($_.FullyQualifiedErrorId -in @(
        'FileOpenFailure,Microsoft.PowerShell.Commands.StartProcessCommand',
        'InvalidOperationException,Microsoft.PowerShell.Commands.StartProcessCommand'
    )) {
        return @{ launch_error = $_.FullyQualifiedErrorId.Split(',')[0] }
    }
    throw
}
$process.ExitCode
"""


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
    def __init__(self, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger(__name__)

    def script_policy_args(self) -> list[str]:
        scopes = self.powershell("Чтение областей ExecutionPolicy", """
$scopes = @{}
foreach ($entry in Get-ExecutionPolicy -List) {
    $scopes[$entry.Scope.ToString()] = $entry.ExecutionPolicy.ToString()
}
return $scopes
""")
        expected = {"MachinePolicy", "UserPolicy", "Process", "CurrentUser", "LocalMachine"}
        if not isinstance(scopes, dict) or scopes.keys() != expected or not all(
                isinstance(value, str) and value.strip() for value in scopes.values()):
            raise SetupError("Не удалось определить все области ExecutionPolicy для PS1")
        return ["-ExecutionPolicy", "RemoteSigned"] if set(scopes.values()) == {"Undefined"} else []

    def script_file(self, file: Path, root: Path, args: list[str], timeout: int) -> tuple[int, bytes, bytes]:
        exe = system_dir() / "WindowsPowerShell/v1.0/powershell.exe"
        policy = self.script_policy_args()
        self.logger.info("Запуск PS1 %s (политика: %s)", file,
                         "RemoteSigned для процесса" if policy else "заданная в Windows")
        proc = spawn([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", *policy, "-File", str(file),
                      "-AppRoot", str(root), *args], cwd=root, creationflags=subprocess.CREATE_NO_WINDOW,
                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, err = self._communicate(proc, file.name, timeout)
        return proc.returncode, out, err

    def installer(self, argv: list[str], cwd: Path, timeout: int = 7200) -> int:
        # Установщик может оставаться интерактивным. Не перенаправляем его в pipe.
        proc = spawn(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            return proc.wait(timeout)
        except subprocess.TimeoutExpired as exc:
            Thread(target=proc.wait, daemon=True).start()
            raise Uncertain(f"Истекло ожидание установщика (PID {proc.pid}). Проверьте процесс.") from exc

    def application_installer(self, argv: list[str], cwd: Path, timeout: int = 7200) -> int:
        params = {"file": argv[0], "cwd": str(cwd),
                  "arguments": subprocess.list2cmdline(argv[1:]) if len(argv) > 1 else None}
        result = self._powershell("Ожидание установщика", _START_INSTALLER, params, timeout, Uncertain)
        if isinstance(result, dict) and result.get("launch_error") in (
                "FileOpenFailure", "InvalidOperationException"):
            raise SetupError(f"Windows не запустила {argv[0]} ({result['launch_error']}). "
                             "Проверьте файл, рабочий каталог и разрешение на запуск.")
        if type(result) is not int or not -(2**31) <= result < 2**31:
            raise Uncertain("PowerShell не вернул код завершения установщика. Проверьте процессы.")
        return result & 0xFFFFFFFF  # Process.ExitCode — Int32, Windows возвращает DWORD.

    def powershell(self, operation: str, script: str, *, use_script_policy: bool = False, **params):
        return self._powershell(operation, script, params, 120, SetupError, use_script_policy=use_script_policy)

    def _powershell(self, operation: str, script: str, params: dict, timeout: int,
                    process_error: type[SetupError], *, use_script_policy: bool = False):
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
        policy = self.script_policy_args() if use_script_policy else []
        proc = spawn([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", *policy,
                                 "-EncodedCommand", encoded], cwd=system,
                                creationflags=subprocess.CREATE_NO_WINDOW,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, err = self._communicate(proc, operation, timeout, json.dumps(params, ensure_ascii=True).encode("ascii"))
        if proc.returncode:
            # Только класс ошибки и идентификатор, без исходного скрипта или входных данных.
            detail = err.decode("utf-8", "replace").strip().splitlines()
            diagnostic = next((line for line in detail if " / " in line and "<" not in line), "")
            raise process_error(f"{operation}: код PowerShell {proc.returncode}. {diagnostic[:300]}")
        try:
            return json.loads(out.decode("utf-8-sig"))
        except (UnicodeError, ValueError) as exc:
            raise Uncertain(f"{operation}: Windows вернула нечитаемый результат") from exc

    @staticmethod
    def _communicate(proc, operation: str, timeout: int, data: bytes | None = None):
        try:
            return proc.communicate(data, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            Thread(target=proc.communicate, daemon=True).start()
            raise Uncertain(f"{operation}: время ожидания истекло, PID PowerShell {proc.pid}") from exc
        except OSError as exc:
            raise Uncertain(f"{operation}: потеряна связь с PowerShell (PID PowerShell {proc.pid})") from exc
