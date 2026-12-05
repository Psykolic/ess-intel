"""Faixa de radar: modelo (sem Qt), overlay (Qt offscreen) e integração."""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.intel.models import DIRECTION, QUESTION, SIGHTING
from eve_intel.sde import import_sde
from eve_intel.ui.radar_model import (
    MAX_BLIPS,
    RadarBlip,
    RadarFrame,
    format_age,
    lane_offsets,
    last_alert_id,
    new_blips_since,
    track_fraction,
)
from tests.factories import make_sde_dir

HAS_QT = importlib.util.find_spec("PySide6") is not None
NOW = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)


def add_alert(
    conn: sqlite3.Connection,
    system_id: int,
    distance: int,
    *,
    mentions: tuple[tuple[str, int | None], ...] = ((SIGHTING, None),),
    text: str = "relato",
    emitted_at: datetime = NOW,
) -> int:
    """Evento + menções + alerta direto no banco; devolve o alert_id."""
    with conn:
        cursor = conn.execute(
            "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
            "original_text, received_at) VALUES (?, ?, ?, ?, ?, ?)",
            (f"k{system_id}{text}{distance}", "NEO Intel", "Psykolic",
             "2026-12-04T20:00:00", text, NOW.isoformat()),
        )
        event_id = cursor.lastrowid
        for index, (cls, quantity) in enumerate(mentions):
            conn.execute(
                "INSERT INTO mentions (event_id, snippet, system_id, class, quantity, "
                "occurrence_at) VALUES (?, ?, ?, ?, ?, ?)",
                (event_id, text, system_id, cls, quantity, f"2026-12-04T20:00:0{index}"),
            )
        cursor = conn.execute(
            "INSERT INTO alerts (event_id, system_id, distance, reason, emitted_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (event_id, system_id, distance, "teste", emitted_at.isoformat()),
        )
        return int(cursor.lastrowid)


def blip(alert_id: int, distance: int, *, cls: str = SIGHTING, ago: float = 0) -> RadarBlip:
    return RadarBlip(alert_id, alert_id, f"S{alert_id}", distance, cls, None,
                     "Psykolic", "relato", "NEO Intel", NOW - timedelta(seconds=ago))


class _DbCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.database = Database(self.base / "intel.db")
        self.conn = self.database.connect()
        self.database.init_schema(self.conn)
        import_sde(self.conn, make_sde_dir(self.base))
        self.addCleanup(self.database.close)


class RadarModelTest(_DbCase):
    def test_one_blip_per_alert_with_best_class_and_max_quantity(self) -> None:
        self.assertEqual(last_alert_id(self.conn), 0)
        first = add_alert(self.conn, 103, 2, mentions=((QUESTION, None), (SIGHTING, 3),
                                                      (DIRECTION, 5)))
        second = add_alert(self.conn, 101, 0, text="outro")
        blips = new_blips_since(self.conn, 0)
        self.assertEqual([b.alert_id for b in blips], [second, first])   # mais novo primeiro
        older = blips[1]
        self.assertEqual(older.system_name, "Tres")
        self.assertEqual(older.mention_class, SIGHTING)    # avistamento vence
        self.assertEqual(older.quantity, 5)
        self.assertEqual(older.headline, "Tres ×5")
        self.assertEqual(older.tag, "HOSTIL")
        self.assertEqual(new_blips_since(self.conn, second), [])
        self.assertEqual(last_alert_id(self.conn), second)

    def test_track_fraction_is_clamped(self) -> None:
        self.assertEqual(track_fraction(0, 5), 0.0)
        self.assertEqual(track_fraction(5, 5), 1.0)
        self.assertEqual(track_fraction(9, 5), 1.0)     # faixa encolheu depois
        self.assertEqual(track_fraction(-1, 5), 0.0)
        self.assertEqual(track_fraction(3, 0), 0.0)

    def test_lanes_stack_same_distance_newest_on_top(self) -> None:
        lanes = lane_offsets([blip(3, 2), blip(2, 4), blip(1, 2)])
        self.assertEqual(lanes, {3: 0, 2: 0, 1: 1})

    def test_frame_dedupes_and_caps(self) -> None:
        frame = RadarFrame("Home-One", 0, 5)
        frame.add([blip(1, 1), blip(2, 2)])
        frame.add([blip(2, 2), blip(3, 3)])
        self.assertEqual([b.alert_id for b in frame.blips], [3, 2, 1])
        frame.add([blip(i, 1) for i in range(10, 10 + MAX_BLIPS)])
        self.assertEqual(len(frame.blips), MAX_BLIPS)
        self.assertEqual(frame.latest.alert_id, 10 + MAX_BLIPS - 1)

    def test_format_age(self) -> None:
        self.assertEqual(format_age(2), "AGORA")
        self.assertEqual(format_age(42), "42s")
        self.assertEqual(format_age(185), "3m")
        self.assertEqual(format_age(7300), "2h")


