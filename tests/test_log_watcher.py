"""ChatlogWatcher: políticas de offset, retomada, sessão nova, truncamento."""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.db import Database
from eve_intel.db.repositories.logfiles import (
    channels_in_use,
    confirmed_offset,
    get_log_file,
    list_active,
)
from eve_intel.logs.models import ChatLine
from eve_intel.logs.watcher import ChatlogWatcher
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
