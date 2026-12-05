"""Camada de áudio: toca o som de alerta após o commit.

Importação preguiçosa: `QtSoundPlayer` só importa PySide6 quando instanciado —
testes e CLI usam `NullSoundPlayer`.
"""

from .player import NullSoundPlayer, QtSoundPlayer

__all__ = [
    "NullSoundPlayer",
    "QtSoundPlayer",
    "SoundPlayer",
]

_LAZY = {
    "SoundPlayer": ("eve_intel.audio.player", "SoundPlayer"),
}


def __getattr__(name: str):
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    module = importlib.import_module(target[0])
    return getattr(module, target[1])


def __dir__() -> list[str]:
    return sorted(__all__)
