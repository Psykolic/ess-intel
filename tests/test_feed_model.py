"""Feed de eventos e status das fontes (Qt-free) — fase 2D."""

from __future__ import annotations

import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.db import Database
from eve_intel.ui.feed_model import (
    events_since,
    feed_rows,
    format_age,
    last_event_id,
    source_statuses,
    systems_to_pulse,
)

NOW = datetime(2026, 12, 4, 13, 0, 0)
T0 = "2026-12-04T12:58:00"   # 2 min atrás
T1 = "2026-12-04T12:30:00"   # 30 min atrás
FUTURE = "2026-12-04T14:00:00"


class FeedFixtureTest(unittest.TestCase):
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
        for system_id, name in ((101, "JZV-F4"), (102, "I60-9Q"), (103, "B-R5")):
            self.conn.execute(
                "INSERT INTO systems (system_id, name, region_id, x, y, security, sde_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (system_id, name, 10000001, 0.0, 0.0, -0.1, "test"),
            )
        self._file_id = self._add_log_file("a.txt")
        self._event_seq = 0

    def _add_log_file(self, name: str, *, active: int = 1) -> int:
        cursor = self.conn.execute(
            "INSERT INTO log_files (path, session_id, channel, observer, encoding, "
            "offset, active, first_seen, last_check) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)",
            (name, f"session|{name}", "NEO Intel", "Psykolic", "utf-16-le",
             active, NOW.isoformat(), NOW.isoformat()),
        )
        return int(cursor.lastrowid)

    def add_event(
        self,
        *,
        author: str = "Killer",
        text: str = "JZV-F4 +3",
        eve_time: str = T0,
        mentions: list[tuple[int, str, int, int]] | None = None,
        observations: int = 1,
        alert_system: int | None = None,
        channel: str = "NEO Intel",
    ) -> int:
        """Um evento; menções = (system_id, classe, ambíguo, quantity)."""
        self._event_seq += 1
        event_id = self._event_seq
        dedup = f"{channel}|{author}|{eve_time}|{text}|{event_id}"
        self.conn.execute(
            "INSERT INTO chat_events (event_id, dedup_key, channel, author, eve_time, "
            "original_text, received_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (event_id, dedup, channel, author, eve_time, text, NOW.isoformat()),
        )
        for index in range(observations):
            self.conn.execute(
                "INSERT INTO observations (event_id, file_id, line_pos) VALUES (?, ?, ?)",
                (event_id, self._file_id, index * 10),
            )
        for system_id, klass, ambiguous, quantity in mentions or []:
            self.conn.execute(
                "INSERT INTO mentions (event_id, snippet, system_id, ambiguous, class, "
                "quantity, occurrence_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (event_id, "trecho", system_id, ambiguous, klass, quantity, eve_time),
            )
        if alert_system is not None:
            self.conn.execute(
                "INSERT INTO alerts (event_id, system_id, distance, reason, emitted_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (event_id, alert_system, 2, "motivo", NOW.isoformat()),
            )
        self.conn.commit()
        return event_id


class FeedRowsTest(FeedFixtureTest):
    def test_row_fields(self) -> None:
        self.add_event(
            text="JZV-F4 +3 neuts",
            mentions=[(101, "sighting", 0, 3)],
            observations=3,
            alert_system=101,
        )
        rows = feed_rows(self.conn, now=NOW, expiry_minutes=30)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.event_id, 1)
        self.assertEqual(row.channel, "NEO Intel")
        self.assertEqual(row.author, "Killer")
        self.assertEqual(row.eve_time, T0)
        self.assertEqual(row.original_text, "JZV-F4 +3 neuts")
        self.assertEqual(row.systems, "JZV-F4")
        self.assertEqual(row.classes, "sighting")
        self.assertEqual(row.observations, 3)
        self.assertTrue(row.sound)
        self.assertFalse(row.ambiguous)
        self.assertEqual(row.primary_system_id, 101)
        self.assertEqual(row.system_ids, (101,))
        self.assertAlmostEqual(row.age_minutes, 2.0)
        self.assertTrue(row.is_recent)

    def test_order_is_newest_first_and_limit_respected(self) -> None:
        for index in range(3):
            self.add_event(author=f"A{index}", text=f"JZV-F4 {index}",
                           mentions=[(101, "sighting", 0, None)])
        rows = feed_rows(self.conn, now=NOW)
        self.assertEqual([r.event_id for r in rows], [3, 2, 1])
        limited = feed_rows(self.conn, limit=2)
        self.assertEqual([r.event_id for r in limited], [3, 2])

    def test_multi_system_row(self) -> None:
        self.add_event(
            text="JZV-F4 -> I60-9Q",
            mentions=[(101, "direction", 0, None), (102, "direction", 0, None)],
        )
        row = feed_rows(self.conn, now=NOW)[0]
        self.assertEqual(row.system_ids, (101, 102))  # determinístico: ordenado
        self.assertEqual(row.systems, "JZV-F4 | I60-9Q")  # ordem da citação
        self.assertEqual(row.classes, "direction")

    def test_ambiguous_and_clear_rows(self) -> None:
        self.add_event(text="JZV-F +2", mentions=[(None, "sighting", 1, 2)])
        self.add_event(author="Dari", text="I60-9Q clr",
                       mentions=[(102, "clear", 0, None)])
        rows = {row.author: row for row in feed_rows(self.conn, now=NOW)}
        self.assertTrue(rows["Killer"].ambiguous)
        self.assertFalse(rows["Killer"].sound)
        self.assertIsNone(rows["Killer"].primary_system_id)
        self.assertEqual(rows["Dari"].classes, "clear")

    def test_age_and_recency(self) -> None:
        self.add_event(author="A", text="1", mentions=[], eve_time=T1)     # 30 min
        self.add_event(author="B", text="2", mentions=[], eve_time=T0)     # 2 min
        self.add_event(author="C", text="3", mentions=[], eve_time=FUTURE) # futuro
        self.add_event(author="D", text="4", mentions=[], eve_time="lixo") # sem parse
        rows = {row.author: row for row in feed_rows(self.conn, now=NOW, expiry_minutes=30)}
        self.assertAlmostEqual(rows["A"].age_minutes, 30.0)
        self.assertTrue(rows["A"].is_recent)  # limite inclusivo
        self.assertTrue(rows["B"].is_recent)
        self.assertTrue(rows["C"].is_recent)  # relógio adiantado vale
        self.assertIsNone(rows["D"].age_minutes)
        self.assertTrue(rows["D"].is_recent)

    def test_single_observation_hides_count(self) -> None:
        self.add_event(mentions=[(101, "sighting", 0, None)])
        row = feed_rows(self.conn, now=NOW)[0]
        self.assertEqual(row.observations, 1)


