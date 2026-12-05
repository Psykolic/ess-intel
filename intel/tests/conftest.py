"""Fixtures globais do pytest."""

from __future__ import annotations

import sys
import types

import pytest

from eve_intel.utils.logging import reset_logging

# Áudio real nunca no teste: o backend de som (PipeWire/ALSA) pode travar o
# processo para sempre. Este módulo falso barra qualquer `QSoundEffect` que
# escape da fixture (o player real vira `NullSoundPlayer`).
_AUDIO_ATTEMPTS: list[str] = []


class _ForbiddenSoundEffect:
    def __init__(self, *args, **kwargs) -> None:
        _AUDIO_ATTEMPTS.append("QSoundEffect")
        raise AssertionError("teste tentou abrir o áudio real (QSoundEffect)")


_multimedia = types.ModuleType("PySide6.QtMultimedia")
_multimedia.QSoundEffect = _ForbiddenSoundEffect
sys.modules["PySide6.QtMultimedia"] = _multimedia


@pytest.fixture(autouse=True)
def no_real_audio(monkeypatch):
    """A suíte inteira usa ``NullSoundPlayer``; testes de som injetam o seu."""
    import eve_intel.audio
    from eve_intel.audio import NullSoundPlayer
    from eve_intel.audio import player as audio_player

    monkeypatch.setattr(audio_player, "QtSoundPlayer", NullSoundPlayer)
    monkeypatch.setattr(eve_intel.audio, "QtSoundPlayer", NullSoundPlayer)
    return _AUDIO_ATTEMPTS


@pytest.fixture(autouse=True)
def _close_app_logging():
    """Cada teste começa e termina sem handler de log aberto (WinError 32)."""
    yield
    reset_logging()
