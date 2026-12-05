"""Fixtures globais do pytest."""

from __future__ import annotations

import pytest

from eve_intel.utils.logging import reset_logging


@pytest.fixture(autouse=True)
def _close_app_logging():
    """Cada teste começa e termina sem handler de log aberto (WinError 32)."""
    yield
    reset_logging()
