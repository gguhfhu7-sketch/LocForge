"""Central logging for LocForge.

Provides:
- A rotating file logger under the writable data directory.
- An in-memory ring buffer that the UI "گزارش خطاها و وضعیت عملیات" page
  reads through the bridge.
"""

import logging
import threading
from datetime import datetime
from logging.handlers import RotatingFileHandler

from core.utils.paths import logs_dir

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
BUFFER_CAPACITY = 500

_buffer_lock = threading.Lock()
_buffer = []
_buffer_seq = 0

_configured = False


class MemoryBufferHandler(logging.Handler):
    """Keeps the most recent log records in memory for the UI."""

    def emit(self, record):
        global _buffer_seq
        entry = {
            "seq": 0,
            "time": datetime.fromtimestamp(record.created).strftime("%H:%M:%S"),
            "date": datetime.fromtimestamp(record.created).strftime("%Y-%m-%d"),
            "level": record.levelname,
            "source": record.name,
            "message": record.getMessage(),
        }
        with _buffer_lock:
            _buffer_seq += 1
            entry["seq"] = _buffer_seq
            _buffer.append(entry)
            if len(_buffer) > BUFFER_CAPACITY:
                del _buffer[: len(_buffer) - BUFFER_CAPACITY]


def setup_logging(level=logging.INFO):
    """Configure root logger. Safe to call multiple times."""
    global _configured
    if _configured:
        return

    root = logging.getLogger()
    root.setLevel(level)

    file_handler = None
    try:
        file_handler = RotatingFileHandler(
            logs_dir() / "locforge.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    except OSError:
        pass  # Logging to file is best-effort only.

    formatter = logging.Formatter(LOG_FORMAT)

    if file_handler is not None:
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    memory_handler = MemoryBufferHandler()
    memory_handler.setFormatter(formatter)
    root.addHandler(memory_handler)

    # Quieten noisy third party loggers.
    for name in ("urllib3", "httpx", "openai", "openai._base_client"):
        logging.getLogger(name).setLevel(logging.WARNING)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    setup_logging()
    return logging.getLogger(name)


def get_recent_logs(limit=None, min_level=None):
    """Return recent log entries for the UI (newest first)."""
    with _buffer_lock:
        entries = list(_buffer)
    if min_level:
        order = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
        threshold = order.get(str(min_level).upper(), 0)
        entries = [e for e in entries if order.get(e["level"], 0) >= threshold]
    entries.reverse()
    if limit:
        entries = entries[:limit]
    return entries


def clear_memory_logs():
    with _buffer_lock:
        _buffer.clear()


def log_path():
    try:
        return str(logs_dir() / "locforge.log")
    except OSError:
        return ""
