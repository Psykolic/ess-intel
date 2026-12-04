"""iniciar.pyw: cópia dos dados iniciais do pacote para a pasta do usuário."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path

LAUNCHER = Path(__file__).resolve().parents[1] / "iniciar.pyw"


def _load_launcher():
    loader = importlib.machinery.SourceFileLoader("iniciar_launcher", str(LAUNCHER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


launcher = _load_launcher()


class SeedDataTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.source = base / "dados"
        self.target = base / "appdata" / "EVE-Intel"
        self.source.mkdir()
        (self.source / "intel.db").write_bytes(b"banco-do-pacote")
        (self.source / "prefs.json").write_text('{"home_system": "P-UCRP"}', encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_copies_both_files_into_new_folder(self) -> None:
        copied = launcher.seed_data(self.target, self.source)
        self.assertEqual(copied, ["intel.db", "prefs.json"])
        self.assertEqual((self.target / "intel.db").read_bytes(), b"banco-do-pacote")
        self.assertIn("P-UCRP", (self.target / "prefs.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(p.name for p in self.target.iterdir()),
                         ["intel.db", "prefs.json"])   # sem .copiando sobrando

    def test_never_overwrites_existing_files(self) -> None:
        self.target.mkdir(parents=True)
        (self.target / "intel.db").write_bytes(b"banco-do-piloto")
        copied = launcher.seed_data(self.target, self.source)
        self.assertEqual(copied, ["prefs.json"])
        self.assertEqual((self.target / "intel.db").read_bytes(), b"banco-do-piloto")

    def test_second_run_copies_nothing(self) -> None:
        launcher.seed_data(self.target, self.source)
        self.assertEqual(launcher.seed_data(self.target, self.source), [])

    def test_skips_db_when_stale_wal_present(self) -> None:
        self.target.mkdir(parents=True)
        (self.target / "intel.db-wal").write_bytes(b"x")
        self.assertEqual(launcher.seed_data(self.target, self.source), ["prefs.json"])
        self.assertFalse((self.target / "intel.db").exists())

    def test_no_source_is_noop(self) -> None:
        self.assertEqual(launcher.seed_data(self.target, Path(self._tmp.name) / "nada"), [])
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
