"""CLI do pipeline de intel: --process-logs (com e sem --dry-run)."""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.app import EXIT_NOT_FOUND, EXIT_OK, main
from eve_intel.ui.feed_model import (
    feed_rows,
    last_event_id,
    source_statuses,
    systems_to_pulse,
)
from tests.chatlog_factories import build_chatlog
from tests.factories import make_sde_dir


def intel_lines() -> list[str]:
    """Linhas datadas de agora+1min: eventos 'recentes' para o som, seja a hora
    em que o teste rodar (horário fixo viraria bom-relógio com a expiração)."""
    when = (datetime.now(timezone.utc) + timedelta(minutes=1)).strftime("%Y.%m.%d %H:%M:%S")
    return [
        f"[ {when} ] Killer > Home-One +3 neuts",
        f"[ {when} ] Asdrubous > Home-One clear?",
        f"[ {when} ] Dari > Home-One clr",
        f"[ {when} ] Alguem > oi pessoal",
    ]


FUTURE_SESSION = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y.%m.%d %H:%M:%S")


def future_header() -> list[str]:
    return [
        "\t-------------------------------------------------------------",
        "\tChannel ID:      'intel.neo'",
        "\tChannel Name:    'NEO Intel'",
        "\tListener:        Psykolic",
        f"\tSession started: {FUTURE_SESSION}",
        "\t-------------------------------------------------------------",
    ]


def run_cli(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


def events_in(db_file: Path) -> list[sqlite3.Row]:
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("SELECT * FROM chat_events").fetchall()
    finally:
        conn.close()


def offsets_in(db_file: Path) -> dict[str, int]:
    conn = sqlite3.connect(str(db_file))
    try:
        return {path: offset for path, offset in conn.execute("SELECT path, offset FROM log_files")}
    finally:
        conn.close()


class ProcessLogsCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

        self._env = os.environ.get("EVE_INTEL_HOME")
        os.environ["EVE_INTEL_HOME"] = str(self.base / "dados")
        self.addCleanup(self._restore_env)

        self.sde = make_sde_dir(self.base)
        self.folder = self.base / "Chatlogs"
        self.folder.mkdir()
        build_chatlog(
            self.folder / "Intel_Neo_Psykolic_20261204100000.txt",
            lines=intel_lines(),
            header=future_header(),
        )
        self.db_file = self.base / "dados" / "intel.db"

    def _restore_env(self) -> None:
        if self._env is None:
            os.environ.pop("EVE_INTEL_HOME", None)
        else:
            os.environ["EVE_INTEL_HOME"] = self._env

    def _import_sde(self) -> None:
        code, _out, _err = run_cli("--import-sde", str(self.sde))
        self.assertEqual(code, EXIT_OK)

    def test_process_logs_records_events(self) -> None:
        self._import_sde()
        code, out, _err = run_cli("--process-logs", str(self.folder))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("[NOVO]", out)
        self.assertIn("eventos: 3 novos", out)
        self.assertIn("Home-One", out)

        events = events_in(self.db_file)
        self.assertEqual(len(events), 3)
        classes = {event["author"]: event["interpretation"] for event in events}
        self.assertIn("sighting", classes["Killer"])
        self.assertIn("question", classes["Asdrubous"])
        self.assertIn("clear", classes["Dari"])

    def test_second_run_does_not_duplicate(self) -> None:
        self._import_sde()
        run_cli("--process-logs", str(self.folder))
        code, out, _err = run_cli("--process-logs", str(self.folder))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("linhas: 0 vistas", out)
        self.assertEqual(len(events_in(self.db_file)), 3)

    def test_dry_run_writes_nothing(self) -> None:
        self._import_sde()
        code, out, _err = run_cli("--process-logs", str(self.folder), "--dry-run")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("dry-run: nada gravado", out)
        self.assertIn("[NOVO]", out)  # a análise funciona
        self.assertEqual(events_in(self.db_file), [])
        # offsets não avançaram: a rodada real depois ainda vê as linhas
        self.assertEqual(set(offsets_in(self.db_file).values()), {0})

    def test_unknown_folder_fails(self) -> None:
        code, _out, err = run_cli("--process-logs", str(self.base / "nao-existe"))
        self.assertEqual(code, EXIT_NOT_FOUND)
        self.assertIn("erro", err)

    def test_process_logs_without_sde_warns(self) -> None:
        code, out, err = run_cli("--process-logs", str(self.folder))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("SDE nao importado", err)
        self.assertEqual(events_in(self.db_file), [])


class FeedAfterPipelineTest(unittest.TestCase):
    """Integração 2D: pipeline real (CLI) → o que a janela lê do banco."""

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

        self._env = os.environ.get("EVE_INTEL_HOME")
        os.environ["EVE_INTEL_HOME"] = str(self.base / "dados")
        self.addCleanup(self._restore_env)

        self.sde = make_sde_dir(self.base)
        self.folder = self.base / "Chatlogs"
        self.folder.mkdir()
        build_chatlog(
            self.folder / "Intel_Neo_Psykolic_20261204100000.txt",
            lines=intel_lines(),
            header=future_header(),
        )
        self.db_file = self.base / "dados" / "intel.db"

    def _restore_env(self) -> None:
        if self._env is None:
            os.environ.pop("EVE_INTEL_HOME", None)
        else:
            os.environ["EVE_INTEL_HOME"] = self._env

    def _read_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_file))
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        return conn

    def test_feed_reads_what_the_pipeline_wrote(self) -> None:
        self.assertEqual(run_cli("--import-sde", str(self.sde))[0], EXIT_OK)
        self.assertEqual(run_cli("--set-home", "Home-One")[0], EXIT_OK)
        code, _out, _err = run_cli("--process-logs", str(self.folder))
        self.assertEqual(code, EXIT_OK)

        conn = self._read_conn()
        seen = last_event_id(conn)
        rows = feed_rows(conn, now=datetime.now())
        authors = {row.author for row in rows}
        # 4 linhas: 3 com token (sighting/pergunta/clear) + "oi pessoal" sem token
        self.assertEqual(authors, {"Killer", "Asdrubous", "Dari"})

        killer = next(r for r in rows if r.author == "Killer")
        self.assertEqual(killer.systems, "Home-One")
        self.assertEqual(killer.classes, "sighting")
        self.assertEqual(killer.primary_system_id, 101)
        # o som em si não é afirmado aqui: ele depende do relógio real contra a
        # hora da linha (expiração), e o relógio deste box é instável. As
        # fronteiras do alerta (faixa, ambíguo, expiração, um por evento) estão
        # cobertas em test_intel_alerts.py com relógio injetado.

        # pulso: só avistamento novo depois do cursor; pergunta/clear nunca
        self.assertEqual(systems_to_pulse(conn, seen), {})
        self.assertEqual(systems_to_pulse(conn, 0), {killer.event_id: [101]})

        # status das fontes para a barra da janela
        statuses = {s.name: s for s in source_statuses(conn)}
        self.assertEqual(statuses["SDE"].state, "ok")
        self.assertIn("sighting 1", statuses["Eventos"].detail)
        self.assertTrue(statuses["Eventos"].last_ok)  # última hora vista


if __name__ == "__main__":
    unittest.main()
