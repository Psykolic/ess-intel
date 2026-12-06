"""Alertas: elegibilidade, um som por evento, retomada silenciosa (fase 2C)."""

from __future__ import annotations

import os
import sqlite3
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from eve_intel.audio import NullSoundPlayer
from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.db.repositories.alerts import (
    alert_exists,
    alerts_for_event,
    count_alerts,
    list_alerts,
    record_alert,
)
from eve_intel.db.repositories.events import count_events
from eve_intel.intel import (
    AlertPlan,
    AlertPolicy,
    IntelProcessor,
    choose_sound,
    plan_alerts,
)
from eve_intel.intel import processor as processor_module
from eve_intel.intel.models import (
    CLEAR,
    DIRECTION,
    QUESTION,
    SIGHTING,
    ResolvedMention,
)
from eve_intel.intel.processor import process_lines
from eve_intel.intel.state import system_states
from eve_intel.logs.watcher import ChatlogWatcher
from tests.chatlog_factories import build_chatlog

APP_START = datetime(2026, 11, 26, 11, 0, 0)
NOW = datetime(2026, 11, 26, 13, 30, 0)
RECENT = "2026-11-26T13:00:00"
OLD = "2026-11-26T11:00:00"  # 2h30 atrás: fora da expiração padrão (30 min)

HOME_ID = 9001  # JZV-F4: distância 0
NEAR_ID = 9002  # distância 2 (na faixa 0-5)
EDGE_ID = 9003  # distância 5 (limite superior, incluso)
FAR_ID = 9004   # distância 6 (fora da faixa)
ISOLATED_ID = 9005  # sem rota por gates (distância NULL)


def mention(system_id, klass=SIGHTING, *, ambiguous=False, occurrence=RECENT,
            name="JZV-F4", quantity=None, direction_from=None, direction_to=None):
    return ResolvedMention(
        snippet="trecho",
        mention_class=klass,
        system_id=None if ambiguous else system_id,
        system_name=None if ambiguous else name,
        quantity=quantity,
        direction_from_id=direction_from,
        direction_to_id=direction_to,
        ambiguous=ambiguous,
        occurrence_at=occurrence,
    )


def policy(**overrides):
    data = dict(
        home_system="JZV-F4",
        min_jumps=0,
        max_jumps=5,
        expiry_minutes=30,
        sound_file=None,
    )
    data.update(overrides)
    return AlertPolicy(**data)


DISTANCES = {
    HOME_ID: 0,
    NEAR_ID: 2,
    EDGE_ID: 5,
    FAR_ID: 6,
    ISOLATED_ID: None,
}


def make_db(base: Path) -> tuple[Database, sqlite3.Connection]:
    database = Database(base / "intel.db")
    conn = database.connect()
    # Se a preparação falhar, fecha a conexão antes de o teste limpar a pasta
    # (Windows recusa remover um intel.db aberto: WinError 32).
    try:
        database.init_schema(conn)
        conn.execute(
            "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, ?)",
            (10000001, "Regiao Alfa", "test"),
        )
        systems = [
            (HOME_ID, "JZV-F4"),
            (NEAR_ID, "I60-9Q"),
            (EDGE_ID, "B-R5"),
            (FAR_ID, "7RM-N0"),
            (ISOLATED_ID, "Isolado"),
        ]
        for index, (system_id, name) in enumerate(systems):
            conn.execute(
                "INSERT INTO systems (system_id, name, region_id, x, y, security, sde_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (system_id, name, 10000001, float(index), 0.0, -0.1, "test"),
            )
        for system_id, distance in DISTANCES.items():
            conn.execute(
                "INSERT INTO distances (home_system_id, system_id, distance, computed_at) "
                "VALUES (?, ?, ?, ?)",
                (HOME_ID, system_id, distance, NOW.isoformat()),
            )
        conn.commit()
    except Exception:
        database.close()
        raise
    return database, conn


def chatlog(folder: Path, name: str, lines: list[str], listener: str = "Psykolic") -> Path:
    header = [
        "\t-------------------------------------------------------------",
        "\tChannel ID:      'intel.neo'",
        "\tChannel Name:    'NEO Intel'",
        f"\tListener:        {listener}",
        "\tSession started: 2026.11.26 13:00:00",
        "\t-------------------------------------------------------------",
    ]
    return build_chatlog(folder / name, lines=lines, header=header)


