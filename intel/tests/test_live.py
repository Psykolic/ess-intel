"""Pipeline ao vivo: watcher contínuo, rodadas (sem Qt), thread e janela."""

from __future__ import annotations

import importlib.util
import os
import sqlite3
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.intel.live import (
    STATE_NO_FOLDER,
    STATE_NO_SDE,
    STATE_OK,
    LivePipeline,
    LiveRound,
)
from eve_intel.intel.vocabulary import Vocabulary
from eve_intel.logs.watcher import ChatlogWatcher
from eve_intel.sde import import_sde
from eve_intel.sde.service import recompute_distances_for_prefs
from tests.chatlog_factories import build_chatlog
from tests.factories import make_sde_dir

HAS_QT = importlib.util.find_spec("PySide6") is not None
OLD_SESSION = "2026.11.26 13:00:00"
ESS_ROOT = Path(__file__).resolve().parents[2] / "ess"


def ess_parse_bridge():
    """`parse_bridge` do ESS no monorepo: a rodada tem de ser legível por ele."""
    if str(ESS_ROOT) not in sys.path:
        sys.path.insert(0, str(ESS_ROOT))
    from evetimer.services.intel_bridge import parse_bridge

    return parse_bridge


def header(session: str, channel: str = "NEO Intel", listener: str = "Psykolic") -> list[str]:
    return [
        "\t-------------------------------------------------------------",
        f"\tChannel ID:      '{channel.lower()}'",
        f"\tChannel Name:    '{channel}'",
        f"\tListener:        {listener}",
        f"\tSession started: {session}",
        "\t-------------------------------------------------------------",
    ]


def eve_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def eve_now() -> str:
    return eve_utc().strftime("%Y.%m.%d %H:%M:%S")


def append(path: Path, text: str, author: str = "Killer") -> None:
    line = f"[ {eve_now()} ] {author} > {text}\n"
    with open(path, "ab") as handle:
        handle.write(line.encode("utf-16-le"))


class _LiveCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.db_path = base / "intel.db"
        database = Database(self.db_path)
        conn = database.connect()
        database.init_schema(conn)
        import_sde(conn, make_sde_dir(base))
        self.prefs = Preferences(home_system="Home-One", channels=[])
        recompute_distances_for_prefs(conn, self.prefs)
        database.close()
        self.logs = base / "logs"
        self.logs.mkdir()
        # a ponte de alertas também é isolada: nada de escrever no diretório real
        self._home = mock.patch.dict(os.environ, {"EVE_INTEL_HOME": str(base / "home")})
        self._home.start()
        self.addCleanup(self._home.stop)

    def pipeline(self, **options) -> LivePipeline:
        options.setdefault("started_at", eve_utc() - timedelta(minutes=5))
        pipeline = LivePipeline(
            self.db_path, self.prefs,
            folder_resolver=lambda: self.logs,
            vocabulary_loader=lambda _prefs: Vocabulary.from_dict(
                {"systems": {"dois": "Dois", "tres": "Tres"}, "aliases": {}}),
            **options,
        )
        self.addCleanup(pipeline.close)
        return pipeline

    def rows(self, sql: str) -> list[tuple]:
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()


