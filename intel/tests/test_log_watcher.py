"""ChatlogWatcher: políticas de offset, retomada, sessão nova, truncamento."""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from eve_intel.db import Database
from eve_intel.db.repositories.events import count_events, list_events
from eve_intel.db.repositories.logfiles import (
    channels_in_use,
    confirmed_offset,
    get_log_file,
    list_active,
)
from eve_intel.intel import IntelProcessor
from eve_intel.logs import watcher as watcher_module
from eve_intel.logs.models import ChatLine
from eve_intel.logs.watcher import LINE_SKIP_AFTER_FAILURES, ChatlogWatcher
from tests.chatlog_factories import build_chatlog

APP_START = datetime(2026, 11, 26, 12, 0, 0)


def make_watcher(
    base: Path,
    folder: Path,
    started_at: datetime = APP_START,
) -> tuple[Database, sqlite3.Connection, ChatlogWatcher, list[ChatLine]]:
    database = Database(base / "intel.db")
    conn = database.connect()
    database.init_schema(conn)
    folder.mkdir(parents=True, exist_ok=True)
    seen: list[ChatLine] = []
    watcher = ChatlogWatcher(
        folder=folder,
        conn=conn,
        app_started_at=started_at,
        on_line=seen.append,
    )
    return database, conn, watcher, seen


class FirstRunTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Chatlogs"

    # ------------------------------------------------------------------ #

    def test_first_run_starts_at_end_of_existing_files(self) -> None:
        build_chatlog(self.folder / "Intel_Neo_Psykolic_20261126100000.txt")
        # app iniciado DEPOIS da sessão (14:00 > 13:00) → arquivo é histórico
        database, conn, watcher, seen = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 14, 0, 0)
        )

        metas = watcher.discover()
        self.addCleanup(database.close)

        self.assertEqual(len(metas), 1)
        self.assertEqual(metas[0].channel, "NEO Intel")
        self.assertEqual(metas[0].listener, "Psykolic")
        self.assertFalse(seen), "histórico não deve vazar na primeira execução"

        offset = confirmed_offset(conn, self.folder / "Intel_Neo_Psykolic_20261126100000.txt")
        size = (self.folder / "Intel_Neo_Psykolic_20261126100000.txt").stat().st_size
        self.assertEqual(offset, size)

    def test_new_file_during_run_reads_from_head(self) -> None:
        # sessão começada DEPOIS do app: ler desde o cabeçalho
        build_chatlog(
            self.folder / "Intel_Neo_Psykolic_20261126130000.txt",
            header=[
                "\t-------------------------------------------------------------",
                "\tChannel ID:      'intel.neo'",
                "\tChannel Name:    'NEO Intel'",
                "\tListener:        Psykolic",
                "\tSession started: 2026.11.26 13:00:00",
                "\t-------------------------------------------------------------",
            ],
        )
        database, conn, watcher, seen = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 12, 0, 0)
        )
        lines = watcher.poll_once()
        database.close()

        self.assertTrue(any(line.header is not None for line in lines))
        self.assertTrue(any("JZV-F4" in line.text for line in lines))

    def test_old_file_created_before_app_start_is_tail_only(self) -> None:
        # sessão anterior ao app: nada de linhas na primeira rodada
        build_chatlog(self.folder / "antigo_20261126100000.txt")
        database, conn, watcher, seen = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 20, 0, 0)
        )
        lines = watcher.poll_once()
        database.close()
        self.assertEqual(lines, [])


class RestartTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Chatlogs"

    def test_restart_resumes_without_duplicating_lines(self) -> None:
        path = build_chatlog(self.folder / "Intel_Neo_Psykolic_20261126100000.txt")

        # app começou ANTES da sessão (11:00 < 13:00): lê do cabeçalho
        database, conn, watcher, seen = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 11, 0, 0)
        )
        first = watcher.poll_once()
        offset_after_first = confirmed_offset(conn, path)
        database.close()

        self.assertTrue(first)  # sessão posterior ao início do app → do cabeçalho

        # "reinicia": novo watcher do mesmo banco, mesma pasta
        database2 = Database(self.base / "intel.db")
        conn2 = database2.connect()
        seen2: list[ChatLine] = []
        watcher2 = ChatlogWatcher(
            folder=self.folder, conn=conn2, app_started_at=datetime(2026, 11, 26, 14, 0, 0),
            on_line=seen2.append,
        )
        second = watcher2.poll_once()

        self.assertEqual(second, [])  # nada relido
        self.assertEqual(confirmed_offset(conn2, path), offset_after_first)
        self.addCleanup(database2.close)

    def test_appended_lines_are_read_once(self) -> None:
        path = build_chatlog(self.folder / "Intel_Neo_Psykolic_20261126100000.txt")
        database, conn, watcher, seen = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 11, 0, 0)
        )
        watcher.poll_once()
        before = len(seen)

        with open(path, "ab") as handle:
            handle.write(
                "[ 2026.11.26 13:10:00 ] Psykolic > JZV-F4 +5 neuts".encode("utf-16-le")
                + b"\n\x00"
            )

        lines = watcher.poll_once()
        self.assertEqual(
            [line.text for line in lines],
            ["[ 2026.11.26 13:10:00 ] Psykolic > JZV-F4 +5 neuts"],
        )
        self.assertEqual(len(seen), before + 1)  # exatamente uma linha nova

        # rodada seguinte: nada novo
        self.assertEqual(watcher.poll_once(), [])

        # offset persistido cobre toda a linha
        self.assertEqual(confirmed_offset(conn, path), path.stat().st_size)
        self.addCleanup(database.close)

    def test_line_and_offset_are_consistent_after_processing(self) -> None:
        path = build_chatlog(self.folder / "x_20261126100000.txt")
        database, conn, watcher, _ = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 13, 5, 0)
        )
        lines = watcher.poll_once()
        self.addCleanup(database.close)

        for line in lines:
            text_bytes = line.text.encode(self._encoding_of(path))
            # byte_end >= byte_start + tamanho codificado (pode incluir \n)
            self.assertGreaterEqual(line.byte_end - line.byte_start, len(text_bytes) - 2)

    def _encoding_of(self, path: Path) -> str:
        return "utf-16-le"


class MultiAccountTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Chatlogs"

    def test_shared_folder_sees_multiple_accounts(self) -> None:
        build_chatlog(self.folder / "Intel_Neo_Psykolic_20261126100000.txt")
        dari_header = [
            "\t-------------------------------------------------------------",
            "\tChannel ID:      'intel.neo'",
            "\tChannel Name:    'NEO Intel'",
            "\tListener:        Dari Ordadre",
            "\tSession started: 2026.11.26 13:00:00",
            "\t-------------------------------------------------------------",
        ]
        build_chatlog(
            self.folder / "Intel_Neo_Dari_20261126100100.txt", header=dari_header
        )
        database, conn, watcher, _ = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 13, 5, 0)
        )
        metas = watcher.discover()
        self.addCleanup(database.close)

        listeners = {m.listener for m in metas}
        self.assertEqual(listeners, {"Psykolic", "Dari Ordadre"})
        channels = channels_in_use(conn)
        self.assertEqual(channels.get("NEO Intel"), 2)
        self.assertEqual(len(list_active(conn)), 2)

    def test_missing_file_is_deactivated(self) -> None:
        path = build_chatlog(self.folder / "some_20261126100000.txt")
        database, conn, watcher, _ = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 13, 5, 0)
        )
        watcher.poll_once()
        self.assertTrue(get_log_file(conn, path)["active"])

        path.unlink()
        watcher.discover()

        row = get_log_file(conn, path)
        self.assertEqual(row["active"], 0)
        database.close()


class ErrorHandlingTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Chatlogs"

    def test_read_error_is_counted_not_raised(self) -> None:
        folder = self.base / "vazio"
        folder.mkdir(parents=True)
        database, conn, watcher, _ = make_watcher(self.base, folder)

        # remove o arquivo depois que o tailer foi criado
        path = build_chatlog(folder / "some_20261126100000.txt")
        watcher.discover()
        path.unlink()

        lines = watcher.poll_once()  # não deve levantar
        self.assertEqual(lines, [])
        self.assertEqual(watcher.stats.errors, 1)
        database.close()

    def test_consumer_failure_does_not_advance_offset(self) -> None:
        path = build_chatlog(self.folder / "x_20261126100000.txt")
        self.base.joinpath("Chatlogs").mkdir(parents=True, exist_ok=True)

        database = Database(self.base / "intel.db")
        conn = database.connect()
        database.init_schema(conn)

        def boom(line: ChatLine) -> None:
            raise RuntimeError("banco indisponível")

        watcher = ChatlogWatcher(
            folder=self.folder,
            conn=conn,
            app_started_at=datetime(2026, 11, 26, 11, 0, 0),
            on_line=boom,
        )
        with self.assertRaises(RuntimeError):
            watcher.poll_once()

        self.assertEqual(confirmed_offset(conn, path), 0)  # linha será relida
        database.close()

    def test_forget_deactivates_and_drops_tailer(self) -> None:
        path = build_chatlog(self.folder / "y_20261126100000.txt")
        database, conn, watcher, _ = make_watcher(
            self.base, self.folder, started_at=datetime(2026, 11, 26, 13, 5, 0)
        )
        watcher.discover()
        watcher.forget(path)

        self.assertEqual(watcher.active_paths(), [])
        self.assertEqual(get_log_file(conn, path)["active"], 0)
        database.close()


if __name__ == "__main__":
    unittest.main()


def _header(listener: str, channel_id: str = "intel.neo", name: str = "NEO Intel") -> list[str]:
    return [
        "\t-------------------------------------------------------------",
        f"\tChannel ID:      '{channel_id}'",
        f"\tChannel Name:    '{name}'",
        f"\tListener:        {listener}",
        "\tSession started: 2026.11.26 13:00:00",
        "\t-------------------------------------------------------------",
    ]


def _append(path: Path, text: str) -> None:
    with open(path, "ab") as handle:
        handle.write(text.encode("utf-16-le") + b"\n\x00")


class OnePerChannelTest(unittest.TestCase):
    """Decisão do dono (05/12/2026): um único log por canal, mesmo com vários
    personagens no mesmo canal."""

    def setUp(self) -> None:
        import os
        from datetime import timedelta

        self._os = os
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Chatlogs"
        self.now = 1_800_000_000.0
        self.psy = build_chatlog(self.folder / "NEO Intel_20261126100000_1.txt",
                                 header=_header("Psykolic"))
        self.dari = build_chatlog(self.folder / "NEO Intel_20261126100100_2.txt",
                                  header=_header("Dari Ordadre"))
        self.touch(self.psy, -10)
        self.touch(self.dari, -5)        # Dari escreveu por último
        self.database = Database(self.base / "intel.db")
        self.conn = self.database.connect()
        self.database.init_schema(self.conn)
        self.addCleanup(self.database.close)
        self.seen: list[ChatLine] = []
        self.watcher = ChatlogWatcher(
            folder=self.folder, conn=self.conn,
            app_started_at=datetime(2026, 11, 26, 14, 0, 0),
            on_line=self.seen.append, active_within=timedelta(hours=24),
            auto_discover=False, one_per_channel=True, clock=lambda: self.now,
        )

    def touch(self, path: Path, offset_s: float) -> None:
        moment = self.now + offset_s
        self._os.utime(path, (moment, moment))

    def test_two_characters_same_channel_follow_one_file(self) -> None:
        self.watcher.discover()
        self.assertEqual(self.watcher.active_paths(), [self.dari])

        _append(self.psy, "[ 2026.11.26 14:10:00 ] Spot > JZV-F4 +1")
        _append(self.dari, "[ 2026.11.26 14:10:00 ] Spot > JZV-F4 +1")
        self.touch(self.psy, 0)
        self.touch(self.dari, 0)
        lines = self.watcher.poll_once()
        self.assertEqual([line.path for line in lines], [self.dari])   # uma vez só

    def test_keeps_current_file_while_it_is_written(self) -> None:
        self.watcher.discover()
        self.touch(self.psy, 8)           # Psykolic 13 s à frente: não troca
        self.watcher.refresh()
        self.assertEqual(self.watcher.active_paths(), [self.dari])

    def test_switches_when_current_file_goes_quiet_without_losing_lines(self) -> None:
        # Dari (seguido) desloga; Psykolic recebe L1, há uma varredura dentro
        # da tolerância (não pode adiantar o ponto de retomada), chega L2 e
        # só então a troca acontece — na própria rodada, sem esperar o rescan.
        self.watcher.discover()
        self.assertEqual(self.watcher.active_paths(), [self.dari])
        _append(self.psy, "[ 2026.11.26 14:20:00 ] Spot > MGAM-4 +3")
        self.now += 10
        self.touch(self.psy, 0)
        self.watcher.refresh()            # 15 s de diferença: ainda segue Dari
        self.assertEqual(self.watcher.active_paths(), [self.dari])
        _append(self.psy, "[ 2026.11.26 14:21:00 ] Spot > VORM-W +1")
        self.now += 20
        self.touch(self.psy, 0)
        lines = self.watcher.poll_once()  # rodada comum detecta e troca
        self.assertEqual(self.watcher.active_paths(), [self.psy])
        self.assertEqual([line.text for line in lines], [
            "[ 2026.11.26 14:20:00 ] Spot > MGAM-4 +3",
            "[ 2026.11.26 14:21:00 ] Spot > VORM-W +1",
        ])

    def test_different_channels_each_keep_one_file(self) -> None:
        other = build_chatlog(self.folder / "Delve Intel_20261126100200_1.txt",
                              header=_header("Psykolic", "intel.delve", "Delve Intel"))
        self.touch(other, -1)
        self.watcher.discover()
        self.assertEqual(sorted(self.watcher.active_paths()), sorted([self.dari, other]))

    def test_only_configured_channels_are_tailed(self) -> None:
        local = build_chatlog(self.folder / "Local_20261126100300_1.txt",
                              header=_header("Psykolic", "local", "Local"))
        self.touch(local, -1)
        self.watcher.channels = frozenset({"NEO Intel"})
        self.watcher.discover()
        self.assertEqual(self.watcher.active_paths(), [self.dari])   # um único log


