"""Emissão do som de alerta (especificação, seção 3, passo 5: "emitir o som
uma vez após o commit").

Duas implementações, mesma interface:

- `NullSoundPlayer` — headless (testes, CLI, box sem som): só registra as
  chamadas; nunca levanta;
- `QtSoundPlayer` — aplicativo real: `QSoundEffect` quando há arquivo
  escolhido nas preferências, `QApplication.beep()` como fallback.

Quem toca é o processador, **depois** do commit do evento/alerta — falha do
som é registrada em log e nunca interrompe o pipeline (perder um som é
aceitável; repetir alarme não é).
"""

from __future__ import annotations

from typing import Protocol

from ..utils.logging import get_logger

log = get_logger("intel.audio")


class SoundPlayer(Protocol):
    """Toca o som de alerta; `path` None = som do sistema."""

    def play(self, path: str | None = None) -> None:  # pragma: no cover - interface
        ...


class NullSoundPlayer:
    """Player de teste/CLI: conta as chamadas sem produzir áudio."""

    def __init__(self) -> None:
        self.played: list[str | None] = []

    def play(self, path: str | None = None) -> None:
        self.played.append(path)

    @property
    def play_count(self) -> int:
        return len(self.played)


class QtSoundPlayer:
    """Player com PySide6 (import preguiçoso: o módulo carrega sem Qt)."""

    def __init__(self) -> None:
        from PySide6.QtMultimedia import QSoundEffect

        self._effect = QSoundEffect()
        self._effect.setVolume(0.9)
        self._loaded_path: str | None = None

    def play(self, path: str | None = None) -> None:
        if not path:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is None:
                log.warning("sem QApplication: som do sistema não disponível")
                return
            app.beep()
            return

        if path != self._loaded_path:
            from PySide6.QtCore import QUrl

            self._effect.setSource(QUrl.fromLocalFile(path))
            self._loaded_path = path
        self._effect.play()


__all__ = [
    "NullSoundPlayer",
    "QtSoundPlayer",
    "SoundPlayer",
]