class LivePipelineTest(_LiveCase):
    def test_existing_file_starts_at_end_then_appended_line_alerts(self) -> None:
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION),
                             lines=["[ 2026.11.26 13:01:00 ] Velho > Home-One +9 neuts"])
        pipeline = self.pipeline()
        first = pipeline.poll()
        self.assertEqual((first.state, first.files, first.lines), (STATE_OK, 1, 0))  # histórico não
        append(path, "Dois +3 neuts")
        second = pipeline.poll()
        self.assertEqual(second.events_new, 1)
        self.assertEqual(len(second.alerts), 1)
        self.assertEqual(second.alerts[0][1].system_name, "Dois")
        self.assertEqual(self.rows("SELECT distance FROM alerts"), [(1,)])
        self.assertEqual(pipeline.poll().lines, 0)                  # nada relido

    def test_client_that_logs_in_later_is_read_from_header(self) -> None:
        pipeline = self.pipeline()
        self.assertEqual(pipeline.poll().files, 0)
        session = eve_now()                                         # depois do início
        build_chatlog(self.logs / "NEO Intel_20261204200000.txt", header=header(session),
                      lines=[f"[ {eve_now()} ] Killer > Tres +2"])
        os.utime(self.logs, None)
        result = pipeline.poll()
        self.assertEqual(result.files, 1)
        self.assertEqual(result.events_new, 1)

    def test_quiet_file_that_wakes_up_keeps_its_line(self) -> None:
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION))
        old = time.time() - 3 * 86400
        os.utime(path, (old, old))                                  # fora da janela ativa
        pipeline = self.pipeline(rescan_seconds=0)
        self.assertEqual(pipeline.poll().files, 0)
        append(path, "Home-One +1")                                 # acordou
        result = pipeline.poll()
        self.assertEqual(result.files, 1)
        self.assertEqual(result.events_new, 1)

    @unittest.skipUnless(hasattr(time, "tzset"), "sem time.tzset")
    def test_session_from_an_hour_ago_is_history_even_at_utc_minus_3(self) -> None:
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
        hour_ago = (eve_utc() - timedelta(hours=1)).strftime("%Y.%m.%d %H:%M:%S")
        build_chatlog(self.logs / "NEO Intel_20261204190000.txt", header=header(hour_ago),
                      lines=[f"[ {hour_ago} ] Killer > Home-One +5"])
        pipeline = LivePipeline(self.db_path, self.prefs, folder_resolver=lambda: self.logs,
                                vocabulary_loader=lambda _p: Vocabulary.defaults())
        self.addCleanup(pipeline.close)
        self.assertEqual(pipeline.poll().lines, 0)   # sessão anterior ao app: começa no fim

    def test_round_carries_the_bridge_dict_with_the_alert(self) -> None:
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION))
        pipeline = self.pipeline()
        self.assertEqual(pipeline.poll().bridge["alerts"], [])   # 1ª montagem
        append(path, "Dois +3 neuts")
        result = pipeline.poll()
        self.assertEqual(len(result.alerts), 1)
        self.assertEqual(result.bridge["schema"], 1)
        self.assertEqual([a["system"] for a in result.bridge["alerts"]], ["Dois"])

        state, alerts, home = ess_parse_bridge()(
            result.bridge, now=datetime.now(timezone.utc))
        self.assertEqual(state, "ok")
        self.assertEqual(home, "Home-One")
        self.assertEqual([a["system"] for a in alerts], ["Dois"])
        self.assertEqual(alerts[0]["jumps"], 1)

    def test_write_bridge_file_false_keeps_dict_and_writes_no_file(self) -> None:
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION))
        pipeline = self.pipeline(write_bridge_file=False)
        bridge_file = Path(os.environ["EVE_INTEL_HOME"]) / "ess-bridge.json"
        pipeline.poll()
        self.assertFalse(bridge_file.exists())
        append(path, "Dois +3 neuts")
        result = pipeline.poll()
        self.assertEqual(len(result.alerts), 1)
        self.assertEqual([a["system"] for a in result.bridge["alerts"]], ["Dois"])
        self.assertFalse(bridge_file.exists())

    def test_write_failure_keeps_the_dict_in_memory(self) -> None:
        pipeline = self.pipeline()
        with mock.patch("eve_intel.intel.live.write_bridge",
                        side_effect=OSError("disco cheio")):
            result = pipeline.poll()
        self.assertIsNotNone(result.bridge)
        self.assertEqual(result.bridge["schema"], 1)

    def test_round_reports_timings_ignored_messages_and_unknown_tokens(self) -> None:
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION))
        pipeline = self.pipeline()
        pipeline.poll()
        before = time.time()
        append(path, "Dois +3 neuts")
        append(path, "pucrp +3 neuts no gate")                     # sem token de sistema
        append(path, "Q9-ZZZ +2")                                   # forma X-Y desconhecida
        result = pipeline.poll()
        self.assertEqual(len(result.timings), 1)
        timing = result.timings[0]
        self.assertEqual(Path(timing.path).name, path.name)
        self.assertAlmostEqual(timing.written_at, path.stat().st_mtime, places=3)
        self.assertGreaterEqual(timing.read_at, before)
        self.assertEqual(len(result.ignored), 2)
        self.assertIn("pucrp +3 neuts no gate", result.ignored[0])
        self.assertEqual([t.upper() for t in result.unresolved_tokens], ["Q9-ZZZ"])
        self.assertEqual(pipeline.poll().ignored, [])               # por rodada
        pipeline.configure(self.prefs)                              # vocabulário novo zera
        self.assertEqual(pipeline.poll().unresolved_tokens, [])

    def test_problematic_line_is_skipped_and_reported_in_state(self) -> None:
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION))
        pipeline = self.pipeline()
        pipeline.poll()                                             # baseline
        with open(path, "ab") as handle:
            # quantidade gigante: o SQLite recusa o INTEGER da menção
            handle.write(
                ("[ 2026.11.26 13:02:00 ] Killer > Dois +" + "9" * 40 + "\n")
                .encode("utf-16-le")
            )
        append(path, "Home-One +1")

        rounds = [pipeline.poll() for _ in range(3)]                # 3ª pula
        self.assertEqual(rounds[-1].events_new, 1)                  # linha boa
        self.assertEqual(rounds[-1].lines_skipped, 1)

        after = pipeline.poll()
        self.assertEqual(after.lines_skipped, 1)
        self.assertEqual(after.state, STATE_OK)
        self.assertIn("1 linha(s) pulada(s)", after.status_text)

    def test_missing_folder_is_a_state_and_recovers(self) -> None:
        self.logs.rmdir()
        pipeline = self.pipeline()
        result = pipeline.poll()
        self.assertEqual(result.state, STATE_NO_FOLDER)
        self.assertIn("configure em Canais", result.status_text)
        self.logs.mkdir()
        self.assertEqual(pipeline.poll().state, STATE_OK)

    def test_configure_changes_policy(self) -> None:
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION))
        pipeline = self.pipeline()
        pipeline.poll()
        narrower = Preferences(home_system="Home-One", channels=[], max_jumps=0)
        pipeline.configure(narrower)
        append(path, "Dois +3")
        result = pipeline.poll()
        self.assertEqual((result.events_new, result.alerts), (1, []))   # 1 jump > máximo 0

    def test_watch_folder_files_and_channels_are_logged_once_per_change(self) -> None:
        build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                      header=header(OLD_SESSION))
        pipeline = self.pipeline(rescan_seconds=0, write_bridge_file=False)
        with self.assertLogs("eve_intel.intel.live", level="INFO") as captured:
            pipeline.poll()
            pipeline.poll()                     # nada mudou: sem linha nova
            first = [r.getMessage() for r in captured.records
                     if "ao vivo: pasta" in r.getMessage()]
            self.assertEqual(len(first), 1)
            self.assertIn("NEO Intel_20261126130000.txt", first[0])
            self.assertIn("NEO Intel", first[0])

            build_chatlog(self.logs / "Outro Canal_20261126130100.txt",
                          header=header(OLD_SESSION, channel="Outro Canal"))
            os.utime(self.logs, None)
            pipeline.poll()

        changes = [r.getMessage() for r in captured.records
                   if "ao vivo: pasta" in r.getMessage()]
        self.assertEqual(len(changes), 2)
        self.assertIn("Outro Canal_20261126130100.txt", changes[-1])
        self.assertIn("Outro Canal", changes[-1])

    def test_five_minute_summary_counts_first_round_and_waits_300s(self) -> None:
        # Sessão iniciada depois do app: o watcher lê desde o cabeçalho, então
        # a linha já existe na primeira rodada (não é histórico).
        session = (eve_utc() - timedelta(minutes=1)).strftime("%Y.%m.%d %H:%M:%S")
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(session), lines=[])
        append(path, "Dois +3 neuts")
        now = [100.0]
        pipeline = self.pipeline(clock=lambda: now[0], write_bridge_file=False)

        def summaries(captured):
            return [r.getMessage() for r in captured.records
                    if "resumo de 5 min" in r.getMessage()]

        with self.assertLogs("eve_intel.intel.live", level="INFO") as captured:
            pipeline.poll()               # lê a linha; ainda não há resumo
            self.assertEqual(summaries(captured), [])
            now[0] += 299
            pipeline.poll()
            self.assertEqual(summaries(captured), [])   # antes de 300 s: nada
            now[0] += 2
            result = pipeline.poll()

        emitted = summaries(captured)
        self.assertEqual(len(emitted), 1)
        # A linha da primeira rodada entra no primeiro resumo (baseline antes
        # da leitura), e o resumo não carrega o conteúdo do chat.
        self.assertRegex(emitted[0], r"[1-9]\d* linha\(s\) lida\(s\)")
        self.assertIn("1 mensagem(ns)", emitted[0])
        self.assertNotIn("Dois +3", emitted[0])
        self.assertIsNotNone(result.last_line_at)

    def test_five_minute_summary_survives_a_prefs_change_at_299s(self) -> None:
        # Trocar prefs no fim da janela recria o processor (contadores em
        # zero), mas não pode reiniciar os 5 min nem perder as linhas já lidas.
        # Sessão antiga: a 1ª rodada começa no fim do arquivo (sem o cabeçalho),
        # então a contagem de linhas do resumo é exata.
        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION), lines=[])
        now = [100.0]
        pipeline = self.pipeline(clock=lambda: now[0], write_bridge_file=False)

        def summaries(captured):
            return [r.getMessage() for r in captured.records
                    if "resumo de 5 min" in r.getMessage()]

        with self.assertLogs("eve_intel.intel.live", level="INFO") as captured:
            pipeline.poll()                       # 100 s: abre a janela
            self.assertEqual(summaries(captured), [])
            append(path, "Dois +3 neuts")         # linha antes da troca
            pipeline.poll()                       # 1 linha lida
            now[0] += 299                         # 399 s: troca de prefs
            pipeline.configure(
                Preferences(home_system="Home-One", channels=[], max_jumps=5)
            )
            pipeline.poll()                       # processor recriado
            self.assertEqual(summaries(captured), [])
            append(path, "Tres +2")               # linha depois da troca
            now[0] += 1                           # 400 s = 300 s de janela
            pipeline.poll()

        emitted = summaries(captured)
        self.assertEqual(len(emitted), 1)
        # Exatamente 1 linha antes + 1 depois da troca: o acumulado não zera.
        self.assertIn("— 2 linha(s) lida(s), 2 mensagem(ns)", emitted[0])


