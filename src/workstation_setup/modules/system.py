from dataclasses import dataclass

from ..core.config import COMMON, Info, SetupError, field, keys
from ..core.scripts import Script
from ..core.task import Context, Result


@dataclass(frozen=True)
class SystemTask:
    info: Info
    script: Script
    timezone_id: str | None
    running_service: str | None

    def validate(self, ctx: Context) -> str:
        parameters = ["TimeZoneId"] if self.timezone_id else []
        checks = [self.script.validate(ctx, *parameters)]
        if self.timezone_id:
            exists = ctx.processes.powershell("Список часовых поясов",
                "@(Get-TimeZone -ListAvailable | Where-Object { $_.Id -eq $p.zone }).Count -eq 1",
                zone=self.timezone_id)
            if exists is not True:
                raise SetupError(f"Часовой пояс отсутствует в Windows: {self.timezone_id}")
            checks.append(f"Доступен часовой пояс {self.timezone_id}.")
        if self.running_service:
            running = ctx.processes.powershell("Проверка службы",
                "@(Get-Service | Where-Object { $_.Name -eq $p.name -and $_.Status -eq 'Running' }).Count -eq 1",
                name=self.running_service)
            if running is not True:
                raise SetupError(f"Служба {self.running_service} отсутствует или не запущена")
            checks.append(f"Служба {self.running_service} запущена.")
        return " ".join(checks)

    def check(self, ctx: Context) -> None:
        return None

    def execute(self, ctx: Context) -> Result:
        args = ["-TimeZoneId", self.timezone_id] if self.timezone_id else []
        return self.script.run(ctx, args, timeout=120)

    def verify(self, ctx: Context, result: Result) -> Result:
        return result


def parse(data):
    keys(data, COMMON | {"script", "preflight"})
    preflight = field(data, "preflight", dict, {})
    keys(preflight, {"timezone_id", "running_service"})
    return SystemTask(Info.parse(data), Script.parse(field(data, "script", str), "system"),
                      field(preflight, "timezone_id", str) if "timezone_id" in preflight else None,
                      field(preflight, "running_service", str) if "running_service" in preflight else None)
