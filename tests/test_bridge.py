"""Ponte de alertas (`ess-bridge.json`): schema 1, filtro de ativos e escrita."""

from __future__ import annotations

import json
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from eve_intel.bridge import bridge_path, build_bridge, write_bridge
from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.intel.live import STATE_OK, LivePipeline
from eve_intel.intel.models import CLEAR, DIRECTION, SIGHTING
from eve_intel.intel.vocabulary import Vocabulary
from eve_intel.logs.discover import eve_clock_now
from tests.chatlog_factories import build_chatlog

NOW = datetime(2026, 11, 26, 13, 30, 0)
RECENT = "2026-11-26T13:00:00"
OLDER = "2026-11-26T13:20:00"
NEWER = "2026-11-26T13:25:00"
EXPIRED = "2026-11-26T12:00:00"   # 90 min antes de NOW (expiração padrão 30)
CLEAR_AT = "2026-11-26T13:05:00"

HOME_ID = 9001      # JZV-F4
NEAR_ID = 9002      # I60-9Q
OTHER_ID = 9003     # 7RM-N0


class BridgeDataCase(unittest.TestCase):
    """Banco em memória com sistemas e helpers para evento/menção/alerta."""

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.database = Database(":memory:")
        self.conn = self.database.connect()
        self.database.init_schema(self.conn)
        self.addCleanup(self.database.close)
        self.conn.execute(
            "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, ?)",
            (10000001, "Regiao Alfa", "test"),
        )
        for index, (system_id, name) in enumerate(
            [(HOME_ID, "JZV-F4"), (NEAR_ID, "I60-9Q"), (OTHER_ID, "7RM-N0")]
        ):
            self.conn.execute(
                "INSERT INTO systems "
                "(system_id, name, region_id, x, y, security, sde_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (system_id, name, 10000001, float(index), 0.0, -0.1, "test"),
            )
        self.conn.commit()
        self.prefs = Preferences(home_system="JZV-F4", channels=[], expiry_minutes=30)

    def add_event(self, event_id: int, text: str, eve_time: str) -> None:
        self.conn.execute(
            "INSERT INTO chat_events "
            "(event_id, dedup_key, channel, author, eve_time, original_text, received_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (event_id, f"chave-{event_id}", "NEO Intel", "Killer", eve_time, text, eve_time),
        )

    def add_mention(
        self, event_id: int, system_id: int, klass: str, occurrence: str,
    ) -> None:
        self.conn.execute(
            "INSERT INTO mentions (event_id, snippet, system_id, class, occurrence_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (event_id, "trecho", system_id, klass, occurrence),
        )

    def add_alert(self, event_id: int, system_id: int, distance: int) -> None:
        self.conn.execute(
            "INSERT INTO alerts (event_id, system_id, distance, reason, emitted_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (event_id, system_id, distance, "motivo", RECENT),
        )

    def add_sighting(self, event_id: int, system_id: int, occurrence: str,
                     text: str = "JZV-F4 +2", distance: int = 0) -> None:
        self.add_event(event_id, text, occurrence)
        self.add_mention(event_id, system_id, SIGHTING, occurrence)
        self.add_alert(event_id, system_id, distance)


