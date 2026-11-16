"""Contrato e utilidades comuns da camada de plataforma."""

import os

ENV_GAMELOG_DIR = "EVE_GAMELOG_DIR"


def env_gamelog_dir():
    """``EVE_GAMELOG_DIR`` quando existir e apontar para uma pasta real."""
    override = os.environ.get(ENV_GAMELOG_DIR, "").strip()
    if override and os.path.isdir(override):
        return override
    return None


def first_existing(candidates):
    """Primeiro caminho que existe como pasta, preservando a ordem."""
    for path in candidates:
        if path and os.path.isdir(path):
            return path
    return None
