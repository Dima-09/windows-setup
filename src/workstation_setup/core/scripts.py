"""Контракт внешних файлов Windows PowerShell из доверенного комплекта."""
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from .config import SetupError
from .paths import relative
from .task import Context, Result, Status


_PREFLIGHT = """
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) {
    return 'Требуется Windows PowerShell 5.1'
}
$policy = (Get-ExecutionPolicy).ToString()
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($p.file, [ref]$null, [ref]$errors)
if ($errors.Count) { return ('Ошибка синтаксиса PS1, строка ' + $errors[0].Extent.StartLineNumber) }
$declared = @($ast.ParamBlock.Parameters | ForEach-Object { $_.Name.VariablePath.UserPath })
foreach ($arg in $p.names) {
    if ($arg -notin $declared) { return ('В param(...) отсутствует параметр ' + $arg) }
}
foreach ($parameter in $ast.ParamBlock.Parameters) {
    if ($parameter.Name.VariablePath.UserPath -in $p.names) { continue }
    foreach ($attribute in $parameter.Attributes) {
        if ($attribute.TypeName.Name -notin 'Parameter','ParameterAttribute') { continue }
        foreach ($named in $attribute.NamedArguments) {
            if ($named.ArgumentName -eq 'Mandatory' -and $named.Argument.Extent.Text -ne '$false') {
                return ('Не задан обязательный параметр ' + $parameter.Name.VariablePath.UserPath)
            }
        }
    }
}
if ($policy -eq 'Restricted') { return 'Политика Restricted запрещает выполнение PS1' }
return @{ policy = $policy }
"""


@dataclass(frozen=True)
class Script:
    path: PureWindowsPath
    folder: str

    @classmethod
    def parse(cls, value: str, folder: str):
        relative(value)
        path = PureWindowsPath(value)
        if (not path.is_relative_to(PureWindowsPath("scripts", folder)) or path.suffix.lower() != ".ps1"
                or any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                       or any(ord(c) < 32 or c in '<>"|?*' for c in part) for part in path.parts)):
            raise SetupError(f"Ожидается файл PS1 внутри scripts/{folder}: {value}")
        return cls(path, folder)

    def resolve(self, root: Path) -> Path:
        root = root.resolve(strict=True)
        allowed = root / "scripts" / self.folder
        try:
            path = root.joinpath(*self.path.parts).resolve(strict=True)
        except (FileNotFoundError, RuntimeError) as exc:
            raise SetupError(f"Файл скрипта отсутствует или ссылка недоступна: {self.path}") from exc
        # Сравниваем с каталогом поставки до раскрытия ссылок в scripts и его подкаталоге.
        if not path.is_relative_to(allowed) or path.suffix.lower() != ".ps1" or not path.is_file():
            raise SetupError(f"Требуется обычный PS1 внутри {allowed}: {self.path}")
        return path

    def validate(self, ctx: Context, *parameters: str) -> str:
        file = self.resolve(ctx.root)
        probe = ctx.processes.powershell("Предварительная проверка PS1", _PREFLIGHT,
                                         use_script_policy=True, file=str(file), names=["AppRoot", *parameters])
        if isinstance(probe, str):
            raise SetupError(f"{self.path}: {probe}")
        return (f"{self.path}: проверены файл, параметры и PowerShell 5.1 (политика {probe['policy']}). "
                "Внутренние зависимости скрипта и оборудование не проверялись.")

    def run(self, ctx: Context, args: list[str], timeout: int) -> Result:
        file = self.resolve(ctx.root)
        code, out, err = ctx.processes.script_file(file, ctx.root, args, timeout)
        lines = out.decode("utf-8-sig", errors="replace").splitlines()
        messages = (line.removeprefix("WS-MESSAGE ") for line in lines if line.startswith("WS-MESSAGE "))
        detail = next(messages, "")
        detail = "".join(c for c in detail if c.isprintable())[:300]
        prefix = f"{self.path}: "
        if code in (3010, 1641):
            return Result(Status.REBOOT_REQUIRED, prefix + "требуется перезагрузка. " + detail,
                          code, reboot=True, stop=code == 1641)
        if code:
            if b"PSSecurityException" in err or b"UnauthorizedAccess" in err:
                detail = "Windows отклонила запуск. Проверьте разрешения, подпись и политику."
            return Result(Status.FAILED, prefix + f"ошибка PowerShell (код {code}). " + detail, code)
        markers = [line for line in lines if line.startswith("WS-RESULT ")]
        if markers == ["WS-RESULT verified"]:
            return Result(Status.SUCCEEDED, prefix + "скрипт подтвердил настройку. " + detail, code, verified=True)
        if markers == ["WS-RESULT already_configured"]:
            return Result(Status.SKIPPED, prefix + "настройка уже подтверждена. " + detail, code, verified=True)
        return Result(Status.NOT_VERIFIED, prefix + "конечная настройка не подтверждена. " + detail, code)
