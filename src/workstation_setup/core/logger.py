from datetime import datetime
import logging
import os
from pathlib import Path
from uuid import uuid4


def session_logger(root: Path) -> tuple[logging.Logger, Path | None]:
    session = uuid4().hex
    logger = logging.Logger("WorkstationSetup." + session, logging.INFO)
    name = f"{datetime.now():%Y%m%d-%H%M%S}-{session}.log"
    candidates = [root / "logs"]
    if os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "WorkstationSetup" / "logs")
    for directory in candidates:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / name
            stream = logging.FileHandler(path, mode="x", encoding="utf-8")
        except OSError:
            continue
        stream.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(stream)
        return logger, path
    logger.addHandler(logging.NullHandler())
    return logger, None