class LiveRoundStateTest(unittest.TestCase):
    """Linhas puladas aparecem também sem SDE, no estado e no rodapé curto."""

    def test_no_sde_status_reports_skipped_lines(self) -> None:
        round_ = LiveRound(state=STATE_NO_SDE, lines_skipped=2)
        self.assertIn("2 linha(s) pulada(s)", round_.status_text)
        self.assertIn("SDE", round_.status_text)

    def test_no_sde_short_text_reports_skipped_lines(self) -> None:
        round_ = LiveRound(state=STATE_NO_SDE, lines_skipped=2)
        self.assertEqual(round_.short_state_text, "ao vivo: sem SDE · 2 pulada(s)")

    def test_zero_skipped_keeps_the_plain_short_text(self) -> None:
        self.assertEqual(
            LiveRound(state=STATE_NO_SDE).short_state_text, "ao vivo: sem SDE"
        )


class LiveWithoutSdeTest(unittest.TestCase):
    def test_round_reports_the_missing_sde_instead_of_looking_healthy(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        database = Database(base / "intel.db")
        try:
            conn = database.connect()
            database.init_schema(conn)
        finally:
            # Fecha mesmo se a preparação falhar: no Windows o
            # TemporaryDirectory recusa apagar um intel.db aberto (WinError 32).
            database.close()
        prefs = Preferences(home_system="Home-One", channels=[])
        logs = base / "logs"
        logs.mkdir()
        build_chatlog(logs / "NEO Intel_20261126130000.txt",
                      header=header(OLD_SESSION))
        home = mock.patch.dict(os.environ, {"EVE_INTEL_HOME": str(base / "home")})
        home.start()
        self.addCleanup(home.stop)
        pipeline = LivePipeline(base / "intel.db", prefs, folder_resolver=lambda: logs,
                                vocabulary_loader=lambda _p: Vocabulary.defaults(),
                                write_bridge_file=False)
        self.addCleanup(pipeline.close)

        result = pipeline.poll()

        self.assertEqual(result.state, STATE_NO_SDE)
        self.assertIn("SDE", result.status_text)
        self.assertEqual(result.short_state_text, "ao vivo: sem SDE")


class ContinuousWatcherTest(_LiveCase):
    def watcher(self, conn, on_line) -> ChatlogWatcher:
        return ChatlogWatcher(
            folder=self.logs, conn=conn, app_started_at=eve_utc(),
            on_line=on_line, active_within=timedelta(hours=24),
            auto_discover=False, isolate_errors=True,
        )

    def test_unchanged_offsets_are_not_rewritten_and_failure_is_isolated(self) -> None:
        a = build_chatlog(self.logs / "A_20261126130000.txt", header=header(OLD_SESSION))
        b = build_chatlog(self.logs / "B_20261126130000.txt", header=header(OLD_SESSION))
        database = Database(self.db_path)
        conn = database.connect()
        self.addCleanup(database.close)

        seen: list[str] = []
        failures = {"left": 1}

        def on_line(line) -> None:
            if line.path == a and failures["left"]:
                failures["left"] -= 1
                raise sqlite3.OperationalError("database is locked")
            seen.append(line.text)

        errors: list[str] = []
        watcher = self.watcher(conn, on_line)
        watcher.on_error = lambda path, exc: errors.append(str(exc))
        watcher.discover()

        with mock.patch("eve_intel.logs.watcher.mark_offset") as marked:
            watcher.poll_once()
            self.assertEqual(marked.call_count, 0)                  # nada mudou

        append(a, "linha A")
        append(b, "linha B")
        watcher.poll_once()
        self.assertEqual(errors, ["database is locked"])
        self.assertTrue(any("linha B" in text for text in seen))     # B não esperou A
        watcher.poll_once()                                         # A relida
        self.assertTrue(any("linha A" in text for text in seen))


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class LiveThreadTest(_LiveCase):
    def setUp(self) -> None:
        super().setUp()
        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

    def wait_until(self, condition, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._app.processEvents()
            if condition():
                return True
            time.sleep(0.02)
        return False

    def test_thread_writes_alert_and_stops_cleanly(self) -> None:
        from eve_intel.ui.live_worker import LiveController

        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION))
        rounds: list = []
        controller = LiveController(lambda: self.pipeline(), interval_ms=50)
        controller.round_done.connect(rounds.append)
        controller.start()
        self.addCleanup(controller.stop)
        self.assertTrue(self.wait_until(lambda: rounds))
        append(path, "Dois +3 neuts")
        self.assertTrue(self.wait_until(lambda: any(r.alerts for r in rounds)))
        self.assertEqual(len(self.rows("SELECT * FROM alerts")), 1)
        self.assertTrue(controller.stop())
        self.assertTrue(controller.is_finished())

    def test_window_plays_once_and_lights_the_strip(self) -> None:
        from eve_intel.ui.main_window import MainWindow

        class FakePlayer:
            def __init__(self) -> None:
                self.played: list[str | None] = []

            def play(self, path: str | None = None) -> None:
                self.played.append(path)

        path = build_chatlog(self.logs / "NEO Intel_20261126130000.txt",
                             header=header(OLD_SESSION))
        with mock.patch.dict("os.environ", {"EVE_INTEL_HOME": str(self.logs.parent / "home")}):
            window = MainWindow(prefs=self.prefs, db_path=self.db_path, live=True,
                                live_folder_resolver=lambda: self.logs)
            player = FakePlayer()
            window._player = player
            try:
                self.assertTrue(self.wait_until(lambda: "ao vivo: seguindo 1 arquivo" in
                                                window.sde_status.text()))
                append(path, "Home-One +3 neuts")
                self.assertTrue(self.wait_until(
                    lambda: getattr(window, "_radar", None) is not None
                    and window._radar.isVisible()))
                # o radar pode aparecer um instante antes do som: espera o som,
                # e continua exigindo exatamente um
                self.assertTrue(self.wait_until(lambda: player.played))
                self.assertEqual(player.played, [None])             # um som
                self.assertEqual(window._radar.frame.latest.system_name, "Home-One")
                append(path, "Q9-ZZZ +2")                           # token desconhecido
                self.assertTrue(self.wait_until(lambda: window._unresolved_tokens))
                window._refresh_feed()
                status = window.sde_status.text()
                self.assertIn("latência p95", status)
                self.assertIn("Vocabulário: 1 token(s) não resolvido(s)", status)
                logs = self.logs.parent / "home" / "logs"
                self.assertTrue((logs / "latencia.csv").exists())
            finally:
                window.close()
            self.assertIsNone(window._live)


if __name__ == "__main__":
    unittest.main()
