"""Interface grafica (PySide6).

`MainWindow` entra sob demanda: o pacote `ui` também abriga código Qt-free
(`ui/feed_model.py`) que testes e CLI importam sem PySide6 — import eager aqui
quebraria o headless.
"""

_LAZY = {
    "MainWindow": ("eve_intel.ui.main_window", "MainWindow"),
}

__all__ = ["MainWindow"]


def __getattr__(name: str):
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    module = importlib.import_module(target[0])
    return getattr(module, target[1])


def __dir__() -> list[str]:
    return sorted(__all__)