class PlanAlertsTest(unittest.TestCase):
    def test_in_range_sighting_is_eligible(self) -> None:
        plans = plan_alerts([mention(NEAR_ID, name="I60-9Q")], DISTANCES, policy(), now=NOW)
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0].distance, 2)
        self.assertIn("I60-9Q", plans[0].reason)
        self.assertIn("2 jumps", plans[0].reason)
        self.assertIn("JZV-F4", plans[0].reason)

    def test_home_at_zero_is_eligible(self) -> None:
        plans = plan_alerts([mention(HOME_ID)], DISTANCES, policy(), now=NOW)
        self.assertEqual([p.distance for p in plans], [0])

    def test_upper_boundary_is_inclusive(self) -> None:
        plans = plan_alerts([mention(EDGE_ID, name="B-R5")], DISTANCES, policy(), now=NOW)
        self.assertEqual([p.distance for p in plans], [5])

    def test_out_of_range_is_not_eligible(self) -> None:
        plans = plan_alerts([mention(FAR_ID, name="7RM-N0")], DISTANCES, policy(), now=NOW)
        self.assertEqual(plans, [])

    def test_below_minimum_is_not_eligible(self) -> None:
        plans = plan_alerts(
            [mention(NEAR_ID, name="I60-9Q")], DISTANCES, policy(min_jumps=3), now=NOW
        )
        self.assertEqual(plans, [])

    def test_question_and_clear_never_alert(self) -> None:
        for klass in (QUESTION, CLEAR):
            self.assertEqual(
                plan_alerts(
                    [mention(NEAR_ID, klass, name="I60-9Q")], DISTANCES, policy(), now=NOW
                ),
                [],
            )

    def test_direction_alerts(self) -> None:
        mention_to = mention(
            NEAR_ID, DIRECTION, name="I60-9Q", direction_from=HOME_ID, direction_to=NEAR_ID
        )
        plans = plan_alerts([mention_to], DISTANCES, policy(), now=NOW)
        self.assertEqual(len(plans), 1)

    def test_ambiguous_mention_is_silent(self) -> None:
        plans = plan_alerts(
            [mention(NEAR_ID, ambiguous=True)], DISTANCES, policy(), now=NOW
        )
        self.assertEqual(plans, [])

    def test_system_without_route_is_silent(self) -> None:
        plans = plan_alerts([mention(ISOLATED_ID, name="Isolado")], DISTANCES, policy(), now=NOW)
        self.assertEqual(plans, [])

    def test_expired_report_is_silent(self) -> None:
        plans = plan_alerts(
            [mention(NEAR_ID, name="I60-9Q", occurrence=OLD)], DISTANCES, policy(), now=NOW
        )
        self.assertEqual(plans, [])

    def test_future_occurrence_is_fresh(self) -> None:
        ahead = (NOW + timedelta(minutes=10)).isoformat()
        plans = plan_alerts(
            [mention(NEAR_ID, name="I60-9Q", occurrence=ahead)], DISTANCES, policy(), now=NOW
        )
        self.assertEqual(len(plans), 1)

    def test_no_expiry_when_occurrence_missing(self) -> None:
        plans = plan_alerts(
            [mention(NEAR_ID, name="I60-9Q", occurrence=None)], DISTANCES, policy(), now=NOW
        )
        self.assertEqual(len(plans), 1)

    def test_plans_sorted_by_distance(self) -> None:
        plans = plan_alerts(
            [mention(EDGE_ID, name="B-R5"), mention(NEAR_ID, name="I60-9Q"), mention(HOME_ID)],
            DISTANCES,
            policy(),
            now=NOW,
        )
        self.assertEqual([p.distance for p in plans], [0, 2, 5])

    def test_policy_from_prefs(self) -> None:
        prefs = Preferences()
        built = AlertPolicy.from_prefs(prefs)
        self.assertEqual(built.home_system, "JZV-F4")
        self.assertEqual((built.min_jumps, built.max_jumps), (0, 5))


class ChooseSoundTest(unittest.TestCase):
    def test_nearest_wins(self) -> None:
        plans = [
            AlertPlan(EDGE_ID, "B-R5", 5, SIGHTING, "r"),
            AlertPlan(NEAR_ID, "I60-9Q", 2, SIGHTING, "r"),
            AlertPlan(HOME_ID, "JZV-F4", 0, SIGHTING, "r"),
        ]
        self.assertEqual(choose_sound(plans).system_id, HOME_ID)

    def test_none_when_empty(self) -> None:
        self.assertIsNone(choose_sound([]))


class AlertRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.database, self.conn = make_db(self.base)
        self.addCleanup(self.database.close)
        self.conn.execute(
            "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
            "original_text, received_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("k1", "NEO Intel", "Killer", RECENT, "texto", NOW.isoformat()),
        )
        self.event_id = int(
            self.conn.execute("SELECT event_id FROM chat_events").fetchone()["event_id"]
        )

    def test_record_and_duplicate(self) -> None:
        plan = AlertPlan(NEAR_ID, "I60-9Q", 2, SIGHTING, "motivo")
        alert_id = record_alert(self.conn, self.event_id, plan)
        self.assertIsNotNone(alert_id)
        self.assertTrue(alert_exists(self.conn, self.event_id, NEAR_ID))
        self.assertEqual(count_alerts(self.conn), 1)

        # mesma chave (evento, sistema): nunca duplica
        again = record_alert(self.conn, self.event_id, plan)
        self.assertIsNone(again)
        self.assertEqual(count_alerts(self.conn), 1)

    def test_same_system_in_two_events_creates_two_rows(self) -> None:
        self.conn.execute(
            "INSERT INTO chat_events (dedup_key, channel, author, eve_time, "
            "original_text, received_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("k2", "NEO Intel", "Dari", RECENT, "outro", NOW.isoformat()),
        )
        second = int(
            self.conn.execute(
                "SELECT event_id FROM chat_events WHERE dedup_key = 'k2'"
            ).fetchone()["event_id"]
        )
        plan = AlertPlan(NEAR_ID, "I60-9Q", 2, SIGHTING, "motivo")
        record_alert(self.conn, self.event_id, plan)
        record_alert(self.conn, second, plan)
        self.assertEqual(count_alerts(self.conn), 2)
        self.assertEqual(len(alerts_for_event(self.conn, self.event_id)), 1)

    def test_list_joins_system_and_event(self) -> None:
        plan = AlertPlan(NEAR_ID, "I60-9Q", 2, SIGHTING, "motivo")
        record_alert(self.conn, self.event_id, plan)
        rows = list_alerts(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["system_name"], "I60-9Q")
        self.assertEqual(rows[0]["author"], "Killer")
        self.assertEqual(rows[0]["distance"], 2)


class ProcessorAlertsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Chatlogs"
        self.folder.mkdir()
        self.database, self.conn = make_db(self.base)
        self.addCleanup(self.database.close)
        self.player = NullSoundPlayer()
        self.pulsed: list[int] = []

    def make_processor(self, **kwargs):
        params = dict(
            policy=policy(),
            player=self.player,
            on_pulse=self.pulsed.append,
            now=lambda: NOW,
        )
        params.update(kwargs)
        return IntelProcessor(self.conn, **params)

    def poll(self) -> list:
        watcher = ChatlogWatcher(
            folder=self.folder, conn=self.conn, app_started_at=APP_START
        )
        return watcher.poll_once()

    def run_round(self, processor=None):
        return process_lines(processor or self.make_processor(), self.poll())

    # ------------------------------------------------------------------ #

    def test_in_range_event_alerts_once(self) -> None:
        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 13:02:00 ] Killer > I60-9Q +2"])
        results = self.run_round()
        self.assertEqual(len(results), 1)
        self.assertEqual(count_alerts(self.conn), 1)
        self.assertEqual(self.player.play_count, 1)
        self.assertEqual(self.pulsed, [NEAR_ID])
        alert = list_alerts(self.conn)[0]
        self.assertEqual(alert["distance"], 2)
        self.assertEqual(alert["system_id"], NEAR_ID)

    def test_multi_system_event_sounds_once_for_nearest(self) -> None:
        chatlog(
            self.folder,
            "Intel_Neo_Psykolic_20261126100000.txt",
            ["[ 2026.11.26 13:02:00 ] Killer > JZV-F4 e I60-9Q +2"],
        )
        self.run_round()
        self.assertEqual(count_alerts(self.conn), 1)
        self.assertEqual(self.player.play_count, 1)
        alert = list_alerts(self.conn)[0]
        self.assertEqual(alert["system_id"], HOME_ID)  # o mais próximo
        self.assertEqual(alert["distance"], 0)
        # pulso em todos os sistemas citados, não só no do som
        self.assertEqual(sorted(self.pulsed), sorted([HOME_ID, NEAR_ID]))

    def test_out_of_range_event_records_but_never_alerts(self) -> None:
        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 13:02:00 ] Killer > 7RM-N0 +2"])
        results = self.run_round()
        self.assertEqual(len(results), 1)
        self.assertEqual(count_alerts(self.conn), 0)
        self.assertEqual(self.player.play_count, 0)
        # fora da faixa continua elegível para histórico e mapa regional
        self.assertIsNotNone(results[0].event_id)

    def test_question_and_clear_do_not_alert(self) -> None:
        chatlog(
            self.folder,
            "Intel_Neo_Psykolic_20261126100000.txt",
            [
                "[ 2026.11.26 13:02:00 ] Asdrubous > I60-9Q clear?",
                "[ 2026.11.26 13:03:00 ] Dari > I60-9Q clr",
            ],
        )
        self.run_round()
        self.assertEqual(count_alerts(self.conn), 0)
        self.assertEqual(self.player.play_count, 0)

    def test_direction_alerts(self) -> None:
        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 13:02:00 ] Killer > JZV-F4 -> I60-9Q"])
        self.run_round()
        self.assertEqual(count_alerts(self.conn), 1)
        self.assertEqual(self.player.play_count, 1)

    def test_ambiguous_event_is_silent(self) -> None:
        # dois sistemas JZV-* ; token "JZV-F" bate com os dois
        self.conn.execute(
            "INSERT INTO systems (system_id, name, region_id, x, y, security, sde_version) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (9100, "JZV-F6", 10000001, 9.0, 0.0, -0.1, "test"),
        )
        self.conn.commit()
        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 13:02:00 ] Killer > JZV-F +2"])
        results = self.run_round()
        self.assertEqual(len(results), 1)  # evidência mantida
        self.assertEqual(count_alerts(self.conn), 0)
        self.assertEqual(self.player.play_count, 0)

    def test_expired_event_does_not_alert(self) -> None:
        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 11:00:00 ] Killer > I60-9Q +2"])
        self.run_round()
        self.assertEqual(count_alerts(self.conn), 0)
        self.assertEqual(self.player.play_count, 0)

    @unittest.skipUnless(hasattr(time, "tzset"), "sem time.tzset")
    def test_unlocked_backlog_does_not_alert_old_event(self) -> None:
        """Arquivo destravado: evento antigo entra no banco, mas não soa.

        Relógio local em UTC-3: o evento é 10 min atrás no relógio local (dentro
        da validade de 30 min) e 3 h 10 atrás em hora EVE (vencido). O relógio
        padrão do processador é congelado num único instante — sem injetar
        `now` — pelo caminho real do relógio: quem comparar com a hora local
        tocaria o som; a hora EVE não.
        """
        previous = os.environ.get("TZ")
        os.environ["TZ"] = "America/Sao_Paulo"
        time.tzset()

        def restore() -> None:
            if previous is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = previous
            time.tzset()

        self.addCleanup(restore)

        # 13:30 em hora EVE = 10:30 no relógio local (UTC-3); 10:20 no texto do
        # chat é EVE, então o relógio local ingênuo o vê com 10 min.
        eve_now = NOW
        local_now = (
            eve_now.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        )
        self.assertEqual(local_now, eve_now - timedelta(hours=3))   # TZ valeu
        occurred = eve_now - timedelta(hours=3, minutes=10)

        class FrozenDateTime(datetime):
            """`datetime.now` congelado: EVE (UTC) com fuso, local sem fuso."""

            @classmethod
            def now(cls, tz=None):
                instant = eve_now.replace(tzinfo=timezone.utc)
                if tz is None:
                    return instant.astimezone().replace(tzinfo=None)
                return instant.astimezone(tz)

        chatlog(
            self.folder,
            "Intel_Neo_Psykolic_20261126100000.txt",
            [f"[ {occurred:%Y.%m.%d %H:%M:%S} ] Killer > I60-9Q +2"],
        )
        occurrence = mention(NEAR_ID, name="I60-9Q", occurrence=occurred.isoformat())
        # A premissa do teste: no relógio local o report ainda vale; em EVE
        # já venceu (validade padrão de 30 min).
        self.assertEqual(
            len(plan_alerts([occurrence], DISTANCES, policy(), now=local_now)), 1
        )
        self.assertEqual(plan_alerts([occurrence], DISTANCES, policy(), now=eve_now), [])

        # Caminho padrão: sem `now=` injetado, só o relógio do processador.
        processor = IntelProcessor(
            self.conn, policy=policy(), player=self.player, on_pulse=self.pulsed.append
        )
        locked = {"rounds": 2}

        def consume(line) -> None:
            if "I60-9Q" in line.text and locked["rounds"]:
                locked["rounds"] -= 1
                raise OSError("arquivo travado")
            processor.process_line(line)

        watcher = ChatlogWatcher(
            folder=self.folder, conn=self.conn, app_started_at=APP_START,
            on_line=consume, isolate_errors=True,
        )
        with mock.patch.object(processor_module, "datetime", FrozenDateTime):
            for _ in range(3):
                watcher.poll_once()

        self.assertEqual(count_events(self.conn), 1)   # a intel não se perdeu
        self.assertEqual(count_alerts(self.conn), 0)   # mas o som não toca
        self.assertEqual(self.player.play_count, 0)
        self.assertEqual(self.pulsed, [NEAR_ID])       # mapa continua vendo o report

    def test_seven_accounts_one_sound(self) -> None:
        line = "[ 2026.11.26 13:02:00 ] Killer > I60-9Q +2"
        for index in range(1, 8):
            chatlog(
                self.folder,
                f"Intel_Neo_Conta{index}_2026112610{index:02d}00.txt",
                [line],
                listener=f"Conta{index}",
            )
        results = self.run_round()
        self.assertEqual(len(results), 7)
        self.assertEqual(count_alerts(self.conn), 1)
        self.assertEqual(self.player.play_count, 1)

    def test_reprocessing_same_line_does_not_alert_again(self) -> None:
        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 13:02:00 ] Killer > I60-9Q +2"])
        lines = self.poll()
        processor = self.make_processor()
        process_lines(processor, lines)
        process_lines(processor, lines)  # releitura da mesma linha
        self.assertEqual(count_alerts(self.conn), 1)
        self.assertEqual(self.player.play_count, 1)

    def test_restart_stays_silent(self) -> None:
        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 13:02:00 ] Killer > I60-9Q +2"])
        self.run_round()
        processor = self.make_processor()
        second = process_lines(processor, self.poll())
        self.assertEqual(second, [])
        self.assertEqual(count_alerts(self.conn), 1)
        self.assertEqual(self.player.play_count, 1)

    def test_without_policy_nothing_alerts(self) -> None:
        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 13:02:00 ] Killer > I60-9Q +2"])
        self.run_round(IntelProcessor(self.conn))
        self.assertEqual(count_alerts(self.conn), 0)
        self.assertEqual(self.player.play_count, 0)

    def test_player_failure_does_not_break_pipeline(self) -> None:
        class Boom:
            def play(self, path=None):
                raise RuntimeError("áudio indisponível")

        chatlog(self.folder, "Intel_Neo_Psykolic_20261126100000.txt",
                ["[ 2026.11.26 13:02:00 ] Killer > I60-9Q +2"])
        results = self.run_round(self.make_processor(player=Boom()))
        self.assertEqual(len(results), 1)
        self.assertEqual(count_alerts(self.conn), 1)  # alerta gravado
        self.assertEqual(self.player.play_count, 0)  # som não contado


