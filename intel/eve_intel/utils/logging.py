"""Logging do aplicativo: arquivo rotativo + console.

`setup_logging()` e idempotente e deve ser chamado uma vez no bootstrap.
Modulos usam `get_logger(__name__)`.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
ROOT_LOGGER_NAME = "eve_intel"
_DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MB por arquivo
_DEFAULT_BACKUPS = 3

_configured = False
_log_file: Path | None = None


def setup_logging(
    log_dir: Path | str | None = None,
    level: str = "INFO",
    console: bool = True,
) -> Path | None:
    """Configura o logger raiz do app. Retorna o arquivo de log, se houver.

    Idempotente: chamadas seguintes apenas ajustam o nivel e devolvem o arquivo
    ja configurado (handlers nao sao duplicados).
    """
    global _configured, _log_file

    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.setLevel(_level(level))
    root.propagate = False

    if _configured:
        return _log_file

    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)
    _log_file = None

    if log_dir is not None:
        directory = Path(log_dir)
        directory.mkdir(parents=True, exist_ok=True)
        _log_file = directory / "eve-intel.log"
        file_handler = RotatingFileHandler(
            _log_file,
            maxBytes=_DEFAULT_MAX_BYTES,
            backupCount=_DEFAULT_BACKUPS,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    if console:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)

    _configured = True
    return _log_file


def reset_logging() -> None:
    """Fecha e remove os handlers do app (o próximo `setup_logging` recria).

    Testes que chamam `app.main` usam uma pasta temporária por teste; no Windows
    o arquivo de log aberto impede apagá-la.
    """
    global _configured, _log_file
    root = logging.getLogger(ROOT_LOGGER_NAME)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    _configured = False
    _log_file = None


def get_logger(name: str) -> logging.Logger:
    """Logger filho do raiz do app (`eve_intel.<name>`)."""
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")


def _level(level: str | int) -> int:
    if isinstance(level, int):
        return level
    resolved = logging.getLevelName(level.upper())
    return resolved if isinstance(resolved, int) else logging.INFO
