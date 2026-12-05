"""Preferencias: defaults, roundtrip, tolerancia a arquivo corrompido, validacao."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.config import Preferences, PreferencesError


class PreferencesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.prefs_file = self.dir / "prefs.json"

    # ------------------------------------------------------------------ #

    def test_defaults_match_spec_profile(self) -> None:
        prefs = Preferences()
        self.assertEqual(prefs.home_system, "JZV-F4")
        self.assertEqual((prefs.min_jumps, prefs.max_jumps), (0, 5))
        self.assertEqual(prefs.channels, [])
        self.assertEqual(prefs.map_mode, "proximidade")
        self.assertFalse(prefs.reduced_motion)
        self.assertEqual(prefs.expiry_minutes, 30)
        prefs.validate()  # defaults devem ser validos

    def test_save_load_roundtrip(self) -> None:
        prefs = Preferences(
            home_system="7RM-N0",
            min_jumps=3,
            max_jumps=5,
            channels=["Intel-Channel", "TheCitadel"],
            sound_file=None,
        )
        path = prefs.save(self.prefs_file)
        self.assertTrue(path.exists())

        loaded = Preferences.load(self.prefs_file)
        self.assertEqual(loaded, prefs)
        self.assertFalse(list(self.dir.glob("*.tmp")), "save deixou arquivo temporario")

    def test_first_run_creates_file(self) -> None:
        prefs = Preferences.load(self.prefs_file)
        self.assertTrue(self.prefs_file.exists())
        self.assertEqual(prefs.home_system, "JZV-F4")

        data = json.loads(self.prefs_file.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], 1)

    def test_corrupt_json_recovers_with_backup(self) -> None:
        self.prefs_file.write_text("{ isso nao e json", encoding="utf-8")
        prefs = Preferences.load(self.prefs_file)
        self.assertEqual(prefs.home_system, "JZV-F4")
        # backup criado + arquivo novo valido
        backups = list(self.dir.glob("prefs.json.corrompido-*"))
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0].read_text(encoding="utf-8").startswith("{"))
        json.loads(self.prefs_file.read_text(encoding="utf-8"))  # novo e valido

    def test_unknown_keys_ignored(self) -> None:
        payload = Preferences().to_json_dict()
        payload["feature_futura"] = {"qualquer": 1}
        self.prefs_file.write_text(json.dumps(payload), encoding="utf-8")
        loaded = Preferences.load(self.prefs_file)
        self.assertFalse(hasattr(loaded, "feature_futura"))
        self.assertEqual(loaded.home_system, "JZV-F4")

    def test_missing_keys_filled_with_defaults(self) -> None:
        self.prefs_file.write_text(json.dumps({"home_system": "JITA"}), encoding="utf-8")
        loaded = Preferences.load(self.prefs_file)
        self.assertEqual(loaded.home_system, "JITA")
        self.assertEqual((loaded.min_jumps, loaded.max_jumps), (0, 5))

    def test_invalid_values_fall_back_to_defaults(self) -> None:
        payload = {
            "min_jumps": "nao-e-int",
            "max_jumps": -1,
            "channels": "deveria-ser-lista",
            "map_mode": "modulo-inexistente",  # passa pela coercao, falha na validate
        }
        self.prefs_file.write_text(json.dumps(payload), encoding="utf-8")
        loaded = Preferences.load(self.prefs_file)
        self.assertEqual(loaded.min_jumps, 0)
        self.assertEqual(loaded.max_jumps, 5)
        self.assertEqual(loaded.channels, [])

    def test_validate_rejects_inverted_range(self) -> None:
        prefs = Preferences(min_jumps=5, max_jumps=3)
        with self.assertRaises(PreferencesError):
            prefs.validate()
        with self.assertRaises(PreferencesError):
            prefs.save(self.prefs_file)

    def test_validate_rejects_empty_home(self) -> None:
        with self.assertRaises(PreferencesError):
            Preferences(home_system="   ").validate()

    def test_sound_folder_missing_is_warned_not_fatal(self) -> None:
        # caminhos inexistentes nao impedem salvar (fase 2A cria/valida depois)
        prefs = Preferences(
            log_folder=str(self.dir / "nao-existe"),
            sound_file=str(self.dir / "sem-som.wav"),
        )
        prefs.save(self.prefs_file)
        self.assertTrue(self.prefs_file.exists())


if __name__ == "__main__":
    unittest.main()