class SystemStateTest(unittest.TestCase):
    def test_clear_ends_sighting_and_keeps_history(self) -> None:
        states = system_states(
            [
                {"system_id": 1, "class": SIGHTING, "occurrence_at": RECENT},
                {"system_id": 1, "class": QUESTION, "occurrence_at": "2026-11-26T13:05:00"},
                {"system_id": 1, "class": CLEAR, "occurrence_at": "2026-11-26T13:10:00"},
            ],
            now=NOW,
        )
        state = states[1]
        self.assertFalse(state.active)
        self.assertTrue(state.is_cleared)
        self.assertEqual(state.last_sighting_at.isoformat(), RECENT)
        self.assertEqual(state.cleared_at.isoformat(), "2026-11-26T13:10:00")

    def test_sighting_after_clear_reactivates(self) -> None:
        states = system_states(
            [
                {"system_id": 1, "class": CLEAR, "occurrence_at": "2026-11-26T12:00:00"},
                {"system_id": 1, "class": SIGHTING, "occurrence_at": RECENT},
            ],
            now=NOW,
        )
        self.assertTrue(states[1].active)

    def test_out_of_order_reports_use_occurrence_time(self) -> None:
        states = system_states(
            [
                {"system_id": 1, "class": SIGHTING, "occurrence_at": RECENT},
                {"system_id": 1, "class": CLEAR, "occurrence_at": "2026-11-26T12:00:00"},
            ],
            now=NOW,
        )
        # clear anterior ao avistamento não o encerra
        self.assertTrue(states[1].active)

    def test_expired_sighting_is_not_recent(self) -> None:
        states = system_states(
            [{"system_id": 1, "class": SIGHTING, "occurrence_at": OLD}],
            expiry_minutes=30,
            now=NOW,
        )
        self.assertFalse(states[1].active)
        self.assertFalse(states[1].is_cleared)


if __name__ == "__main__":
    unittest.main()
