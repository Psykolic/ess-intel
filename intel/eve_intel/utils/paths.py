"""Paths de plataforma para dados locais do aplicativo.

O app roda no Windows 11 (especificacao), mas os modulos de CLI e banco precisam
funcionar em qualquer plataforma para testes e manutencao. A resolucao segue a
convencao de cada SO:

- Windows: %APPDATA%\\EVE-Intel
- macOS:   ~/Library/Application Support/EVE-Intel
- Linux:   $XDG_CONFIG_HOME/eve-intel (ou ~/.config/eve-intel)

Sobrescritas por ambiente (uteis para testes e instalacao portatil):
- EVE_INTEL_HOME: diretorio de dados
- EVE_INTEL_DB:   caminho completo do arquivo SQLite
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "EVE-Intel"
DB_FILENAME = "intel.db"
PREFS_FILENAME = "prefs.json"
VOCABULARY_FILENAME = "vocabulary.yaml"
LOGS_SUBDIR = "logs"


def _env_override() -> Path | None:
    """Diretorio de dados forcado por variavel de ambiente, se existir."""
    raw = os.environ.get("EVE_INTEL_HOME")
    if raw:
        return Path(raw).expanduser()
    return None


def user_data_dir(create: bool = False) -> Path:
    """Diretorio de dados do usuario para esta plataforma."""
    override = _env_override()
    if override is not None:
        path = override
    elif sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")
        path = Path(base) / APP_NAME
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
        path = Path(base) / "eve-intel"

    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def db_path(create: bool = False) -> Path:
    """Caminho do banco SQLite local."""
    raw = os.environ.get("EVE_INTEL_DB")
    # override do ambiente vence; senão o banco do diretório de dados
    path = Path(raw).expanduser() if raw else user_data_dir(create=create) / DB_FILENAME

    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    return path


def prefs_path(create: bool = False) -> Path:
    """Caminho do arquivo JSON de preferencias."""
    path = user_data_dir(create=create) / PREFS_FILENAME
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir(create: bool = False) -> Path:
    """Diretorio de logs do aplicativo."""
    path = user_data_dir(create=create) / LOGS_SUBDIR
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def vocabulary_path(create: bool = False) -> Path:
    """Caminho do vocabulario configuravel (YAML editavel a mao)."""
    path = user_data_dir(create=create) / VOCABULARY_FILENAME
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    return path
