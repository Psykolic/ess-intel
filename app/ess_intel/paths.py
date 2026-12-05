"""Caminhos do monorepo: ``ess/`` e ``intel/`` entram no ``sys.path``.

Na F5 o pacote único instala tudo junto; até lá o app roda direto da árvore.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def add_repo_paths() -> None:
    for sub in ("ess", "intel", "app"):
        path = str(REPO / sub)
        if path not in sys.path:
            sys.path.insert(0, path)
