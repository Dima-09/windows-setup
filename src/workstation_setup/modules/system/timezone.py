from dataclasses import dataclass

from ...core.config import Info, SetupError, field, keys
from ...core.task import Result, Status


@dataclass(frozen=True)
class SetTimezone:
    info: Info
    timezone: str

    @classmethod
    def parse(cls, info, params):
        keys(params, {"timezone"})
        return cls(info, field(params, "timezone", str))

    def validate(self, ctx):
        available = ctx.processes.powershell("Список часовых поясов",
            "@(Get-TimeZone -ListAvailable | Where-Object { $_.Id -eq $p.zone }).Count -eq 1",
            zone=self.timezone)
        if available is not True:
            raise SetupError(f"Часовой пояс отсутствует в Windows: {self.timezone}")
        return f"Часовой пояс Windows: {self.timezone}"

    def check(self, ctx):
        current = ctx.processes.powershell("Текущий часовой пояс", "(Get-TimeZone).Id")
        return current.casefold() == self.timezone.casefold()

    def execute(self, ctx):
        ctx.processes.powershell("Установка часового пояса", "Set-TimeZone -Id $p.zone", zone=self.timezone)
        return Result(Status.NOT_VERIFIED, "Запрошено изменение часового пояса")

    def verify(self, ctx, result):
        if not self.check(ctx):
            raise SetupError("После изменения Windows сообщает другой часовой пояс")
        return Result(Status.SUCCEEDED, f"Подтверждён часовой пояс {self.timezone}", verified=True)
