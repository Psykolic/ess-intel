"""Implementacao Linux: caminhos nativos e nenhum ajuste de janela.

Prefixos Wine/Proton ficam de fora por enquanto (F5 do plano): o app roda no
Windows e, no Linux, o desenvolvimento usa ``EVE_GAMELOG_DIR`` com fixtures.
"""

import os

NAME = "linux"


def prepare_process():
    """Nada a fazer: o Tk cuida do escalonamento no Linux."""


def gamelog_dirs():
    profile = os.path.expanduser("~")
    return [
        os.path.join(profile, "Documents", "EVE", "logs", "Gamelogs"),
    ]


def apply_round_corners_impl(root, radius=12):
    """Sem equivalente portavel: o gerenciador de janelas decide."""