class LineSkipTest(unittest.TestCase):
    """Nenhuma linha pode travar um canal (determinística × transitória)."""

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Chatlogs"
        self.database = Database(self.base / "intel.db")
        self.conn = self.database.connect()
        # Fecha antes de o TemporaryDirectory apagar a pasta (Windows recusa
        # remover um intel.db aberto): registre antes de qualquer passo que
        # possa falhar, inclusive o init_schema.
        self.addCleanup(self.database.close)
        self.database.init_schema(self.conn)

    def make_watcher(self, on_line) -> ChatlogWatcher:
        return ChatlogWatcher(
            folder=self.folder, conn=self.conn,
            app_started_at=datetime(2026, 11, 26, 11, 0, 0),
            on_line=on_line, isolate_errors=True,
        )

    def test_deterministic_failure_skips_only_that_line(self) -> None:
        path = build_chatlog(
            self.folder / "x_20261126100000.txt",
            lines=[
                "[ 2026.11.26 13:02:00 ] Killer > RUIM +3",
                "[ 2026.11.26 13:03:00 ] Killer > boa um",
                "[ 2026.11.26 13:04:00 ] Killer > boa dois",
            ],
        )
        seen: list[str] = []
        bad_start: dict[str, int] = {}

        def consume(line: ChatLine) -> None:
            if "RUIM" in line.text:
                bad_start.setdefault("value", line.byte_start)
                raise RuntimeError("linha inválida")
            seen.append(line.text)

        watcher = self.make_watcher(consume)
        watcher.discover()
        with self.assertLogs("eve_intel.logs.watcher", level="WARNING") as captured:
            for _ in range(2):   # duas primeiras rodadas: nada é pulado
                watcher.poll_once()
                self.assertEqual(watcher.stats.lines_skipped, 0)
                self.assertEqual(confirmed_offset(self.conn, path), 0)
            watcher.poll_once()   # terceira rodada: pula só a linha ruim

        self.assertEqual(watcher.stats.lines_skipped, 1)
        self.assertTrue(any("boa um" in text for text in seen))
        self.assertTrue(any("boa dois" in text for text in seen))
        warnings = [record.getMessage() for record in captured.records]
        self.assertTrue(any(
            f"offset {bad_start['value']}" in message and "RuntimeError" in message
            for message in warnings
        ))
        self.assertFalse(any("RUIM" in message for message in warnings))

    def test_skipped_offset_survives_a_later_failure(self) -> None:
        """O avanço depois da linha pulada não é desfeito por falha seguinte."""
        path = build_chatlog(
            self.folder / "z_20261126100000.txt",
            lines=[
                "[ 2026.11.26 13:02:00 ] Killer > RUIM +3",
                "[ 2026.11.26 13:03:00 ] Killer > boa depois",
            ],
        )
        seen: list[str] = []
        bounds: dict[str, int] = {}
        later = {"failures": 1}

        def consume(line: ChatLine) -> None:
            if "RUIM" in line.text:
                bounds["end"] = line.byte_end
                raise RuntimeError("linha inválida")
            if "boa depois" in line.text and later["failures"]:
                later["failures"] -= 1
                raise RuntimeError("falha depois do pulo")
            seen.append(line.text)

        watcher = self.make_watcher(consume)
        watcher.discover()
        watcher.poll_once()
        watcher.poll_once()
        watcher.poll_once()   # pula RUIM e falha na linha seguinte

        self.assertEqual(watcher.stats.lines_skipped, 1)
        # offset confirmado logo depois da linha pulada, apesar da falha seguinte
        self.assertEqual(confirmed_offset(self.conn, path), bounds["end"])

        watcher.poll_once()   # só relê a linha que falhou
        self.assertIn("boa depois", " ".join(seen))
        self.assertEqual(confirmed_offset(self.conn, path), path.stat().st_size)

    def test_locked_database_is_never_skipped(self) -> None:
        path = build_chatlog(
            self.folder / "y_20261126100000.txt",
            lines=["[ 2026.11.26 13:02:00 ] Killer > presa +3"],
        )
        locked = {"on": True}
        seen: list[str] = []
        attempts = {"presa": 0}

        def consume(line: ChatLine) -> None:
            if "presa" in line.text:
                attempts["presa"] += 1
                if locked["on"]:
                    raise sqlite3.OperationalError("database is locked")
            seen.append(line.text)

        watcher = self.make_watcher(consume)
        watcher.discover()
        for _ in range(5):
            watcher.poll_once()

        self.assertEqual(watcher.stats.lines_skipped, 0)
        self.assertEqual(confirmed_offset(self.conn, path), 0)   # nada confirmado
        self.assertFalse(any("presa" in text for text in seen))
        # a MESMA linha foi tentada em cada rodada (não só entregue no fim)
        self.assertEqual(attempts["presa"], 5)

        locked["on"] = False
        watcher.poll_once()
        self.assertTrue(any("presa" in text for text in seen))
        self.assertEqual(attempts["presa"], 6)
        self.assertEqual(confirmed_offset(self.conn, path), path.stat().st_size)

    def test_locked_skip_does_not_lose_the_rest_of_the_batch(self) -> None:
        """mark_offset travado no pulo: nada avança e o lote é relido inteiro."""
        path = build_chatlog(
            self.folder / "w_20261126100000.txt",
            lines=[
                "[ 2026.11.26 13:02:00 ] Killer > RUIM +3",
                "[ 2026.11.26 13:03:00 ] Killer > boa um",
                "[ 2026.11.26 13:04:00 ] Killer > boa dois",
            ],
        )
        seen: list[str] = []
        bad_start: dict[str, int] = {}
        locked = {"on": True}

        def consume(line: ChatLine) -> None:
            if "RUIM" in line.text:
                bad_start.setdefault("value", line.byte_start)
                raise RuntimeError("linha inválida")
            seen.append(line.text)

        watcher = self.make_watcher(consume)
        watcher.discover()
        real_mark = watcher_module.mark_offset

        def flaky_mark(conn, target, offset) -> None:
            if locked["on"]:
                raise sqlite3.OperationalError("database is locked")
            real_mark(conn, target, offset)

        with mock.patch.object(watcher_module, "mark_offset", side_effect=flaky_mark):
            watcher.poll_once()
            watcher.poll_once()
            watcher.poll_once()   # terceira falha: tenta pular, gravação trava

            # offset, contador de pulos e linhas boas ficam como estavam
            # (o cabeçalho da sessão é reentregue a cada releitura)
            self.assertEqual(confirmed_offset(self.conn, path), 0)
            self.assertEqual(watcher.stats.lines_skipped, 0)
            self.assertEqual([text for text in seen if "boa" in text], [])
            # a contagem de falhas continua em 3 (a próxima rodada tenta de novo)
            self.assertEqual(
                watcher._failures[(path, bad_start["value"])],
                LINE_SKIP_AFTER_FAILURES,
            )

            locked["on"] = False
            watcher.poll_once()   # liberado: pula a ruim e entrega as demais

        self.assertEqual(watcher.stats.lines_skipped, 1)
        self.assertEqual(
            [text for text in seen if "boa" in text],
            [
                "[ 2026.11.26 13:03:00 ] Killer > boa um",
                "[ 2026.11.26 13:04:00 ] Killer > boa dois",
            ],
        )
        self.assertEqual(confirmed_offset(self.conn, path), path.stat().st_size)

        watcher.poll_once()   # nada é relido
        self.assertEqual(watcher.stats.lines_skipped, 1)
        self.assertEqual(len([text for text in seen if "boa" in text]), 2)

    def test_locked_skip_with_processor_keeps_each_good_line_once(self) -> None:
        """Trava na gravação do pulo com o processador real: liberado o banco,
        cada linha boa vira exatamente um evento (inclusive noutra rodada)."""
        self.conn.execute(
            "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, ?)",
            (10000001, "Regiao Alfa", "test"),
        )
        for index, (name, system_id) in enumerate(
            [("JZV-F4", 9001), ("I60-9Q", 9003)]
        ):
            self.conn.execute(
                "INSERT INTO systems "
                "(system_id, name, region_id, x, y, security, sde_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (system_id, name, 10000001, float(index), 0.0, -0.1, "test"),
            )
        self.conn.commit()

        path = build_chatlog(
            self.folder / "v_20261126100000.txt",
            lines=[
                # quantidade gigante estoura o INTEGER do SQLite (determinística)
                "[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +" + "9" * 40,
                "[ 2026.11.26 13:03:00 ] Killer > JZV-F4 +1",
                "[ 2026.11.26 13:04:00 ] Dari > I60-9Q +1",
            ],
        )
        processor = IntelProcessor(self.conn)
        bad_start: dict[str, int] = {}

        def consume(line: ChatLine) -> None:
            if "JZV-F4" in line.text and line.text.count("9") >= 40:
                bad_start.setdefault("value", line.byte_start)
            processor.process_line(line)

        watcher = self.make_watcher(consume)
        watcher.discover()
        real_mark = watcher_module.mark_offset
        locked = {"on": True}

        def flaky_mark(conn, target, offset) -> None:
            if locked["on"]:
                raise sqlite3.OperationalError("database is locked")
            real_mark(conn, target, offset)

        with mock.patch.object(watcher_module, "mark_offset", side_effect=flaky_mark):
            for _ in range(LINE_SKIP_AFTER_FAILURES):
                watcher.poll_once()   # terceira falha: tenta pular, gravação trava

            # durante o lock: offset, pulos e eventos não avançam; a contagem
            # de falhas fica em 3 e nenhuma exceção escapou de poll_once
            self.assertEqual(confirmed_offset(self.conn, path), 0)
            self.assertEqual(watcher.stats.lines_skipped, 0)
            self.assertEqual(count_events(self.conn), 0)
            self.assertEqual(
                watcher._failures[(path, bad_start["value"])],
                LINE_SKIP_AFTER_FAILURES,
            )

            locked["on"] = False
            watcher.poll_once()   # liberado: pula a ruim e processa as boas

        self.assertEqual(watcher.stats.lines_skipped, 1)
        self.assertEqual(
            sorted(event["original_text"] for event in list_events(self.conn)),
            ["I60-9Q +1", "JZV-F4 +1"],
        )
        self.assertEqual(confirmed_offset(self.conn, path), path.stat().st_size)

        watcher.poll_once()   # outra rodada: nenhum evento repetido, um só pulo
        self.assertEqual(watcher.stats.lines_skipped, 1)
        self.assertEqual(count_events(self.conn), 2)
