from dataclasses import dataclass

from ...core.config import SetupError
from ...core.paths import expand
from ...core.process import system_dir
from ...core.task import Result, Status


@dataclass(frozen=True)
class ExeInstaller:
    args: tuple[str, ...]
    success_codes: tuple[int, ...]
    synchronous: bool

    def run(self, ctx, source):
        args = [expand(arg, ctx.root, source.root) for arg in self.args]
        code = ctx.processes.installer([str(source.installer), *args], source.cwd)
        ok = code in self.success_codes
        message = f"EXE завершился с кодом {code}."
        if not self.synchronous:
            message += " Окончание работы дочерних процессов не подтверждено."
        return Result(Status.NOT_VERIFIED if ok else Status.FAILED, message, code,
                      stop=not self.synchronous)


def msi_args(args):
    result = []
    for arg in args:
        switch = arg.strip().casefold().replace("-", "/", 1) if arg.startswith("-") else arg.strip().casefold()
        if switch == "/norestart":
            continue
        if switch in ("/forcerestart", "/promptrestart") or switch.split("=")[0].strip() in ("reboot", "rebootprompt"):
            raise SetupError("args: конфликт с обязательным /norestart")
        result.append(arg)
    return [*result, "/norestart"]


@dataclass(frozen=True)
class MsiInstaller:
    args: tuple[str, ...]
    success_codes: tuple[int, ...]

    def run(self, ctx, source):
        args = msi_args([expand(arg, ctx.root, source.root) for arg in self.args])
        code = ctx.processes.installer([str(system_dir() / "msiexec.exe"), "/i",
                                        str(source.installer), *args], source.cwd)
        if code in (1641, 3010):
            return Result(Status.REBOOT_REQUIRED, f"Windows Installer: код {code}", code,
                          reboot=True, stop=code == 1641)
        status = Status.NOT_VERIFIED if code in self.success_codes else Status.FAILED
        return Result(status, f"Windows Installer: код {code}", code)
