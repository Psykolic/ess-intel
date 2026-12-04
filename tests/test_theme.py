"""Tema da janela (pref `theme`): escuro marinho/ciano ou claro."""

from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.sde import import_sde
from tests.factories import make_sde_dir

HAS_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class ThemeTest(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        from eve_intel.ui.theme import apply_theme

        self._app = QApplication.instance() or QApplication([])
        self.addCleanup(apply_theme, self._app, "light")   # não vaza para outros testes

    def test_dark_then_light(self) -> None:
        from PySide6.QtGui import QPalette

        from eve_intel.ui.theme import NAVY, apply_theme

        self.assertEqual(apply_theme(self._app, "dark"), "dark")
        self.assertEqual(self._app.palette().color(QPalette.ColorRole.Window), NAVY)
        self.assertIn("#4fd1ff", self._app.styleSheet())
        from eve_intel.ui.theme import CHECK_ICON

        self.assertTrue(CHECK_ICON.is_file())                  # ✓ da caixa de seleção
        self.assertIn(CHECK_ICON.as_posix(), self._app.styleSheet())

        self.assertEqual(apply_theme(self._app, "light"), "light")
        self.assertEqual(self._app.styleSheet(), "")
        self.assertNotEqual(self._app.palette().color(QPalette.ColorRole.Window), NAVY)

    def test_unknown_theme_falls_back_to_dark(self) -> None:
        from eve_intel.ui.theme import apply_theme

        self.assertEqual(apply_theme(self._app, "neon"), "dark")
        self.assertEqual(apply_theme(None, "dark"), "dark")   # sem app: nada a fazer

    def test_config_dialog_changes_theme_live(self) -> None:
        from PySide6.QtGui import QPalette

        from eve_intel.ui.main_window import MainWindow
        from eve_intel.ui.theme import NAVY

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        patcher = mock.patch.dict("os.environ", {"EVE_INTEL_HOME": str(base / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)
        database = Database(base / "intel.db")
        conn = database.connect()
        database.init_schema(conn)
        import_sde(conn, make_sde_dir(base))
        database.close()

        window = MainWindow(prefs=Preferences(home_system="Home-One", theme="light"),
                            db_path=base / "intel.db")
        self.addCleanup(window.close)
        dialog = window.open_config_dialog(exec_dialog=False)
        self.assertEqual(dialog.theme_combo.currentData(), "light")
        dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData("dark"))
        self.assertTrue(window.apply_config(dialog.draft()))
        self.assertEqual(window._prefs.theme, "dark")
        self.assertEqual(self._app.palette().color(QPalette.ColorRole.Window), NAVY)


if __name__ == "__main__":
    unittest.main()
