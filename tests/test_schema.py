"""Schema: idempotencia, pragmas, integridade referencial e constraints."""

from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.db import Database


class SchemaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = TemporaryDirectory()
        cls.db_file = Path(cls._tmp.name) / "sub" / "intel.db"
        cls.database = Database(cls.db_file)
        cls.conn = cls.database.connect()
        cls.tables = cls.database.init_schema(cls.conn)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.database.close()
        cls._tmp.cleanup()

    # ------------------------------------------------------------------ #

    def test_expected_tables_created(self) -> None:
        expected = {
            "systems",
            "gates",
            "log_files",
            "chat_events",
            "observations",
            "mentions",
            "kills",
            "zkill_cursor",
            "alerts",
            "dotlan_events",
            "preferences",
            "schema_meta",
        }
        self.assertLessEqual(expected, set(self.tables))

    def test_wal_enabled(self) -> None:
        mode = self.conn.execute("PRAGMA journal_mode").fetchone()[0]
        self.assertEqual(mode.lower(), "wal")

    def test_schema_is_idempotent(self) -> None:
        tables_again = self.database.init_schema(self.conn)
        self.assertEqual(tables_again, self.tables)

    def test_is_initialized(self) -> None:
        self.assertTrue(self.database.is_initialized(self.conn))
        with TemporaryDirectory() as tmp:
            empty = Database(Path(tmp) / "vazio.db")
            conn = empty.connect()
            self.assertFalse(empty.is_initialized(conn))
            empty.close()

    # ------------------------------------------------------------------ #
    # Integridade referencial                                             #
    # ------------------------------------------------------------------ #

    def _insert_system(self, system_id: int = 30000142, name: str = "Jita") -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO regions (region_id, name, sde_version) "
            "VALUES (10000002, 'The Forge', 'test')"
        )
        self.conn.execute(
            "INSERT OR REPLACE INTO systems (system_id, name, region_id, x, y, sde_version) "
            "VALUES (?, ?, 10000002, 0.0, 0.0, 'test')",
            (system_id, name),
        )

    def test_gate_requires_known_system(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO gates (from_system, to_system, sde_version) "
                "VALUES (999999999, 888888888, 'test')"
            )
        self.conn.rollback()

    def test_kill_requires_known_system(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO kills (killmail_id, system_id, attackers_json, "
                "combat_at, received_at) VALUES (1, 424242, '[]', "
                "'2026-11-26T10:00:00Z', '2026-11-26T10:00:01Z')"
            )
        self.conn.rollback()

    def test_observation_cascades_on_event_delete(self) -> None:
        self._insert_system()
        self.conn.execute(
            "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
            "original_text, received_at) VALUES ('k1', 'c', 'a', "
            "'2026-11-26T10:00:00Z', 'texto', '2026-11-26T10:00:01Z')"
        )
        self.conn.execute(
            "INSERT INTO log_files (path, session_id, channel, observer, "
            "first_seen, last_check) VALUES ('/tmp/x.log', 's1', 'c', 'obs', "
            "'2026-11-26T10:00:00Z', '2026-11-26T10:00:01Z')"
        )
        self.conn.execute(
            "INSERT INTO observations (event_id, file_id, line_pos) VALUES (1, 1, 0)"
        )
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 1
        )
        self.conn.execute("DELETE FROM chat_events WHERE event_id = 1")
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 0
        )
        self.conn.commit()

    def test_dedup_key_unique(self) -> None:
        self.conn.execute(
            "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
            "original_text, received_at) VALUES ('dup', 'c', 'a', "
            "'2026-11-26T11:00:00Z', 't1', '2026-11-26T11:00:01Z')"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
                "original_text, received_at) VALUES ('dup', 'c', 'a', "
                "'2026-11-26T11:00:00Z', 't1', '2026-11-26T11:00:02Z')"
            )
        self.conn.rollback()

    def test_alert_unique_per_event_system(self) -> None:
        self._insert_system()
        cur = self.conn.execute(
            "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
            "original_text, received_at) VALUES ('alerta-1', 'c', 'a', "
            "'2026-11-26T12:00:00Z', 't', '2026-11-26T12:00:01Z')"
        )
        event_id = cur.lastrowid
        self.assertIsNotNone(event_id)
        self.conn.execute(
            "INSERT INTO alerts (event_id, system_id, distance, reason, emitted_at) "
            "VALUES (?, 30000142, 0, 'sighting_in_range', '2026-11-26T12:00:02Z')",
            (event_id,),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO alerts (event_id, system_id, distance, reason, emitted_at) "
                "VALUES (?, 30000142, 0, 'sighting_in_range', '2026-11-26T12:00:03Z')",
                (event_id,),
            )
        self.conn.rollback()


    def test_distances_table_shape(self) -> None:
        self._insert_system()
        self._insert_system(30000144, name="Perimeter")
        self.conn.execute(
            "INSERT INTO distances (home_system_id, system_id, distance, computed_at) "
            "VALUES (30000142, 30000142, 0, '2026-11-26T10:00:00Z')"
        )
        self.conn.execute(
            "INSERT INTO distances (home_system_id, system_id, distance, computed_at) "
            "VALUES (30000142, 30000144, 1, '2026-11-26T10:00:00Z')"
        )
        rows = self.conn.execute(
            "SELECT system_id, distance FROM distances WHERE home_system_id = 30000142 "
            "ORDER BY system_id"
        ).fetchall()
        self.assertEqual([r["distance"] for r in rows], [0, 1])

        # NULL permitido = sem rota por gates
        self._insert_system(30000145, name="Renyn")
        self.conn.execute(
            "INSERT INTO distances (home_system_id, system_id, distance, computed_at) "
            "VALUES (30000142, 30000145, NULL, '2026-11-26T10:00:00Z')"
        )
        value = self.conn.execute(
            "SELECT distance FROM distances WHERE system_id = 30000145"
        ).fetchone()[0]
        self.assertIsNone(value)

        # PK (home, system) não aceita duplicata
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO distances (home_system_id, system_id, distance, computed_at) "
                "VALUES (30000142, 30000142, 0, '2026-11-26T10:00:01Z')"
            )
        self.conn.rollback()


if __name__ == "__main__":
    unittest.main()
