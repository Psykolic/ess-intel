"""Janela principal: título, status, mapa carregado, modos, home e animações.

Roda somente com PySide6 (plataforma offscreen para CI headless). Sem SDE
importado a janela mostra o placeholder explicando o que fazer.
"""

from __future__ import annotations

import importlib.util
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.sde import import_sde
from tests.factories import make_sde_dir
from tests.qt_wait import wait_for_layout

HAS_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MainWindowTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)

        # isola o prefs.json do usuário: a janela salva prefs em ações
        patcher = mock.patch.dict("os.environ", {"EVE_INTEL_HOME": str(base / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)

        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

        self.database = Database(base / "intel.db")
        conn = self.database.connect()
        self.database.init_schema(conn)
        import_sde(conn, make_sde_dir(base))
        conn.close()

        self.prefs = Preferences(home_system="Home-One")
        self.window = MainWindowShim(self.prefs, base / "intel.db")
        # a disposição é calculada fora da thread da interface
        self.assertTrue(wait_for_layout(self._app, self.window))

    def tearDown(self) -> None:
        self.database.close()
        self.window.close()

    # ------------------------------------------------------------------ #

    def test_title_shows_home_and_range(self) -> None:
        self.assertIn("Home-One", self.window.windowTitle())
        self.assertIn("0–5 jumps", self.window.windowTitle())

    def test_status_bar_mentions_home_and_range(self) -> None:
        self.assertIn("Home-One", self.window.status_hint.text())
        self.assertIn("0–5", self.window.status_hint.text())

    def test_map_view_and_scene_present_after_sde(self) -> None:
        self.assertIsNotNone(self.window.map_view)
        self.assertIsNotNone(self.window.map_scene)
        self.assertIs(self.window.map_view.scene(), self.window.map_scene)
        self.assertFalse(self.window.placeholder.isVisible())
        self.assertGreater(self.window.map_scene.node_count, 0)

    def test_detail_panel_updates_on_activation(self) -> None:
        self.window._on_system_activated(103)
        self.assertEqual(self.window.detail.title.text(), "Tres")
        self.assertEqual(self.window.detail.distance_value.text(), "2 jumps de Home-One")

    def test_mode_switch_changes_visible_set(self) -> None:
        from eve_intel.map.renderer import MODE_PROXIMIDADE, MODE_REGIAO

        scene = self.window.map_scene
        # proximidade: halo do home; sem-rota fora
        self.assertIsNotNone(scene.node_item(201))
        self.assertIsNone(scene.node_item(300))

        self.window.mode_combo.setCurrentIndex(
            self.window.mode_combo.findData(MODE_REGIAO)
        )
        self.assertEqual(self.window._mode, MODE_REGIAO)
        self.assertTrue(wait_for_layout(self._app, self.window))
        self.assertEqual(scene.layout.mode, MODE_REGIAO)
        # região: 300 (sem rota) entra visualmente; 201 (outra região) sai
        self.assertIsNotNone(scene.node_item(300))
        self.assertIsNone(scene.node_item(201))

        self.window.mode_combo.setCurrentIndex(
            self.window.mode_combo.findData(MODE_PROXIMIDADE)
        )
        self.assertTrue(wait_for_layout(self._app, self.window))
        self.assertEqual(scene.layout.mode, MODE_PROXIMIDADE)
        self.assertIsNone(scene.node_item(300))

    def test_reduced_motion_toggle_updates_scene_and_prefs(self) -> None:
        self.assertFalse(self.window._prefs.reduced_motion)
        self.window.motion_button.setChecked(True)
        self.assertTrue(self.window._prefs.reduced_motion)
        self.assertTrue(self.window.map_scene._reduced_motion)

        scene = self.window.map_scene
        self.assertTrue(scene.pulse(103))
        item = scene.node_item(103)
        self.assertAlmostEqual(item.pulse_level, 0.65, places=3)

    def test_set_home_from_map_updates_title_and_layout(self) -> None:
        self.window._on_set_home(201)  # VinteUm
        self.assertEqual(self.window._prefs.home_system, "VinteUm")
        self.assertIn("VinteUm", self.window.windowTitle())
        self.assertTrue(wait_for_layout(self._app, self.window))
        # distâncias recalculadas: 107 passa a 1 jump do novo home
        self.window._on_system_activated(107)
        self.assertEqual(self.window.detail.distance_value.text(), "1 jumps de VinteUm")

    def test_set_prefs_updates_title_and_range(self) -> None:
        self.window.set_prefs(Preferences(home_system="7RM-N0", min_jumps=3, max_jumps=5))
        self.assertIn("7RM-N0", self.window.windowTitle())
        self.assertIn("3–5", self.window.windowTitle())

    def test_age_column_fits_the_longest_text(self) -> None:
        from PySide6.QtGui import QFontMetrics

        table = self.window.feed.table
        needed = QFontMetrics(table.font()).horizontalAdvance("23 h 59")
        self.assertGreaterEqual(table.columnWidth(3), needed)


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MainWindowWithoutSdeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)

        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

        self.database = Database(base / "intel.db")
        conn = self.database.connect()
        self.database.init_schema(conn)
        conn.close()

        self.window = MainWindowShim(Preferences(), base / "intel.db")

    def tearDown(self) -> None:
        self.database.close()
        self.window.close()

    def test_download_panel_shown_and_no_map(self) -> None:
        self.assertIsNone(self.window.map_view)
        self.assertIsNone(self.window.map_scene)
        # a janela não é exibida no teste (offscreen): "visível" = não escondida
        self.assertFalse(self.window.sde_setup.isHidden())
        self.assertIn("dados do mapa", self.window.sde_setup.explanation_label.text())
        self.assertIn("SDE", self.window.sde_setup.explanation_label.text())
        self.assertFalse(self.window.sde_setup.download_button.isHidden())
        self.assertEqual(
            self.window.sde_setup.download_button.text(),
            "Baixar dados do mapa (~100 MB)",
        )
        self.assertEqual(
            self.window.sde_setup.home_edit.text(), self.window.prefs.home_system
        )
        # nada de instrução de terminal na tela
        self.assertNotIn("terminal", self.window.sde_setup.explanation_label.text())
        self.assertNotIn("python -m", self.window.sde_setup.explanation_label.text())
        # 2D: o feed existe mesmo sem SDE (nasce vazio, lendo do banco)
        self.assertIsNotNone(self.window.feed)
        self.assertEqual(self.window.feed.row_count, 0)

    def test_actions_are_safe_without_map(self) -> None:
        # nenhuma exceção ao operar botões sem mapa carregado
        self.window._on_zoom_in()
        self.window._on_zoom_out()
        self.window._on_fit()
        self.window.mode_combo.setCurrentIndex(1)
        self.window._on_set_home(101)
        self.window._on_open_dotlan(101)
        self.window._on_copy_name(101)


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MainWindowRouteTest(unittest.TestCase):
    """Rota do avistamento/seleção alimentada pelo estado do banco."""

    NOW = datetime(2026, 12, 5, 12, 0, 0)

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)

        patcher = mock.patch.dict("os.environ", {"EVE_INTEL_HOME": str(base / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)

        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

        self.database = Database(base / "intel.db")
        conn = self.database.connect()
        self.database.init_schema(conn)
        import_sde(conn, make_sde_dir(base))

        self.now = self.NOW
        self.prefs = Preferences(home_system="Home-One")
        self.window = MainWindowShim(
            self.prefs, base / "intel.db", now=lambda: self.now
        )
        self.assertTrue(wait_for_layout(self._app, self.window))
        self._event_seq = 0

    def tearDown(self) -> None:
        self.database.close()
        self.window.close()

    def _add_mention(self, system_id: int, klass: str, occurrence_at: str) -> None:
        self._event_seq += 1
        conn = self.database.connect()
        cursor = conn.execute(
            "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
            "original_text, received_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                f"rota|{self._event_seq}",
                "NEO Intel",
                "Killer",
                occurrence_at,
                f"S{system_id} {klass}",
                occurrence_at,
            ),
        )
        conn.execute(
            "INSERT INTO mentions (event_id, snippet, system_id, ambiguous, "
            "class, quantity, occurrence_at) VALUES (?, ?, ?, 0, ?, 1, ?)",
            (int(cursor.lastrowid), "trecho", system_id, klass, occurrence_at),
        )
        conn.commit()

    def _route_color(self) -> tuple[int, ...] | None:
        items = self.window.map_scene._route_items
        return items[0].pen().color().getRgb()[:3] if items else None

    def test_fresh_sighting_draws_and_selection_takes_priority(self) -> None:
        from eve_intel.map import styles

        self._add_mention(103, "sighting", (self.NOW - timedelta(minutes=2)).isoformat())
        self.window._refresh_feed()

        self.assertEqual(self.window.map_scene.route_path, (103, 102, 101))
        self.assertEqual(self._route_color(), styles.COLOR_ROUTE_SIGHTING)

        self.window._on_system_activated(104)
        self.assertEqual(self.window.map_scene.route_path, (104, 103, 102, 101))
        self.assertEqual(self._route_color(), styles.COLOR_ROUTE_SELECT)

        self.window.map_scene.select(None)
        self.assertEqual(self.window.map_scene.route_path, (103, 102, 101))
        self.assertEqual(self._route_color(), styles.COLOR_ROUTE_SIGHTING)

    def test_old_sighting_loaded_at_open_draws_no_route(self) -> None:
        self._add_mention(
            103, "sighting", (self.NOW - timedelta(minutes=31)).isoformat()
        )
        self.window._refresh_feed()
        self.assertEqual(self.window.map_scene.route_path, ())

    def test_clear_removes_the_sighting_route(self) -> None:
        self._add_mention(
            103, "sighting", (self.NOW - timedelta(minutes=10)).isoformat()
        )
        self.window._refresh_feed()
        self.assertEqual(self.window.map_scene.route_path, (103, 102, 101))

        self._add_mention(103, "clear", (self.NOW - timedelta(minutes=5)).isoformat())
        self.window._refresh_feed()
        self.assertEqual(self.window.map_scene.route_path, ())

    def test_expiry_uses_the_injected_clock(self) -> None:
        self._add_mention(
            103, "sighting", (self.NOW - timedelta(minutes=10)).isoformat()
        )
        self.window._refresh_feed()
        self.assertEqual(self.window.map_scene.route_path, (103, 102, 101))

        self.now = self.NOW + timedelta(minutes=25)   # 35 min desde o relato
        self.window._refresh_feed()
        self.assertEqual(self.window.map_scene.route_path, ())

    def test_route_survives_a_layout_rebuild(self) -> None:
        from eve_intel.map.renderer import MODE_REGIAO

        self._add_mention(103, "sighting", (self.NOW - timedelta(minutes=2)).isoformat())
        self.window._refresh_feed()
        self.assertEqual(self.window.map_scene.route_path, (103, 102, 101))

        self.window.mode_combo.setCurrentIndex(
            self.window.mode_combo.findData(MODE_REGIAO)
        )
        self.assertTrue(wait_for_layout(self._app, self.window))
        self.assertEqual(self.window.map_scene.route_path, (103, 102, 101))


def MainWindowShim(prefs: Preferences, db_path: Path, *, now=None):
    """Importa a MainWindow só quando PySide6 existe (mantém o resto sem Qt)."""
    from eve_intel.ui.main_window import MainWindow

    return MainWindow(prefs=prefs, db_path=db_path, now=now)


if __name__ == "__main__":
    unittest.main()
