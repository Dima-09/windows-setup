from dataclasses import dataclass

from ...core.config import Info, SetupError, keys
from ...core.task import Result, Status


# Сохраняем OEM-кодировку w32tm при чтении локализованного вывода.
STAMP = """
$enc = [Console]::OutputEncoding
try {
    [Console]::OutputEncoding = [Text.Encoding]::GetEncoding((Get-Culture).TextInfo.OEMCodePage)
    $lines = & "$env:SystemRoot/System32/w32tm.exe" /query /status
    if ($LASTEXITCODE -ne 0) { throw ('W32tmStatus_' + $LASTEXITCODE) }
} finally { [Console]::OutputEncoding = $enc }
foreach ($line in $lines) {
    if ($line -match '^(?:Last Successful Sync Time|Время последней успешной синхронизации)\\s*:\\s*(.+)$') {
        $dt = [datetime]::MinValue
        if ([datetime]::TryParse($Matches[1], [ref]$dt)) {
            return [pscustomobject]@{ time = $dt.Ticks.ToString(); recent = ([math]::Abs(((Get-Date) - $dt).TotalSeconds) -lt 120) }
        }
    }
}
return $null
"""


@dataclass(frozen=True)
class SyncRequest(Result):
    previous: str | None = None


@dataclass(frozen=True)
class SyncTime:
    info: Info

    @classmethod
    def parse(cls, info, params):
        keys(params, set())
        return cls(info)

    def validate(self, ctx):
        running = ctx.processes.powershell("Служба времени", "(Get-Service -Name W32Time).Status -eq 'Running'")
        if running is not True:
            raise SetupError("Служба времени Windows не запущена")
        return "Синхронизация с источником времени, настроенным в Windows"

    def check(self, ctx):
        return False

    def execute(self, ctx):
        ps = ctx.processes.powershell
        before = ps("Последняя синхронизация", STAMP)
        code = ps("Запрос синхронизации", """
& "$env:SystemRoot/System32/w32tm.exe" /resync | Out-Null
$LASTEXITCODE
""")
        if code != 0:
            return Result(Status.FAILED, f"w32tm /resync: код {code}. Проверьте службу, сеть и политику.", code)
        return SyncRequest(Status.NOT_VERIFIED, "Запрос синхронизации принят", code,
                           previous=before["time"] if before else None)

    def verify(self, ctx, result):
        current = ctx.processes.powershell("Проверка синхронизации", STAMP)
        if result.previous and current and current["recent"] and current["time"] != result.previous:
            return Result(Status.SUCCEEDED, "Windows сообщила о новой успешной синхронизации", 0, verified=True)
        return Result(Status.NOT_VERIFIED, "Запрос принят. Новую отметку успешной синхронизации подтвердить не удалось.", 0)
