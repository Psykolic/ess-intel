"""Importação do SDE: zip/pasta, transação, idempotência, bloqueio e force."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.db import Database
from eve_intel.sde import SdeReadError, import_sde
from eve_intel.sde.importer import parse_dataset
from tests.factories import make_sde_dir, make_sde_zip


class SdeImportTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.database = Database(self.base / "sub" / "intel.db")
        self.conn = self.database.connect()
        self.database.init_schema(self.conn)

    def tearDown(self) -> None:
        self.database.close()

    def _count(self, table: str) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class ImportFromDirTest(SdeImportTestBase):
    def test_import_counts(self) -> None:
        sde_dir = make_sde_dir(self.base)
        version = import_sde(self.conn, sde_dir)

        self.assertEqual(version.systems, 11)
        self.assertEqual(version.regions, 2)
        self.assertEqual(version.build, "test-build-42")
        self.assertEqual(version.source, "dir:sde-extraido-test-build-42")

        self.assertEqual(self._count("systems"), 11)
        self.assertEqual(self._count("regions"), 2)
        # 9 ligações na cadeia × 2 direções; stargate 9999 sem destino válido é ignorado
        self.assertEqual(self._count("gates"), 18)

    def test_import_is_idempotent_in_counts(self) -> None:
        sde_dir = make_sde_dir(self.base)
        first = import_sde(self.conn, sde_dir)
        second = import_sde(self.conn, sde_dir, force=True)
        self.assertEqual(first.systems, second.systems)
        self.assertEqual(self._count("gates"), 18)
        self.assertEqual(self._count("distances"), 0)

    def test_security_merged_from_csv_variant(self) -> None:
        sde_dir = make_sde_dir(self.base, with_security_csv=True)
        version = import_sde(self.conn, sde_dir)
        self.assertEqual(version.systems, 11)
        security = self.conn.execute(
            "SELECT security FROM systems WHERE system_id = 102"
        ).fetchone()[0]
        self.assertEqual(security, 0.8)
        # 101 só existe no YAML: no CSV fica None
        self.assertIsNone(
            self.conn.execute(
                "SELECT security FROM systems WHERE system_id = 101"
            ).fetchone()[0]
        )


class ImportFromZipTest(SdeImportTestBase):
    def test_zip_import(self) -> None:
        zip_path = make_sde_zip(self.base)
        version = import_sde(self.conn, zip_path)
        self.assertEqual(version.build, "test-build-42")
        self.assertIn("zip:sde-test-build-42.zip", version.source)
        self.assertEqual(self._count("systems"), 11)

    def test_missing_path_raises(self) -> None:
        with self.assertRaises(SdeReadError):
            import_sde(self.conn, self.base / "nao-existe.zip")

    def test_corrupt_zip_raises(self) -> None:
        bad = self.base / "quebrado.zip"
        bad.write_bytes(b"nao sou um zip")
        with self.assertRaises(SdeReadError):
            import_sde(self.conn, bad)


class ImportBlockingTest(SdeImportTestBase):
    def test_blocked_when_dependent_data_exists(self) -> None:
        sde_dir = make_sde_dir(self.base)
        import_sde(self.conn, sde_dir)

        # cria um kill dependente da topologia
        self.conn.execute(
            "INSERT INTO kills (killmail_id, system_id, attackers_json, combat_at, "
            "received_at) VALUES (99001, 101, '[]', '2026-11-26T10:00:00Z', "
            "'2026-11-26T10:00:01Z')"
        )
        self.conn.commit()

        from eve_intel.db.repositories.sde import SdeImportBlocked

        with self.assertRaises(SdeImportBlocked) as ctx:
            import_sde(self.conn, sde_dir)
        self.assertIn("kills=1", str(ctx.exception))

        # nada foi apagado
        self.assertEqual(self._count("kills"), 1)
        self.assertEqual(self._count("systems"), 11)

    def test_force_clears_dependents(self) -> None:
        sde_dir = make_sde_dir(self.base)
        import_sde(self.conn, sde_dir)
        self.conn.execute(
            "INSERT INTO kills (killmail_id, system_id, attackers_json, combat_at, "
            "received_at) VALUES (99001, 101, '[]', '2026-11-26T10:00:00Z', "
            "'2026-11-26T10:00:01Z')"
        )
        self.conn.commit()

        import_sde(self.conn, sde_dir, force=True)
        self.assertEqual(self._count("kills"), 0)
        self.assertEqual(self._count("systems"), 11)


class ParseDatasetTest(unittest.TestCase):
    def test_parse_without_db(self) -> None:
        from eve_intel.sde.reader import open_container

        with TemporaryDirectory() as tmp:
            sde_dir = make_sde_dir(Path(tmp))
            dataset = parse_dataset(open_container(sde_dir))

        self.assertEqual(len(dataset.systems), 11)
        self.assertEqual(len(dataset.regions), 2)
        self.assertEqual(dataset.build, "test-build-42")
        home = next(s for s in dataset.systems if s.system_id == 101)
        self.assertEqual(home.security, 0.9)


if __name__ == "__main__":
    unittest.main()