class PulseCursorTest(FeedFixtureTest):
    def test_last_event_and_events_since(self) -> None:
        self.assertEqual(last_event_id(self.conn), 0)
        first = self.add_event(mentions=[(101, "sighting", 0, None)])
        second = self.add_event(mentions=[(101, "sighting", 0, None)])
        self.assertEqual(last_event_id(self.conn), second)
        self.assertEqual(events_since(self.conn, first), [second])
        self.assertEqual(events_since(self.conn, second), [])

    def test_systems_to_pulse_only_positions(self) -> None:
        first = self.add_event(mentions=[(101, "sighting", 0, None)])
        self.add_event(author="Dari", mentions=[(102, "question", 0, None)])
        self.add_event(author="Alguem", mentions=[(103, "clear", 0, None)])
        pulses = systems_to_pulse(self.conn, first)
        self.assertEqual(pulses, {})  # pergunta/clear não pulsam; evento 1 é antigo

        pulses = systems_to_pulse(self.conn, 0)
        self.assertEqual(pulses, {1: [101]})

    def test_pulse_dedupes_systems_within_event(self) -> None:
        self.add_event(
            mentions=[(101, "sighting", 0, None), (101, "direction", 0, None)]
        )
        self.assertEqual(systems_to_pulse(self.conn, 0), {1: [101]})


class FormatAgeTest(unittest.TestCase):
    def test_format(self) -> None:
        self.assertEqual(format_age(None), "—")
        self.assertEqual(format_age(0.4), "agora")
        self.assertEqual(format_age(42), "42 min")
        self.assertEqual(format_age(59.9), "59 min")
        self.assertEqual(format_age(60), "1 h 00")
        self.assertEqual(format_age(125), "2 h 05")
        self.assertEqual(format_age(60 * 24 + 5), "1 d")
        self.assertEqual(format_age(60 * 48 + 5), "2 d")


class SourceStatusTest(FeedFixtureTest):
    def test_empty_database(self) -> None:
        statuses = {s.name: s for s in source_statuses(self.conn)}
        self.assertEqual(statuses["SDE"].state, "ausente")
        self.assertEqual(statuses["Chatlogs"].state, "ok")  # 1 arquivo ativo
        self.assertEqual(statuses["Eventos"].state, "ausente")
        self.assertEqual(statuses["Alertas"].state, "ausente")
        self.assertEqual(statuses["Vocabulário"].state, "ok")

    def test_with_sde_events_and_alerts(self) -> None:
        self.conn.execute(
            "INSERT INTO sde_meta (key, value) VALUES ('build', 'test-1')"
        )
        self.conn.commit()
        self.add_event(mentions=[(101, "sighting", 0, 3)], alert_system=101)
        statuses = {s.name: s for s in source_statuses(self.conn)}
        self.assertEqual(statuses["SDE"].detail, "test-1 · ? sistemas")  # sem 'systems'
        self.assertEqual(statuses["Eventos"].detail.count("evento"), 1)
        self.assertIn("1", statuses["Alertas"].detail)
        self.assertEqual(statuses["Vocabulário"].state, "ok")

    def test_inactive_logs_and_read_errors(self) -> None:
        self._add_log_file("b.txt", active=0)
        statuses = {s.name: s for s in source_statuses(self.conn, read_errors=2)}
        self.assertEqual(statuses["Chatlogs"].state, "erro")
        self.assertIn("2 erro(s)", statuses["Chatlogs"].detail)

    def test_no_active_logs(self) -> None:
        self.conn.execute("UPDATE log_files SET active = 0")
        self.conn.commit()
        statuses = {s.name: s for s in source_statuses(self.conn)}
        self.assertEqual(statuses["Chatlogs"].state, "ausente")

    def test_unresolved_tokens_warn(self) -> None:
        statuses = {s.name: s for s in source_statuses(self.conn, unresolved_tokens=["f4"])}
        self.assertEqual(statuses["Vocabulário"].state, "atencao")
        self.assertIn("f4", statuses["Vocabulário"].detail)


if __name__ == "__main__":
    unittest.main()
