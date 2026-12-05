"""Espera por eventos do Qt nos testes, sem sleep fixo.

Os laços de espera só usam o relógio para desistir (prazo); a condição é sempre
a observação do estado. Nada aqui depende de PySide6 no import: a importação
acontece dentro da função (os testes sem Qt continuam sendo pulados).
"""

from __future__ import annotations

import time


def pump(app, condition, timeout: float = 10.0) -> bool:
    """Processa eventos até `condition()` ou o prazo; devolve o estado final."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if condition():
            return True
        from PySide6.QtTest import QTest

        QTest.qWait(5)
    return bool(condition())


def wait_for_layout(app, window, timeout: float = 10.0) -> bool:
    """True quando a disposição do mapa terminou de ser aplicada."""

    def ready() -> bool:
        scene = getattr(window, "map_scene", None)
        return (
            scene is not None
            and scene.node_count > 0
            and not getattr(window, "_layout_pending", False)
        )

    return pump(app, ready, timeout)
