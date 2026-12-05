"""Utilitarios de infraestrutura: paths de plataforma e logging."""

from .paths import (
    APP_NAME,
    db_path,
    logs_dir,
    prefs_path,
    user_data_dir,
    vocabulary_path,
)

__all__ = [
    "APP_NAME",
    "user_data_dir",
    "prefs_path",
    "db_path",
    "logs_dir",
    "vocabulary_path",
]
