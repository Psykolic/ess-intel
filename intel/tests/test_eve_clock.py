"""Relógio EVE (UTC ingênuo) em toda comparação com horário de chat.

Os testes não usam o relógio real: `eve_clock_now` é injetado e o
`datetime.now()` local é simulado em UTC-3 (o fuso do dono). Sem a correção,
cada caso compara a hora EVE com a hora local e erra por três horas.
"""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from eve_intel import app
from eve_intel.db import Database
from eve_intel.intel.alerts import AlertPolicy, plan_alerts
from eve_intel.intel.models import SIGHTING, ResolvedMention
from eve_intel.intel.state import system_states
from eve_intel.ui import feed_model
from tests.chatlog_factories import build_chatlog

# Hora EVE fixa; numa máquina UTC-3 o relógio local está três horas atrás.
EVE_NOW = datetime(2026, 12, 4, 13, 0, 0)
LOCAL_NOW = EVE_NOW - timedelta(hours=3)
# Evento de 3 h 35 atrás em UTC: com o relógio local pareceria ter 35 min.
OLD_EVENT = EVE_NOW - timedelta(hours=3, minutes=35)


def _local_clock():
    """`datetime` com `now()` local simulado (o resto delega ao real)."""

    class LocalDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return LOCAL_NOW
            return LOCAL_NOW.replace(tzinfo=timezone.utc).astimezone(tz)

    return LocalDateTime


class FeedClockTest(unittest.TestCase):
    def test_default_age_uses_eve_clock_not_local_time(self) -> None:
        with TemporaryDirectory() as tmp:
            database = Database(Path(tmp) / "intel.db")
            try:
                conn = database.connect()
                database.init_schema(conn)
                conn.execute(
                    "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
                    "original_text, received_at) VALUES (?, ?, ?, ?, ?, ?)",
                    ("k", "NEO Intel", "Killer", OLD_EVENT.isoformat(), "Dois +3",
                     OLD_EVENT.isoformat()),
                )
                conn.commit()

                with mock.patch.object(feed_model, "datetime", _local_clock()), (
                    mock.patch.object(feed_model, "eve_clock_now", return_value=EVE_NOW)
                ):
                    row = feed_model.feed_rows(conn)[0]
            finally:
                # Fecha antes de o TemporaryDirectory apagar a pasta (Windows
                # recusa remover um intel.db ainda aberto: WinError 32).
                database.close()

        self.assertAlmostEqual(row.age_minutes, 215.0)
        self.assertFalse(row.is_recent)


class StateClockTest(unittest.TestCase):
    def test_sighting_older_than_expiry_is_inactive_despite_local_clock(self) -> None:
        mentions = [
            {
                "system_id": 101,
                "class": SIGHTING,
                "occurrence_at": OLD_EVENT.isoformat(),
            }
        ]
        from eve_intel.intel import state as state_module

        # Expiração de 60 min: com o relógio local o evento (09:25 contra 10:00)
        # teria 35 min e ainda estaria ativo; só o relógio EVE dá 215 min.
        with mock.patch.object(state_module, "datetime", _local_clock()), (
            mock.patch.object(state_module, "eve_clock_now", return_value=EVE_NOW)
        ):
            states = system_states(mentions, expiry_minutes=60)

        self.assertFalse(states[101].active)


class AlertClockTest(unittest.TestCase):
    def test_old_sighting_does_not_sound(self) -> None:
        mention = ResolvedMention(
            snippet="Dois +3",
            mention_class=SIGHTING,
            system_id=101,
            system_name="Dois",
            quantity=3,
            occurrence_at=OLD_EVENT.isoformat(),
        )
        # Expiração de 60 min: o relógio local veria 35 min (soaria); o EVE vê
        # 215 min e mantém o alerta silencioso.
        policy = AlertPolicy(
            home_system="Home-One", min_jumps=0, max_jumps=5, expiry_minutes=60
        )
        from eve_intel.intel import alerts as alerts_module

        with mock.patch.object(alerts_module, "datetime", _local_clock()), (
            mock.patch.object(alerts_module, "eve_clock_now", return_value=EVE_NOW)
        ):
            plans = plan_alerts([mention], {101: 1}, policy)

        self.assertEqual(plans, [])


class ScanLogsClockTest(unittest.TestCase):
    def test_session_from_an_hour_ago_is_history_at_utc_minus_3(self) -> None:
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            database = Database(base / "intel.db")
            try:
                conn = database.connect()
                database.init_schema(conn)

                folder = base / "Chatlogs"
                session = (EVE_NOW - timedelta(hours=1)).strftime("%Y.%m.%d %H:%M:%S")
                header = [
                    "\t-------------------------------------------------------------",
                    "\tChannel ID:      'intel.neo'",
                    "\tChannel Name:    'NEO Intel'",
                    "\tListener:        Psykolic",
                    f"\tSession started: {session}",
                    "\t-------------------------------------------------------------",
                ]
                build_chatlog(folder / "NEO Intel_20261204120000.txt", header=header)

                out = io.StringIO()
                with mock.patch("datetime.datetime", _local_clock()), (
                    mock.patch("eve_intel.logs.discover.eve_clock_now",
                               return_value=EVE_NOW)
                ), redirect_stdout(out):
                    code = app._cmd_scan_logs(conn, str(folder), None)
            finally:
                # Fecha antes de o TemporaryDirectory apagar a pasta (Windows
                # recusa remover um intel.db ainda aberto: WinError 32).
                database.close()

        self.assertEqual(code, 0)
        self.assertIn("do fim (histórico", out.getvalue())
        self.assertNotIn("do cabeçalho (sessão nova)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
