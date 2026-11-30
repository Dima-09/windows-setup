from collections.abc import Callable, Sequence
from dataclasses import replace
import logging
from threading import Event
from time import monotonic

from .config import SetupError, Uncertain
from .task import Context, Entry, Result, Status


def run_queue(entries: Sequence[Entry], ctx: Context, cancel: Event,
              publish: Callable[[Entry, Result], None], logger: logging.Logger,
              *, dry_run: bool, admin: bool) -> dict[tuple[str, str], Result]:
    snapshot = tuple(entries)
    results = {}

    def report(entry, result):
        results[entry.key] = result
        logger.info("%s/%s %s %s (код=%s, %.2f с)", *entry.key, result.status.value,
                    result.message, result.code, result.duration)
        publish(entry, result)

    blocked = False
    for entry in snapshot:
        if cancel.is_set():
            report(entry, Result(Status.CANCELLED, "Предварительная проверка остановлена оператором"))
            continue
        try:
            if not admin and not dry_run:
                raise SetupError("Запустите программу с правами администратора")
            detail = entry.task.validate(ctx)
            if dry_run:
                report(entry, Result(Status.SKIPPED, "Предварительная проверка: " + detail))
            else:
                logger.info("%s/%s проверено: %s", *entry.key, detail)
        except (SetupError, OSError, RuntimeError) as exc:
            report(entry, Result(Status.FAILED, str(exc), stop=isinstance(exc, Uncertain)))
            blocked = True
    if dry_run:
        return results
    stop_reason = "Предварительная проверка очереди выявила ошибки" if blocked else ""
    for entry in snapshot:
        if entry.key in results:
            continue
        if cancel.is_set() or stop_reason:
            report(entry, Result(Status.CANCELLED, stop_reason or "Остановлено оператором"))
            continue
        started = monotonic()
        report(entry, Result(Status.RUNNING, "Проверка состояния и выполнение"))
        try:
            task = entry.task
            current = task.check(ctx)
            if current is None:
                logger.info("%s/%s нет независимой проверки текущего состояния", *entry.key)
            if current is True:
                result = Result(Status.SKIPPED, "Требуемая конфигурация уже установлена", verified=True)
            else:
                result = task.execute(ctx)
                if not result.stop and result.status not in (Status.FAILED, Status.REBOOT_REQUIRED):
                    result = task.verify(ctx, result)
        except Uncertain as exc:
            result = Result(Status.FAILED, str(exc), stop=True)
        except (SetupError, OSError) as exc:
            result = Result(Status.FAILED, str(exc))
        except Exception as exc:
            logger.error("Внутренняя ошибка на этапе выполнения: %s", type(exc).__name__)
            result = Result(Status.FAILED, "Внутренняя ошибка. Очередь остановлена.", stop=True)
        report(entry, replace(result, duration=monotonic() - started))
        if result.stop:
            stop_reason = "Очередь остановлена: " + result.message
    return results
