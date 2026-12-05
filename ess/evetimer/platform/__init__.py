"""EVE Timer: camada de plataforma.

Este e o **unico** pacote que fala diretamente com o sistema operacional
(``ctypes``, ``winreg``, ``USERPROFILE``). O resto do codigo pede caminhos e
recursos por aqui, e e isso que mantem o nucleo testavel no Linux com a mesma
suite que roda no Windows.

Nada de estado global alem do necessario: os testes apontam
``EVE_GAMELOG_DIR`` para uma pasta de fixtures em vez de forjar um Windows.
"""

import sys

from evetimer.platform import base

if sys.platform.startswith("win"):
    from evetimer.platform import windows as _impl
else:
    from evetimer.platform import linux as _impl

NAME = _impl.NAME


def prepare_process():
    """Ajustes de processo que precisam acontecer antes do Tk subir."""
    _impl._prepare_process_impl()


def gamelog_dirs():
    """Candidatos a pasta de Gamelogs, do mais provavel ao menos.

    ``EVE_GAMELOG_DIR`` tem prioridade — e a forma de apontar uma pasta de
    fixtures nos testes ou um prefixo Wine/Proton no Linux.
    """
    override = base.env_gamelog_dir()
    if override:
        return [override]
    return _impl._gamelog_dirs_impl()


def gamelog_dir():
    """Primeira pasta existente entre os candidatos, ou ``None``."""
    return base.first_existing(gamelog_dirs())


def apply_round_corners(root, radius=12):
    """Cantos arredondados e barra de titulo escura (no-op fora do Windows)."""
    _impl._apply_round_corners_impl(root, radius)


prepare_process()