class OverlayPrefsTest(unittest.TestCase):
    def test_round_trip_and_invalid_values(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.json"
            prefs = Preferences(overlay_position="bottom", overlay_hide_seconds=30,
                                overlay_opacity=55, overlay_click_through=False)
            prefs.save(path)
            loaded = Preferences.load(path)
            self.assertEqual(
                (loaded.overlay_position, loaded.overlay_hide_seconds,
                 loaded.overlay_opacity, loaded.overlay_click_through, loaded.overlay_enabled),
                ("bottom", 30, 55, False, True),
            )
            self.assertFalse(Preferences(overlay_opacity=5).is_valid())
            self.assertFalse(Preferences(overlay_hide_seconds=0).is_valid())
            self.assertFalse(Preferences(overlay_position="meio").is_valid())
            # arquivo antigo, sem as chaves novas: defaults
            path.write_text(json.dumps({"home_system": "P-UCRP"}), encoding="utf-8")
            self.assertTrue(Preferences.load(path).overlay_enabled)

    def test_six_overlay_positions_and_bottom_right_round_trip(self) -> None:
        for position in ("top", "top-left", "top-right",
                         "bottom", "bottom-left", "bottom-right"):
            with self.subTest(position=position):
                self.assertTrue(Preferences(overlay_position=position).is_valid())
        for position in ("meio", "top-center"):
            with self.subTest(position=position):
                self.assertFalse(Preferences(overlay_position=position).is_valid())

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.json"
            Preferences(overlay_position="bottom-right").save(path)
            self.assertEqual(Preferences.load(path).overlay_position, "bottom-right")


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class RadarStripTest(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

    def strip(self, **options):
        from eve_intel.ui.radar_strip import RadarStrip

        strip = RadarStrip(home_name="P-UCRP", min_jumps=0, max_jumps=5,
                           clock=lambda: NOW, **options)
        self.addCleanup(strip.deleteLater)
        self.addCleanup(strip.dismiss)
        return strip

    def test_never_takes_focus_and_click_through_is_optional(self) -> None:
        from PySide6.QtCore import Qt

        strip = self.strip()
        flags = strip.windowFlags()
        self.assertTrue(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(flags & Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(flags & Qt.WindowType.WindowTransparentForInput)
        self.assertTrue(strip.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertIsNone(strip.parent())
        strip.configure(click_through=False)
        self.assertFalse(strip.windowFlags() & Qt.WindowType.WindowTransparentForInput)

    def test_appears_on_alert_and_hides_with_no_timers_left(self) -> None:
        strip = self.strip(hide_seconds=7)
        self.assertFalse(strip.isVisible())
        strip.show_blips([])
        self.assertFalse(strip.isVisible())            # nada novo, nada aparece
        strip.show_blips([blip(1, 2)])
        self.assertTrue(strip.isVisible())
        self.assertTrue(strip.animating)
        self.assertEqual(strip._hide_timer.interval(), 7000)
        strip._hide_timer.timeout.emit()                # tempo esgotado
        self.assertFalse(strip.isVisible())
        self.assertFalse(strip.animating)
        self.assertFalse(strip._age_timer.isActive())
        self.assertEqual(strip.frame.blips, [])

    def test_reduced_motion_has_no_animation_timer(self) -> None:
        strip = self.strip(reduced_motion=True)
        strip.show_blips([blip(1, 2)])
        self.assertFalse(strip.animating)
        self.assertTrue(strip._age_timer.isActive())

    def test_new_home_clears_old_blips(self) -> None:
        strip = self.strip()
        strip.show_blips([blip(1, 2)])
        strip.configure(home_name="Tres")
        self.assertEqual(strip.frame.blips, [])

    def test_place_honours_six_positions_and_narrow_screen(self) -> None:
        from PySide6.QtCore import QRect

        from eve_intel.ui.radar_strip import SCREEN_MARGIN, STRIP_HEIGHT, STRIP_WIDTH

        def places(area: QRect) -> dict[str, tuple[int, int]]:
            screen = mock.Mock()
            screen.availableGeometry.return_value = area
            result = {}
            for position in ("top", "top-left", "top-right",
                             "bottom", "bottom-left", "bottom-right"):
                strip = self.strip(position=position)
                with mock.patch.object(strip, "target_screen", return_value=screen):
                    strip.place()
                result[position] = (strip.x(), strip.y())
            return result

        area = QRect(100, 50, 1920, 1080)
        top = area.y() + SCREEN_MARGIN
        bottom = area.y() + area.height() - STRIP_HEIGHT - SCREEN_MARGIN
        center = area.x() + (area.width() - STRIP_WIDTH) // 2
        left = area.x() + SCREEN_MARGIN
        right = area.x() + area.width() - STRIP_WIDTH - SCREEN_MARGIN
        self.assertEqual(places(area), {
            "top": (center, top),
            "top-left": (left, top),
            "top-right": (right, top),
            "bottom": (center, bottom),
            "bottom-left": (left, bottom),
            "bottom-right": (right, bottom),
        })

        narrow = QRect(100, 50, 700, 500)
        narrow_bottom = narrow.y() + narrow.height() - STRIP_HEIGHT - SCREEN_MARGIN
        self.assertEqual(places(narrow), {
            "top": (narrow.x(), narrow.y() + SCREEN_MARGIN),
            "top-left": (narrow.x() + SCREEN_MARGIN, narrow.y() + SCREEN_MARGIN),
            "top-right": (narrow.x(), narrow.y() + SCREEN_MARGIN),
            "bottom": (narrow.x(), narrow_bottom),
            "bottom-left": (narrow.x() + SCREEN_MARGIN, narrow_bottom),
            "bottom-right": (narrow.x(), narrow_bottom),
        })

    def test_paints_something(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage, QPainter

        for reduced in (False, True):
            strip = self.strip(reduced_motion=reduced)
            strip.frame.add([blip(1, 2), blip(2, 9, cls=DIRECTION, ago=300), blip(3, 2)])
            strip.phase = 1.0
            image = QImage(strip.size(), QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            strip.paint(painter)
            painter.end()
            center = image.pixelColor(strip.width() // 2, strip.height() // 2)
            self.assertGreater(center.alpha(), 150)     # painel opaco o bastante


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MainWindowRadarTest(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        patcher = mock.patch.dict("os.environ", {"EVE_INTEL_HOME": str(base / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.database = Database(base / "intel.db")
        self.writer = self.database.connect()
        self.database.init_schema(self.writer)
        import_sde(self.writer, make_sde_dir(base))
        self.old_alert = add_alert(self.writer, 103, 2, text="antigo")
        self.addCleanup(self.database.close)
        self.db_path = base / "intel.db"

    def window(self, **prefs):
        from eve_intel.ui.main_window import MainWindow

        window = MainWindow(prefs=Preferences(home_system="Home-One", **prefs),
                            db_path=self.db_path)
        self.addCleanup(window.close)
        return window

    def test_existing_alerts_are_silent_new_ones_light_the_strip(self) -> None:
        window = self.window()
        self.assertEqual(window._last_seen_alert, self.old_alert)
        window._refresh_feed()
        self.assertIsNone(getattr(window, "_radar", None))      # nada no início

        new = add_alert(self.writer, 102, 1, text="novo")
        window._refresh_feed()
        strip = window._radar
        self.assertTrue(strip.isVisible())
        self.assertEqual([b.alert_id for b in strip.frame.blips], [new])
        window._refresh_feed()                                   # sem repetir
        self.assertEqual(len(strip.frame.blips), 1)

    def test_disabled_overlay_stays_hidden_and_config_applies_live(self) -> None:
        window = self.window(overlay_enabled=False)
        add_alert(self.writer, 102, 1, text="novo")
        window._refresh_feed()
        self.assertIsNone(getattr(window, "_radar", None))

        dialog = window.open_config_dialog(exec_dialog=False)
        dialog.overlay_check.setChecked(True)
        dialog.overlay_position_combo.setCurrentIndex(
            dialog.overlay_position_combo.findData("bottom"))
        dialog.overlay_opacity_spin.setValue(60)
        dialog.test_radar_button.click()                         # prévia, sem salvar
        strip = window._radar
        self.assertTrue(strip.isVisible())
        self.assertEqual((strip.position, strip.opacity), ("bottom", 60))
        self.assertFalse(window._prefs.overlay_enabled)

        self.assertTrue(window.apply_config(dialog.draft()))
        self.assertTrue(window._prefs.overlay_enabled)
        dialog = window.open_config_dialog(exec_dialog=False)
        dialog.overlay_check.setChecked(False)
        self.assertTrue(window.apply_config(dialog.draft()))
        self.assertFalse(strip.isVisible())                      # desligar esconde

    def test_position_combo_lists_six_options_and_saves_top_left(self) -> None:
        window = self.window()
        dialog = window.open_config_dialog(exec_dialog=False)
        combo = dialog.overlay_position_combo
        self.assertEqual(
            [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())],
            [
                ("Topo (centro)", "top"),
                ("Topo (esquerda)", "top-left"),
                ("Topo (direita)", "top-right"),
                ("Base (centro)", "bottom"),
                ("Base (esquerda)", "bottom-left"),
                ("Base (direita)", "bottom-right"),
            ],
        )
        combo.setCurrentIndex(combo.findData("top-left"))
        dialog.test_radar_button.click()                         # prévia, sem salvar
        self.assertEqual(window._radar.position, "top-left")
        self.assertTrue(window.apply_config(dialog.draft()))
        self.assertEqual(window._prefs.overlay_position, "top-left")
        self.assertEqual(window.radar_strip().position, "top-left")

    def test_cancel_after_preview_restores_live_prefs(self) -> None:
        window = self.window()
        dialog = window.open_config_dialog(exec_dialog=False)
        dialog.home_edit.setText("Tres")
        dialog.overlay_position_combo.setCurrentIndex(
            dialog.overlay_position_combo.findData("bottom"))
        dialog.test_radar_button.click()
        strip = window._radar
        self.assertEqual((strip.frame.home_name, strip.position), ("Tres", "bottom"))
        dialog.reject()
        self.assertEqual((strip.frame.home_name, strip.position), ("Home-One", "top"))
        self.assertFalse(strip.isVisible())                      # exemplo some junto

    def test_screen_choice_survives_a_disconnected_monitor(self) -> None:
        from PySide6.QtGui import QGuiApplication

        window = self.window(overlay_screen="DISPLAY9")
        dialog = window.open_config_dialog(exec_dialog=False)
        combo = dialog.overlay_screen_combo
        self.assertEqual(combo.itemData(0), "")                  # tela principal
        self.assertIn("desconectado", combo.currentText())
        self.assertEqual(dialog.draft().prefs.overlay_screen, "DISPLAY9")   # não some no OK
        strip = window.radar_strip()
        self.assertIs(strip.target_screen(), QGuiApplication.primaryScreen())   # fallback
        name = QGuiApplication.primaryScreen().name()
        strip.configure(screen_name=name)
        self.assertEqual(strip.target_screen().name(), name)

    def test_close_takes_the_strip_along(self) -> None:
        window = self.window()
        add_alert(self.writer, 102, 1, text="novo")
        window._refresh_feed()
        self.assertTrue(window._radar.isVisible())
        window.close()
        self.assertIsNone(window._radar)


if __name__ == "__main__":
    unittest.main()
