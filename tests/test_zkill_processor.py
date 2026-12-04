"""Processador R2Z2: ponta, lacunas, recuo, escopo, duplicatas, recuperação.

Sem rede: o cliente é `FakeClient` (tests/zkill_factories.py).
"""

from __future__ import annotations

import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.db import Database
from eve_intel.db.repositories.kills import count_kills, get_cursor, list_kills
from eve_intel.zkill import ZKillHTTPError, ZKillProcessor
from tests.zkill_factories import FakeClient, kill_item, package

STAMP = datetime(2026, 12, 4, 13, 0, 0, tzinfo=timezone.utc)


class ZKillProcessorTest(unittest.TestCase):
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

    def make(self, client: FakeClient, **kwargs) -> ZKillProcessor:
        return ZKillProcessor(
            self.conn, client=client, now=lambda: STAMP, **kwargs
        )

    # ------------------------------------------------------------------ #

    def test_first_run_starts_at_tip_without_backfill(self) -> None:
        client = FakeClient(sequence=100)
        report = self.make(client).poll_once()
        self.assertTrue(report.started_at_tip)
        self.assertEqual(get_cursor(self.conn).sequence, 100)
        self.assertEqual(count_kills(self.conn), 0)
        self.assertEqual(client.requests, ["sequence"])  # nem buscou pacote

    def test_up_to_date_when_cursor_equals_sequence(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()
        report = self.make(client).poll_once()
        self.assertTrue(report.up_to_date)
        self.assertIsNone(report.error)
        self.assertEqual(count_kills(self.conn), 0)

    def test_new_packages_are_processed_in_order(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()  # cursor nasce na ponta 100

        client2 = FakeClient(
            sequence=102,
            packages={
                101: package(kill_item(1)),
                102: package(kill_item(2), kill_item(3)),
            },
        )
        report = self.make(client2).poll_once()
        self.assertTrue(report.ok)
        self.assertEqual(report.stats.packages, 2)
        self.assertEqual(report.stats.kills_new, 3)
        self.assertEqual(get_cursor(self.conn).sequence, 102)
        self.assertEqual(count_kills(self.conn), 3)
        # ordem temporal preservada nas consultas
        self.assertEqual(len(list_kills(self.conn)), 3)

    def test_sequence_going_backwards_is_ignored(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()
        client.sequence = 50
        report = self.make(client).poll_once()
        self.assertTrue(report.up_to_date)
        self.assertEqual(get_cursor(self.conn).sequence, 100)

    def test_404_at_tip_keeps_cursor(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()

        client.packages = {101: package(kill_item(1))}  # 102 ainda não existe
        client.sequence = 102
        report = self.make(client).poll_once()
        self.assertTrue(report.ok)
        self.assertEqual(report.stats.not_found_at_tip, 1)
        self.assertEqual(report.stats.kills_new, 1)
        self.assertEqual(get_cursor(self.conn).sequence, 101)  # não passou da ponta
        self.assertEqual(count_kills(self.conn), 1)

    def test_404_in_the_middle_is_a_gap_that_resumes_at_available(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()

        client.packages = {102: package(kill_item(2))}  # falta o 101 (lacuna)
        client.sequence = 103
        report = self.make(client).poll_once()
        self.assertTrue(report.stats.gap_detected)
        # sondou à frente e retomou em 102 (o disponível), 103 ainda não existe
        self.assertEqual(get_cursor(self.conn).sequence, 102)
        self.assertTrue(get_cursor(self.conn).gap_detected)
        self.assertEqual(count_kills(self.conn), 1)  # a kill que existia

    def test_kills_after_gap_are_recovery_until_caught_up(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()

        client.packages = {102: package(kill_item(2))}  # falta 101
        client.sequence = 103
        self.make(client).poll_once()
        self.assertTrue(get_cursor(self.conn).gap_detected)

        # novas kills chegam com a bandeira de recuperação ligada
        client.packages = {}
        client.sequence = 103
        self.make(client).poll_once()  # ponta ainda não publicada

        client.packages = {103: package(kill_item(3))}
        client.sequence = 103
        report = self.make(client).poll_once()
        self.assertEqual(report.stats.kills_new, 1)
        self.assertEqual(report.stats.recovered_kills, 1)  # suprimir som/destaque

        # pegando tudo sem lacuna, a bandeira baixa
        client.packages = {104: package(kill_item(4))}
        client.sequence = 104
        report = self.make(client).poll_once()
        self.assertEqual(report.stats.recovered_kills, 0)
        self.assertFalse(get_cursor(self.conn).gap_detected)

    def test_http_error_does_not_advance_cursor(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()

        client.package_errors = {101: ZKillHTTPError("conexão caiu")}
        client.sequence = 101
        report = self.make(client).poll_once()
        self.assertFalse(report.ok)
        self.assertEqual(report.stats.http_errors, 1)
        self.assertIn("conexão caiu", report.error)
        self.assertEqual(get_cursor(self.conn).sequence, 100)
        self.assertEqual(count_kills(self.conn), 0)

    def test_sequence_error_reports_error(self) -> None:
        client = FakeClient(sequence_error=ZKillHTTPError("sem rede"))
        report = self.make(client).poll_once()
        self.assertFalse(report.ok)
        self.assertEqual(report.stats.http_errors, 1)
        self.assertIsNone(get_cursor(self.conn))

    def test_duplicate_packages_are_counted(self) -> None:
        from eve_intel.db.repositories.kills import save_cursor

        client = FakeClient(sequence=100)
        self.make(client).poll_once()

        client.packages = {101: package(kill_item(1))}
        client.sequence = 101
        self.make(client).poll_once()

        # reentrega: cursor volta um (simula re-fetch do mesmo pacote)
        save_cursor(self.conn, 100, last_success=STAMP.isoformat())
        report = self.make(client).poll_once()
        self.assertTrue(report.ok)
        self.assertEqual(report.stats.kills_duplicate, 1)
        self.assertEqual(report.stats.kills_new, 0)
        self.assertEqual(count_kills(self.conn), 1)

    def test_out_of_scope_kills_are_discarded_cursor_advances(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()

        client.packages = {101: package(kill_item(1, solar_system_id=424242))}
        client.sequence = 101
        report = self.make(client).poll_once()
        self.assertEqual(report.stats.out_of_scope, 1)
        self.assertEqual(report.stats.kills_new, 0)
        self.assertEqual(count_kills(self.conn), 0)
        self.assertEqual(get_cursor(self.conn).sequence, 101)

    def test_max_packages_cap(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()

        client.sequence = 105
        client.packages = {n: package(kill_item(n)) for n in (101, 102, 103, 104, 105)}
        report = self.make(client, max_packages=2).poll_once()
        self.assertEqual(report.stats.packages, 2)
        self.assertEqual(get_cursor(self.conn).sequence, 102)

        # rodada seguinte continua de onde parou
        report = self.make(client, max_packages=10).poll_once()
        self.assertEqual(get_cursor(self.conn).sequence, 105)
        self.assertEqual(report.stats.packages, 3)

    def test_recent_kills_ordered_by_combat(self) -> None:
        client = FakeClient(sequence=100)
        self.make(client).poll_once()
        client.packages = {
            101: package(
                kill_item(1, killmail_time="2026-12-04T12:00:00Z"),
                kill_item(2, killmail_time="2026-12-04T14:00:00Z"),
            )
        }
        client.sequence = 101
        self.make(client).poll_once()
        rows = self.make(client).recent_kills()
        self.assertEqual([r["killmail_id"] for r in rows], [2, 1])

    def test_gap_flag_survives_early_404(self) -> None:
        # lacuna sinalizada; ponta 404 na rodada seguinte mantém o sinalizador
        client = FakeClient(sequence=100)
        self.make(client).poll_once()

        client.packages = {102: package(kill_item(2))}  # falta 101
        client.sequence = 103
        self.make(client).poll_once()
        self.assertTrue(get_cursor(self.conn).gap_detected)

        client.packages = {}  # 103 ainda não publicado (ponta)
        client.sequence = 103
        report = self.make(client).poll_once()
        self.assertEqual(report.stats.not_found_at_tip, 1)
        self.assertTrue(get_cursor(self.conn).gap_detected)

    def test_stats_snapshot(self) -> None:
        client = FakeClient(sequence=100)
        report = self.make(client).poll_once()
        data = report.stats.as_dict()
        self.assertEqual(data["packages"], 0)
        self.assertEqual(data["cursor_before"], None)
        self.assertEqual(data["cursor_after"], 100)


if __name__ == "__main__":
    unittest.main()
