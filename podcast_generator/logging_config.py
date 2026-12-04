import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from queue import Queue

LogEventQueue = Queue[tuple[str, object]]


class QueueLogHandler(logging.Handler):
    """Forward formatted log records to the GUI event queue."""

    def __init__(self, event_queue: LogEventQueue) -> None:
        super().__init__()
        self.event_queue = event_queue

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.event_queue.put(("log", self.format(record)))
        except Exception:
            self.handleError(record)


def configure_logging(log_path: Path, event_queue: LogEventQueue) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    for handler in list(root_logger.handlers):
        if getattr(handler, "_podcast_app_handler", False):
            root_logger.removeHandler(handler)
            handler.close()

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=2_000_000,
        backupCount=4,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler._podcast_app_handler = True  # type: ignore[attr-defined]

    gui_handler = QueueLogHandler(event_queue)
    gui_handler.setFormatter(formatter)
    gui_handler._podcast_app_handler = True  # type: ignore[attr-defined]

    root_logger.addHandler(file_handler)
    root_logger.addHandler(gui_handler)
