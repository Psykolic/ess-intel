"""Repositório de kills: transação única, dedupe, escopo e ordem."""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.db import Database
from eve_intel.db.repositories.kills import (
    count_kills,
    get_cursor,
    get_kill,
    kill_exists,
    list_kills,
    record_package,
)
from eve_intel.zkill import parse_killmail
from tests.zkill_factories import esi_kill, kill_item, package

NOW = datetime(2026, 12, 4, 13, 0, 0, tzinfo=timezone.utc).isoformat()


class KillRepoTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.database = Database(self.base / "intel.db")
        self.conn = self.database.connect()
        self.database.init_schema(self.conn)
        self.addCleanup(self.database.close)

        self.conn.execute(
            "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, ?)",
            (10000001, "Regiao Alfa", "test"),
        )
        for system_id, name in ((101, "JZV-F4"), (102, "I60-9Q")):
            self.conn.execute(
                "INSERT INTO systems (system_id, name, region_id, x, y, security, sde_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (system_id, name, 10000001, 0.0, 0.0, -0.1, "test"),
            )
        self.conn.commit()

    # ------------------------------------------------------------------ #

    def test_no_cursor_initially(self) -> None:
        self.assertIsNone(get_cursor(self.conn))

    def test_record_new_kills_and_cursor_together(self) -> None:
        kills = [parse_killmail(kill_item(1)), parse_killmail(kill_item(2))]
        result = record_package(self.conn, kills, cursor_sequence=42, received_at=NOW)

        self.assertEqual(result.new_killmail_ids, [1, 2])
        self.assertEqual(result.duplicates, 0)
        self.assertEqual(result.out_of_scope, 0)
        self.assertEqual(result.cursor_sequence, 42)
        self.assertEqual(count_kills(self.conn), 2)
        self.assertTrue(kill_exists(self.conn, 1))

        cursor = get_cursor(self.conn)
        self.assertEqual(cursor.sequence, 42)
        self.assertEqual(cursor.last_success, NOW)
        self.assertFalse(cursor.gap_detected)

    def test_duplicate_kills_are_counted_not_duplicated(self) -> None:
        kills = [parse_killmail(kill_item(1))]
        record_package(self.conn, kills, cursor_sequence=42, received_at=NOW)
        again = record_package(self.conn, kills, cursor_sequence=43, received_at=NOW)
        self.assertEqual(again.new_killmail_ids, [])
        self.assertEqual(again.duplicates, 1)
        self.assertEqual(count_kills(self.conn), 1)
        self.assertEqual(get_cursor(self.conn).sequence, 43)  # cursor avançou

    def test_out_of_scope_discarded_but_cursor_advances(self) -> None:
        kills = [parse_killmail(kill_item(1, solar_system_id=99999))]
        result = record_package(
            self.conn, kills, cursor_sequence=42, received_at=NOW, scope=lambda sid: False
        )
        self.assertEqual(result.out_of_scope, 1)
        self.assertEqual(result.new_killmail_ids, [])
        self.assertEqual(count_kills(self.conn), 0)
        self.assertEqual(get_cursor(self.conn).sequence, 42)

    def test_scope_allows_only_matching(self) -> None:
        kills = [parse_killmail(kill_item(1, solar_system_id=101)),
                 parse_killmail(kill_item(2, solar_system_id=102))]
        result = record_package(
            self.conn, kills, cursor_sequence=42, received_at=NOW,
            scope=lambda sid: sid == 101,
        )
        self.assertEqual(result.new_killmail_ids, [1])
        self.assertEqual(result.out_of_scope, 1)

    def test_kill_without_system_is_discarded_by_default(self) -> None:
        kills = [parse_killmail(kill_item(1, solar_system_id=None))]
        result = record_package(self.conn, kills, cursor_sequence=42, received_at=NOW)
        self.assertEqual(result.out_of_scope, 1)
        self.assertEqual(count_kills(self.conn), 0)

    def test_single_transaction_rolls_back_together(self) -> None:
        """Falha no meio (FK) não deixa cursor nem kills pela metade."""
        kills = [
            parse_killmail(kill_item(1, solar_system_id=101)),
            parse_killmail(kill_item(2, solar_system_id=88888)),  # fora do banco
        ]
        with self.assertRaises(sqlite3.IntegrityError):
            record_package(
                self.conn, kills, cursor_sequence=42, received_at=NOW,
                scope=lambda sid: True,  # escopo permite, o banco rejeita (FK)
            )
        self.assertIsNone(get_cursor(self.conn))  # nada gravado
        self.assertEqual(count_kills(self.conn), 0)

    def test_list_kills_orders_by_combat_at_not_receipt(self) -> None:
        # combates fora de ordem temporal; recebimento na ordem inversa
        kills = [
            parse_killmail(kill_item(1, killmail_time="2026-12-04T12:00:00Z")),
            parse_killmail(kill_item(2, killmail_time="2026-12-04T14:00:00Z")),
            parse_killmail(kill_item(3, killmail_time="2026-12-04T13:00:00Z")),
        ]
        record_package(self.conn, kills, cursor_sequence=42, received_at=NOW)
        rows = list_kills(self.conn)
        self.assertEqual([r["killmail_id"] for r in rows], [2, 3, 1])

    def test_list_kills_filtered_by_system(self) -> None:
        kills = [parse_killmail(kill_item(1, solar_system_id=101)),
                 parse_killmail(esi_kill(2, solar_system_id=102))]
        record_package(self.conn, kills, cursor_sequence=42, received_at=NOW)
        rows = list_kills(self.conn, system_id=102)
        self.assertEqual([r["killmail_id"] for r in rows], [2])
        self.assertEqual(rows[0]["system_name"], "I60-9Q")

    def test_get_kill_joins_system(self) -> None:
        record_package(
            self.conn, [parse_killmail(kill_item(1))], cursor_sequence=42, received_at=NOW
        )
        row = get_kill(self.conn, 1)
        self.assertEqual(row["system_name"], "JZV-F4")
        self.assertEqual(row["ship_type_id"], 670)
        self.assertEqual(row["zkill_url"], "https://zkillboard.com/kill/101010101/")
        self.assertIn("2001", row["attackers_json"] + row["victim_char_id"].__str__())

    def test_gap_flag_saved(self) -> None:
        record_package(
            self.conn, [parse_killmail(kill_item(1))], cursor_sequence=42,
            received_at=NOW, gap_detected=True,
        )
        self.assertTrue(get_cursor(self.conn).gap_detected)

    def test_attackers_json_roundtrip(self) -> None:
        import json as _json

        record_package(
            self.conn, [parse_killmail(kill_item(1))], cursor_sequence=42, received_at=NOW
        )
        row = get_kill(self.conn, 1)
        attackers = _json.loads(row["attackers_json"])
        self.assertEqual(attackers[0]["character_id"], 3001)
        self.assertTrue(attackers[0]["final_blow"])

    def test_package_helper_shape(self) -> None:
        # fixture de pacote é lista de itens no formato R2Z2
        items = package(kill_item(1), kill_item(2))
        kills = [parse_killmail(item) for item in items]
        result = record_package(self.conn, kills, cursor_sequence=42, received_at=NOW)
        self.assertEqual(result.new_killmail_ids, [1, 2])


if __name__ == "__main__":
    unittest.main()