class BuildBridgeTest(BridgeDataCase):
    def test_schema_one_format(self) -> None:
        self.add_sighting(1, HOME_ID, RECENT, text="JZV-F4 +3 neuts")
        self.conn.commit()

        data = build_bridge(self.conn, self.prefs, now=NOW)

        self.assertEqual(set(data), {"schema", "written_at", "home", "alerts"})
        self.assertEqual(data["schema"], 1)
        self.assertEqual(data["written_at"], "2026-11-26T13:30:00Z")
        self.assertEqual(data["home"], "JZV-F4")
        self.assertEqual(data["alerts"], [{
            "event_id": 1,
            "system": "JZV-F4",
            "jumps": 0,
            "class": SIGHTING,
            "text": "JZV-F4 +3 neuts",
            "occurred_at": "2026-11-26T13:00:00Z",
        }])

    def test_empty_list_when_no_alert(self) -> None:
        data = build_bridge(self.conn, self.prefs, now=NOW)
        self.assertEqual(data["alerts"], [])

    def test_expired_alert_is_left_out(self) -> None:
        self.add_sighting(1, HOME_ID, RECENT)
        self.add_sighting(2, OTHER_ID, EXPIRED, text="7RM-N0 +2")
        self.conn.commit()

        data = build_bridge(self.conn, self.prefs, now=NOW)

        self.assertEqual([alert["event_id"] for alert in data["alerts"]], [1])

    def test_old_alert_does_not_return_with_new_sighting(self) -> None:
        # o sistema volta a ficar ativo, mas o alerta antigo já expirou
        self.add_sighting(1, HOME_ID, EXPIRED, text="JZV-F4 +1 neuts")
        self.add_sighting(2, HOME_ID, NEWER, text="JZV-F4 +3 neuts")
        self.conn.commit()

        data = build_bridge(self.conn, self.prefs, now=NOW)

        self.assertEqual([alert["event_id"] for alert in data["alerts"]], [2])

    def test_alert_before_clear_is_left_out_with_new_sighting(self) -> None:
        # o sistema reativou depois do clear, mas o alerta é anterior a ele
        self.add_sighting(1, HOME_ID, OLDER, text="JZV-F4 +1 neuts")
        self.add_event(2, "JZV-F4 clr", "2026-11-26T13:22:00")
        self.add_mention(2, HOME_ID, CLEAR, "2026-11-26T13:22:00")
        self.add_sighting(3, HOME_ID, NEWER, text="JZV-F4 +3 neuts")
        self.conn.commit()

        data = build_bridge(self.conn, self.prefs, now=NOW)

        self.assertEqual([alert["event_id"] for alert in data["alerts"]], [3])

    def test_system_cleared_later_is_left_out(self) -> None:
        self.add_sighting(1, HOME_ID, RECENT)
        self.add_sighting(2, NEAR_ID, RECENT, text="I60-9Q +2")
        self.add_event(3, "I60-9Q clr", CLEAR_AT)
        self.add_mention(3, NEAR_ID, CLEAR, CLEAR_AT)
        self.conn.commit()

        data = build_bridge(self.conn, self.prefs, now=NOW)

        self.assertEqual([alert["system"] for alert in data["alerts"]], ["JZV-F4"])

    def test_most_recent_first_and_one_item_per_event_system(self) -> None:
        # o mesmo evento/sistema com avistamento e direção continua sendo UM item
        self.add_event(1, "JZV-F4 +3 neuts", OLDER)
        self.add_mention(1, HOME_ID, SIGHTING, OLDER)
        self.add_mention(1, HOME_ID, DIRECTION, OLDER)
        self.add_alert(1, HOME_ID, 0)
        self.add_sighting(2, NEAR_ID, NEWER, text="I60-9Q +2", distance=2)
        self.conn.commit()

        data = build_bridge(self.conn, self.prefs, now=NOW)

        self.assertEqual([alert["event_id"] for alert in data["alerts"]], [2, 1])
        self.assertEqual([alert["jumps"] for alert in data["alerts"]], [2, 0])
        self.assertEqual(
            [alert for alert in data["alerts"] if alert["event_id"] == 1],
            [{
                "event_id": 1,
                "system": "JZV-F4",
                "jumps": 0,
                "class": SIGHTING,
                "text": "JZV-F4 +3 neuts",
                "occurred_at": "2026-11-26T13:20:00Z",
            }],
        )


class WriteBridgeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_write_is_atomic_compact_utf8_and_leaves_no_tmp(self) -> None:
        target = self.base / "dados" / "ess-bridge.json"
        data = {
            "schema": 1,
            "written_at": "2026-11-26T13:30:00Z",
            "home": "JZV-F4",
            "alerts": [{
                "event_id": 1,
                "system": "JZV-F4",
                "jumps": 0,
                "class": SIGHTING,
                "text": "Ação no gate",
                "occurred_at": "2026-11-26T13:00:00Z",
            }],
        }

        write_bridge(target, data)

        raw = target.read_text(encoding="utf-8")
        self.assertEqual(json.loads(raw), data)
        self.assertNotIn("\n", raw)
        self.assertNotIn(": ", raw)
        self.assertNotIn(", ", raw)
        self.assertEqual(list(target.parent.glob("*.tmp")), [])

        write_bridge(target, {**data, "alerts": []})
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["alerts"], [])
        self.assertEqual(list(target.parent.glob("*.tmp")), [])

    def test_bridge_path_uses_the_data_directory(self) -> None:
        with mock.patch.dict(os.environ, {"EVE_INTEL_HOME": str(self.base)}):
            self.assertEqual(bridge_path(), self.base / "ess-bridge.json")


class _Clock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value


