import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app_core.config import LOG_BACKUP_COUNT, LOG_DIR, LOG_FILE_NAME, LOG_LEVEL, LOG_MAX_BYTES

_configured = False


def _level_from_name(name: str) -> int:
    return getattr(logging, (name or "INFO").strip().upper(), logging.INFO)


def setup_logging(app=None) -> None:
    """Configura logging de produção com rotação em logs/server.log.

    A função é idempotente: pode ser chamada pelo app Flask e pelo Waitress sem
    duplicar handlers. Logs específicos antigos, como monitor.log e
    websockify_errors.log, continuam existindo para diagnóstico pontual.
    """
    global _configured

    LOG_DIR.mkdir(exist_ok=True)
    log_path = Path(LOG_FILE_NAME)
    if not log_path.is_absolute():
        log_path = LOG_DIR / LOG_FILE_NAME

    level = _level_from_name(LOG_LEVEL)
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root_logger = logging.getLogger()

    if not _configured:
        root_logger.setLevel(level)

        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)

        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)

        root_logger.handlers.clear()
        root_logger.addHandler(file_handler)
        root_logger.addHandler(console_handler)

        logging.getLogger("waitress").setLevel(level)
        logging.getLogger("werkzeug").setLevel(level)
        _configured = True

    if app is not None:
        app.logger.handlers.clear()
        for handler in root_logger.handlers:
            app.logger.addHandler(handler)
        app.logger.setLevel(level)
        app.logger.propagate = False