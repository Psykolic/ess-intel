"""Fase 4 — janela de configuração (Qt offscreen) e integração com a janela."""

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
from eve_intel.intel.vocabulary import Vocabulary
from eve_intel.sde import import_sde
from eve_intel.ui.config_model import draft_from, validate_draft
from tests.factories import make_sde_dir
from tests.qt_wait import wait_for_layout

HAS_QT = importlib.util.find_spec("PySide6") is not None


class FakePlayer:
    def __init__(self) -> None:
        self.played: list[str | None] = []

    def play(self, path: str | None = None) -> None:
        self.played.append(path)


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class ConfigDialogTest(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.database = Database(self.base / "intel.db")
        self.conn = self.database.connect()
        self.database.init_schema(self.conn)
        import_sde(self.conn, make_sde_dir(self.base))
        self.addCleanup(self.database.close)

        self.prefs = Preferences(home_system="Home-One", channels=["NEO Intel"])
        self.player = FakePlayer()

    def dialog(self, vocabulary: Vocabulary | None = None):
        from eve_intel.ui.config_dialog import ConfigDialog

        dialog = ConfigDialog(
            draft_from(self.prefs, vocabulary or Vocabulary.from_dict(
                {"systems": {"um": "Home-One"}, "aliases": {"red": "hostil"}})),
            system_names=["Home-One", "Dois", "Tres"],
            validator=lambda draft: validate_draft(self.conn, draft),
            player=self.player,
        )
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_round_trip_without_changes(self) -> None:
        dialog = self.dialog()
        self.assertEqual(dialog.tabs.count(), 5)
        draft = dialog.draft()
        self.assertEqual(draft.prefs.home_system, "Home-One")
        self.assertEqual((draft.prefs.min_jumps, draft.prefs.max_jumps), (0, 5))
        self.assertEqual(draft.prefs.channels, ["NEO Intel"])
        self.assertEqual(draft.vocab_systems, [("um", "Home-One")])
        self.assertEqual(draft.vocab_aliases, [("red", "hostil")])
        self.assertEqual(self.prefs.channels, ["NEO Intel"])   # original intocado

    def test_standard_buttons_are_in_portuguese(self) -> None:
        from PySide6.QtWidgets import QDialogButtonBox

        dialog = self.dialog()
        self.assertEqual(
            dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).text(), "OK"
        )
        self.assertEqual(
            dialog.buttons.button(QDialogButtonBox.StandardButton.Cancel).text(),
            "Cancelar",
        )

    def test_edits_reach_the_draft(self) -> None:
        from eve_intel.map.renderer import MODE_REGIAO

        dialog = self.dialog()
        dialog.home_edit.setText("tres")
        dialog.min_spin.setValue(2)
        dialog.max_spin.setValue(4)
        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData(MODE_REGIAO))
        dialog.motion_check.setChecked(True)
        dialog.expiry_spin.setValue(45)
        dialog.log_level_combo.setCurrentIndex(dialog.log_level_combo.findData("DEBUG"))
        dialog.systems_table.item(0, 0).setText("h1")
        draft = dialog.draft()
        self.assertEqual(draft.prefs.home_system, "tres")
        self.assertEqual((draft.prefs.min_jumps, draft.prefs.max_jumps), (2, 4))
        self.assertEqual(draft.prefs.map_mode, MODE_REGIAO)
        self.assertTrue(draft.prefs.reduced_motion)
        self.assertEqual(draft.prefs.expiry_minutes, 45)
        self.assertEqual(draft.prefs.log_level, "DEBUG")
        self.assertEqual(draft.vocab_systems, [("h1", "Home-One")])

    def test_ok_blocked_by_validation(self) -> None:
        dialog = self.dialog()
        dialog.home_edit.setText("NAO-EXISTE")
        dialog._on_accept()
        self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertIn("não existe no SDE", dialog.problems.text())

    def test_channels_unchecked_means_all_and_scan_merges(self) -> None:
        from eve_intel.ui.config_model import ChannelInfo

        dialog = self.dialog()
        dialog.on_scan_finished([
            ChannelInfo("NEO Intel", ("Psykolic",), 3, "20261204130000"),
            ChannelInfo("Local", ("Psykolic", "Asdrubous"), 2, "20261204120000"),
        ])
        self.assertEqual(dialog.channel_list.count(), 2)       # sem duplicar NEO Intel
        self.assertEqual(dialog.checked_channels(), ["NEO Intel"])
        dialog.on_scan_finished(RuntimeError("sem permissão"))
        self.assertIn("sem permissão", dialog.scan_status.text())

    def test_warnings_need_a_second_ok(self) -> None:
        dialog = self.dialog()
        dialog.systems_table.item(0, 0).setText("home-one")    # redundante = aviso
        dialog.systems_table.item(0, 1).setText("Home-One")
        dialog._on_accept()
        self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)
        self.assertIn("redundante", dialog.problems.text())
        dialog._on_accept()
        self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)

    def test_sound_button_uses_the_alert_player(self) -> None:
        dialog = self.dialog()
        dialog.test_sound_button.click()
        self.assertEqual(self.player.played, [None])             # som do sistema
        wav = self.base / "alerta.wav"
        wav.write_bytes(b"RIFF")
        dialog.sound_edit.setText(str(wav))
        dialog.test_sound_button.click()
        self.assertEqual(self.player.played, [None, str(wav)])


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MainWindowConfigTest(unittest.TestCase):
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
        conn = self.database.connect()
        self.database.init_schema(conn)
        import_sde(conn, make_sde_dir(base))
        conn.close()
        self.addCleanup(self.database.close)

        from eve_intel.ui.main_window import MainWindow

        self.window = MainWindow(prefs=Preferences(home_system="Home-One"),
                                 db_path=base / "intel.db")
        self.window._player = FakePlayer()
        self.addCleanup(self.window.close)
        self.assertTrue(wait_for_layout(self._app, self.window))

    def test_ok_applies_and_updates_window(self) -> None:
        from eve_intel.utils.paths import prefs_path, vocabulary_path

        dialog = self.window.open_config_dialog(exec_dialog=False)
        dialog.home_edit.setText("Tres")
        dialog.max_spin.setValue(3)
        dialog.motion_check.setChecked(True)
        self.assertTrue(self.window.apply_config(dialog.draft()))

        self.assertIn("Tres", self.window.windowTitle())
        self.assertIn("0–3", self.window.range_label.text())
        self.assertTrue(self.window.motion_button.isChecked())
        self.assertEqual(Preferences.load(prefs_path()).home_system, "Tres")
        self.assertTrue(vocabulary_path().exists())
        self.window._on_system_activated(101)
        self.assertEqual(self.window.detail.distance_value.text(), "2 jumps de Tres")

    def test_range_only_change_rebuilds_map_and_detail(self) -> None:
        scene = self.window.map_scene
        before = {node.system_id for node in scene._layout.nodes}
        self.window._on_system_activated(103)                   # Tres, 2 jumps
        self.assertIn("dentro da faixa 0–5", self.window.detail.range_value.text())

        dialog = self.window.open_config_dialog(exec_dialog=False)
        dialog.max_spin.setValue(1)                             # só a faixa
        self.assertTrue(self.window.apply_config(dialog.draft()))
        self.assertTrue(wait_for_layout(self._app, self.window))

        after = {node.system_id for node in self.window.map_scene._layout.nodes}
        self.assertLess(after, before)                          # recorte menor
        self.assertIn("fora da faixa 0–1", self.window.detail.range_value.text())

    def test_cancel_changes_nothing(self) -> None:
        from eve_intel.utils.paths import vocabulary_path

        dialog = self.window.open_config_dialog(exec_dialog=False)
        dialog.home_edit.setText("Tres")
        dialog.reject()
        self.assertEqual(self.window._prefs.home_system, "Home-One")
        self.assertIn("Home-One", self.window.windowTitle())
        self.assertFalse(vocabulary_path().exists())

    def test_invalid_draft_is_not_applied(self) -> None:
        dialog = self.window.open_config_dialog(exec_dialog=False)
        dialog.home_edit.setText("NAO-EXISTE")
        self.assertFalse(self.window.apply_config(dialog.draft()))
        self.assertEqual(self.window._prefs.home_system, "Home-One")


if __name__ == "__main__":
    unittest.main()
