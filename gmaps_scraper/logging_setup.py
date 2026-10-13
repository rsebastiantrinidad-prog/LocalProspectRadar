"""Configuración de logging: consola + archivo rotativo en logs/."""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from gmaps_scraper.config import LOG_BACKUP_COUNT, LOG_DIR, LOG_MAX_BYTES

FILE_FORMAT = "%(asctime)s %(levelname)-7s [%(process)d] %(name)s: %(message)s"
CONSOLE_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(verbose: bool = False, log_name: str = "scraper.log") -> Path:
    """Configura el logger raíz. El archivo siempre registra DEBUG (con tracebacks); la consola INFO o DEBUG."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / log_name

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    file_handler = RotatingFileHandler(
        log_path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8", delay=True
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(FILE_FORMAT))
    root.addHandler(file_handler)

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    console.setFormatter(logging.Formatter(CONSOLE_FORMAT, datefmt="%H:%M:%S"))
    root.addHandler(console)

    # Librerías ruidosas: solo advertencias.
    for noisy in ("asyncio", "urllib3", "filelock", "tldextract", "PIL", "watchdog"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    def _log_uncaught(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logging.getLogger("gmaps_scraper").critical("Excepción no controlada", exc_info=(exc_type, exc, tb))

    sys.excepthook = _log_uncaught
    return log_path