class LivePipelineBridgeTest(unittest.TestCase):
    """Heartbeat de 10 s e gravação imediata quando nasce alerta novo."""

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.db_path = self.base / "intel.db"
        self.logs = self.base / "logs"
        self.logs.mkdir()
        database = Database(self.db_path)
        conn = database.connect()
        database.init_schema(conn)
        conn.execute(
            "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, ?)",
            (10000001, "Regiao Alfa", "test"),
        )
        conn.execute(
            "INSERT INTO systems "
            "(system_id, name, region_id, x, y, security, sde_version) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (HOME_ID, "JZV-F4", 10000001, 0.0, 0.0, -0.1, "test"),
        )
        now = eve_clock_now().isoformat()
        conn.execute(
            "INSERT INTO chat_events "
            "(event_id, dedup_key, channel, author, eve_time, original_text, received_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (1, "chave-1", "NEO Intel", "Killer", now, "JZV-F4 +2", now),
        )
        conn.execute(
            "INSERT INTO mentions (event_id, snippet, system_id, class, occurrence_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (1, "trecho", HOME_ID, SIGHTING, now),
        )
        conn.execute(
            "INSERT INTO alerts (event_id, system_id, distance, reason, emitted_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (1, HOME_ID, 0, "motivo", now),
        )
        conn.execute(
            "INSERT INTO distances (home_system_id, system_id, distance, computed_at) "
            "VALUES (?, ?, ?, ?)",
            (HOME_ID, HOME_ID, 0, now),
        )
        conn.commit()
        database.close()

        self.clock = _Clock()
        self.prefs = Preferences(home_system="JZV-F4", channels=[], expiry_minutes=30)
        self.path = build_chatlog(
            self.logs / "NEO Intel_20261126130000.txt",
            header=self._header(),
        )
        self.pipeline = LivePipeline(
            self.db_path,
            self.prefs,
            folder_resolver=lambda: self.logs,
            vocabulary_loader=lambda _prefs: Vocabulary.defaults(),
            clock=self.clock,
            started_at=eve_clock_now() - timedelta(minutes=5),
        )
        self.addCleanup(self.pipeline.close)

    @staticmethod
    def _header() -> list[str]:
        return [
            "\t-------------------------------------------------------------",
            "\tChannel ID:      'intel.neo'",
            "\tChannel Name:    'NEO Intel'",
            "\tListener:        Psykolic",
            "\tSession started: 2026.11.26 13:00:00",
            "\t-------------------------------------------------------------",
        ]

    def _append_alert_line(self) -> None:
        stamp = eve_clock_now().strftime("%Y.%m.%d %H:%M:%S")
        line = f"[ {stamp} ] Killer > JZV-F4 +2 neuts\n"
        with open(self.path, "ab") as handle:
            handle.write(line.encode("utf-16-le"))

    def test_heartbeat_respects_ten_seconds(self) -> None:
        with mock.patch("eve_intel.intel.live.write_bridge") as writer, \
                mock.patch("eve_intel.intel.live.bridge_path",
                           return_value=self.base / "ess-bridge.json"):
            self.assertEqual(self.pipeline.poll().state, STATE_OK)
            self.assertEqual(writer.call_count, 1)      # primeira rodada grava

            self.clock.value = 5.0
            self.pipeline.poll()
            self.assertEqual(writer.call_count, 1)      # ainda dentro dos 10 s

            self.clock.value = 9.9
            self.pipeline.poll()
            self.assertEqual(writer.call_count, 1)

            self.clock.value = 10.0
            self.pipeline.poll()
            self.assertEqual(writer.call_count, 2)      # heartbeat

    def test_new_alert_writes_before_the_heartbeat(self) -> None:
        with mock.patch("eve_intel.intel.live.write_bridge") as writer, \
                mock.patch("eve_intel.intel.live.bridge_path",
                           return_value=self.base / "ess-bridge.json"):
            self.pipeline.poll()
            self.assertEqual(writer.call_count, 1)

            self.clock.value = 2.0                     # < 10 s desde a última
            self._append_alert_line()
            result = self.pipeline.poll()
            self.assertEqual(len(result.alerts), 1)
            self.assertEqual(writer.call_count, 2)

    def test_write_error_never_breaks_the_round(self) -> None:
        with mock.patch("eve_intel.intel.live.write_bridge",
                        side_effect=OSError("disco cheio")), \
                mock.patch("eve_intel.intel.live.bridge_path",
                           return_value=self.base / "ess-bridge.json"):
            result = self.pipeline.poll()
        self.assertEqual(result.state, STATE_OK)


if __name__ == "__main__":
    unittest.main()
