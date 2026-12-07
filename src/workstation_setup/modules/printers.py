from dataclasses import dataclass, replace
from ipaddress import IPv4Address, AddressValueError

from ..core.config import COMMON, Info, SetupError, Uncertain, field, keys
from ..core.paths import external
from ..core.process import system_dir
from ..core.scripts import Script
from ..core.task import Result, Status
from .driver_package import check_catalog


STATE = """
if ((Get-Service -Name Spooler).Status -ne 'Running') { throw 'SpoolerStopped' }
$driver = @(Get-PrinterDriver | Where-Object { $_.Name -eq $p.driver })
$port = @(Get-PrinterPort | Where-Object { $_.Name -eq $p.port })
$tcp = @(Get-CimInstance Win32_TCPIPPrinterPort | Where-Object { $_.Name -eq $p.port })
$queue = @(Get-Printer | Where-Object { $_.Name -eq $p.name })
[pscustomobject]@{
    driver = ($driver.Count -gt 0)
    port = ($port.Count -gt 0)
    ip = [string]$tcp[0].HostAddress
    number = [int]$tcp[0].PortNumber
    protocol = [int]$tcp[0].Protocol
    queue = ($queue.Count -gt 0)
    queueDriver = [string]$queue[0].DriverName
    queuePort = [string]$queue[0].PortName
}
"""

REGISTER_DRIVER = """
$hash = (Get-FileHash -LiteralPath $p.inf -Algorithm SHA256).Hash
$name = [IO.Path]::GetFileName($p.inf)
$matchesInf = @(Get-WindowsDriver -Online | Where-Object {
    [IO.Path]::GetFileName($_.OriginalFileName) -eq $name -and
    (Get-FileHash -LiteralPath $_.OriginalFileName -Algorithm SHA256).Hash -eq $hash
})
if ($matchesInf.Count -ne 1) { throw 'DriverStoreInfNotUnique' }
Add-PrinterDriver -Name $p.driver -InfPath $matchesInf[0].OriginalFileName
"""


@dataclass(frozen=True)
class Printer:
    info: Info
    ip: str
    number: int
    driver: str
    inf: str
    scanner_script: Script | None = None

    @property
    def port(self):
        return f"WS_{self.ip}_{self.number}"

    def state(self, ctx):
        state = ctx.processes.powershell("Проверка службы, драйвера, порта и очереди", STATE,
                                         driver=self.driver, port=self.port, name=self.info.name)
        if state["port"] and (state["ip"] != self.ip or state["number"] != self.number or state["protocol"] != 1):
            raise SetupError(f"Конфликт TCP/IP-порта {self.port}: проверьте RAW, адрес и номер")
        if state["queue"] and (state["queueDriver"].casefold() != self.driver.casefold()
                               or state["queuePort"].casefold() != self.port.casefold()):
            raise SetupError(f"Очередь {self.info.name} уже использует другой драйвер или порт")
        return state

    def validate(self, ctx):
        if self.scanner_script is None:
            return self.validate_print(ctx)
        try:
            detail = self.validate_print(ctx)
        except (SetupError, OSError) as print_error:
            try:
                self.scanner_script.validate(ctx, "IpAddress")
            except (SetupError, OSError) as scanner_error:
                unknown = isinstance(print_error, Uncertain) or isinstance(scanner_error, Uncertain)
                error = Uncertain if unknown else SetupError
                raise error(f"{print_error}. Сканер: {scanner_error}") from scanner_error
            raise
        return detail + ". Сканер: " + self.scanner_script.validate(ctx, "IpAddress")

    def validate_print(self, ctx):
        inf = external(ctx.root, self.inf)
        if inf.suffix.lower() != ".inf" or not inf.is_file():
            raise SetupError(f"INF пакета драйвера отсутствует: {inf}")
        check_catalog(inf)
        self.state(ctx)
        return f"{self.info.name}, {self.driver}, RAW {self.ip}:{self.number}, {inf}"

    def check(self, ctx):
        return None if self.scanner_script else self.print_ready(self.state(ctx))

    @staticmethod
    def print_ready(state):
        return all(state[key] for key in ("driver", "port", "queue"))

    def execute(self, ctx):
        state = self.state(ctx)
        already = self.print_ready(state)
        if not already:
            failure = self.configure_print(ctx, state)
            if failure:
                return failure
            if not self.print_ready(self.state(ctx)):
                raise SetupError("Конечная конфигурация принтера не совпала с заданной")
        confirmed = "Проверены очередь, драйвер, адрес и RAW-порт."
        if not self.scanner_script:
            return Result(Status.SKIPPED if already else Status.SUCCEEDED, confirmed, verified=True)
        try:
            scanner = self.scanner_script.run(ctx, ["-IpAddress", self.ip], timeout=7200)
        except (SetupError, OSError) as exc:
            unknown = isinstance(exc, Uncertain)
            detail = "Состояние сканера неизвестно" if unknown else "Ошибка сканера"
            return Result(Status.PARTIAL, f"{confirmed} {detail} ({self.scanner_script.path}): {exc}", stop=unknown)
        status = scanner.status
        if status == Status.FAILED:
            status = Status.PARTIAL
        elif status == Status.SKIPPED and not already:
            status = Status.SUCCEEDED
        return replace(scanner, status=status, message=f"{confirmed} Сканер: {scanner.message}")

    def configure_print(self, ctx, state):
        ps = ctx.processes.powershell
        if not state["driver"]:
            inf = str(external(ctx.root, self.inf))
            code = ctx.processes.installer([str(system_dir() / "pnputil.exe"), "/add-driver", inf], system_dir())
            if code in (3010, 1641):
                return Result(Status.REBOOT_REQUIRED, "После перезагрузки повторите задачу принтера",
                              code, reboot=True, stop=code == 1641)
            if code:
                return Result(Status.FAILED, f"Пакет драйвера отклонён, pnputil: {code}", code)
            ps("Регистрация драйвера из Driver Store", REGISTER_DRIVER, inf=inf, driver=self.driver)
        if not state["port"]:
            ps("Создание TCP/IP-порта",
               "Add-PrinterPort -Name $p.name -PrinterHostAddress $p.ip -PortNumber $p.number",
               name=self.port, ip=self.ip, number=self.number)
        if not state["queue"]:
            ps("Создание очереди", "Add-Printer -Name $p.name -DriverName $p.driver -PortName $p.port",
               name=self.info.name, driver=self.driver, port=self.port)

    def verify(self, ctx, result):
        return result


def parse(data):
    keys(data, COMMON | {"ip", "port", "protocol", "driver_name", "driver_inf", "scanner_script"})
    try:
        address = str(IPv4Address(field(data, "ip", str)))
    except AddressValueError as exc:
        raise SetupError("ip: требуется адрес IPv4") from exc
    number = field(data, "port", int, 9100)
    if not 1 <= number <= 65535 or field(data, "protocol", str, "raw") != "raw":
        raise SetupError("port/protocol: поддерживается RAW, номер 1–65535")
    return Printer(Info.parse(data), address, number, field(data, "driver_name", str),
                   field(data, "driver_inf", str),
                   Script.parse(field(data, "scanner_script", str), "scanners") if "scanner_script" in data else None)
