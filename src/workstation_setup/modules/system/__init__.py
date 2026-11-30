from ...core.config import COMMON, Info, SetupError, field, keys
from .time_sync import SyncTime
from .timezone import SetTimezone


HANDLERS = {"set_timezone": SetTimezone.parse, "sync_time": SyncTime.parse}


def parse(data):
    keys(data, COMMON | {"handler", "params"})
    handler = field(data, "handler", str)
    if handler not in HANDLERS:
        raise SetupError(f"handler: неизвестный обработчик {handler}")
    return HANDLERS[handler](Info.parse(data), field(data, "params", dict, {}))
