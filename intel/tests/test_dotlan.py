"""Fase 3B — RSS do DOTLAN (aceite da especificação, seção 5, etapa 2B).

A fixture `tests/fixtures/dotlan_feed_jzv-f4.xml` é o feed real de JZV-F4
capturado em 2026-12-04, cortado a um item por categoria — é o "item real"
do aceite: validar significado, associar a sistema/região, reproduzir duas
vezes sem duplicata.
"""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.db import Database
from eve_intel.db.migrations import SCHEMA_VERSION, columns_of, schema_version
from eve_intel.db.repositories.dotlan import (
    count_dotlan_events,
    feed_statuses,
    list_dotlan_events,
)
from eve_intel.dotlan import parse_feed
from eve_intel.dotlan.client import DotlanClient, DotlanHTTPError
from eve_intel.dotlan.importer import (
    KIND_NONE,
    KIND_REGION,
    KIND_SYSTEM,
    associate,
    check_feed,
    import_feed,
)
from eve_intel.dotlan.models import DotlanParseError, kind_of, parse_pubdate

FIXTURE = Path(__file__).parent / "fixtures" / "dotlan_feed_jzv-f4.xml"
JZV_ID = 30000325
VALE_ID = 10000003
CONST_88G = 20000046


def fixture_body() -> bytes:
    return FIXTURE.read_bytes()


def new_db(base: Path) -> tuple[Database, sqlite3.Connection]:
    database = Database(base / "intel.db")
    conn = database.connect()
    database.init_schema(conn)
    return database, conn


def insert_vale(conn: sqlite3.Connection, *, system_name: str = "JZV-F4",
                region_name: str = "Vale of the Silent", with_system: bool = True) -> None:
    with conn:
        conn.execute(
            "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, 'test')",
            (VALE_ID, region_name),
        )
        if with_system:
            conn.execute(
                "INSERT INTO systems (system_id, name, region_id, x, y, security, "
                "sde_version) VALUES (?, ?, ?, 0, 0, -0.3, 'test')",
                (JZV_ID, system_name, VALE_ID),
            )


class _DbCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.database, self.conn = new_db(self.base)
        self.addCleanup(self.database.close)


# ---------------------------------------------------------------------- #


class ParseTest(unittest.TestCase):
    def test_real_feed_items(self) -> None:
        feed = parse_feed(fixture_body())
        self.assertEqual(feed.title, "DOTLAN EveMaps Live Ticker - JZV-F4")
        self.assertEqual(len(feed.items), 8)
        self.assertEqual(feed.skipped, 0)
        first = feed.items[0]
        self.assertEqual(first.source_id, "10024568")
        self.assertEqual(first.link, "http://evemaps.dotlan.net/ticker/10024568")
        self.assertEqual(first.category, "Sovereignty: Upgrade")
        self.assertEqual(first.published_at, "2026-04-24T12:28:47+00:00")
        self.assertIn("upgraded (4 -> 5)", first.title)
        self.assertIn("<item>", first.raw_xml)

    def test_refs_by_type(self) -> None:
        items = {item.source_id: item for item in parse_feed(fixture_body()).items}
        sov = items["10024568"]
        self.assertEqual([(r.item_id, r.name) for r in sov.refs_of(5)], [(JZV_ID, "JZV-F4")])
        self.assertEqual([(r.item_id, r.name) for r in sov.refs_of(3)],
                         [(VALE_ID, "Vale of the Silent")])
        incursion = items["9509748"]
        self.assertEqual(incursion.refs_of(5), [])
        self.assertEqual([r.item_id for r in incursion.refs_of(4)], [CONST_88G])
        transfer = items["9828837"]
        # corporações (2) e aliança (16159) aparecem, mas não são sistema/região
        self.assertEqual(len(transfer.refs_of(2)), 2)
        self.assertEqual(len(transfer.refs_of(5)), 1)

    def test_kind(self) -> None:
        self.assertEqual(kind_of("Sovereignty: Lost"), "soberania")
        self.assertEqual(kind_of("Incursions: Boss"), "incursão")
        self.assertEqual(kind_of("Outra coisa"), "outro")

    def test_pubdate(self) -> None:
        self.assertEqual(parse_pubdate("Fri, 24 Apr 2026 15:28:47 +0300"),
                         "2026-04-24T12:28:47+00:00")
        self.assertIsNone(parse_pubdate("ontem"))
        self.assertIsNone(parse_pubdate(None))

    def test_bad_item_is_skipped_bad_feed_raises(self) -> None:
        body = (
            "<rss><channel><title>t</title>"
            "<item><title>sem data</title><link>http://x/ticker/1</link></item>"
            "<item><title>ok</title><link>http://x/ticker/2</link>"
            "<pubDate>Fri, 24 Apr 2026 12:28:47 +0000</pubDate></item>"
            "</channel></rss>"
        )
        feed = parse_feed(body)
        self.assertEqual(feed.skipped, 1)
        self.assertEqual([i.source_id for i in feed.items], ["2"])
        with self.assertRaises(DotlanParseError):
            parse_feed(b"<html>erro 502</html")
        with self.assertRaises(DotlanParseError):
            parse_feed(b"<rss></rss>")


class AssociateTest(_DbCase):
    def items(self):
        return {item.source_id: item for item in parse_feed(fixture_body()).items}

    def test_with_sde(self) -> None:
        insert_vale(self.conn)
        items = self.items()
        sov = associate(self.conn, items["10024568"])
        self.assertEqual((sov.kind, sov.system_id, sov.region_id),
                         (KIND_SYSTEM, JZV_ID, VALE_ID))
        incursion = associate(self.conn, items["9509748"])
        self.assertEqual((incursion.kind, incursion.system_id, incursion.region_id),
                         (KIND_REGION, None, VALE_ID))
        self.assertEqual(incursion.constellation_id, CONST_88G)

    def test_without_sde_is_not_reliable(self) -> None:
        for item in self.items().values():
            assoc = associate(self.conn, item)
            self.assertEqual(assoc.kind, KIND_NONE)
            self.assertIsNone(assoc.system_id)
            self.assertIsNone(assoc.region_id)
            self.assertIn("fora do SDE local", assoc.reason)

    def test_name_mismatch_never_guesses(self) -> None:
        insert_vale(self.conn, system_name="OUTRO-1")
        assoc = associate(self.conn, self.items()["10024568"])
        self.assertEqual(assoc.kind, KIND_NONE)
        self.assertIn("≠ SDE", assoc.reason)

    def test_system_missing_falls_back_to_region(self) -> None:
        insert_vale(self.conn, with_system=False)
        assoc = associate(self.conn, self.items()["10024568"])
        self.assertEqual((assoc.kind, assoc.region_id), (KIND_REGION, VALE_ID))


class ImportTest(_DbCase):
    def test_check_writes_nothing(self) -> None:
        insert_vale(self.conn)
        report = check_feed(self.conn, "JZV-F4", body=fixture_body())
        self.assertIsNone(report.error)
        self.assertTrue(report.title_matches)
        self.assertEqual((len(report.entries), report.linked), (8, 8))
        self.assertFalse(report.written)
        self.assertEqual(count_dotlan_events(self.conn), 0)
        self.assertEqual(feed_statuses(self.conn), [])

    def test_import_twice_without_duplicates(self) -> None:
        insert_vale(self.conn)
        first = import_feed(self.conn, "JZV-F4", body=fixture_body())
        second = import_feed(self.conn, "JZV-F4", body=fixture_body())
        self.assertEqual((first.new, first.duplicates), (8, 0))
        self.assertEqual((second.new, second.duplicates), (0, 8))
        self.assertEqual(count_dotlan_events(self.conn), 8)
        row = self.conn.execute(
            "SELECT * FROM dotlan_events WHERE source_id = '10024568'"
        ).fetchone()
        self.assertEqual(row["system_id"], JZV_ID)
        self.assertEqual(row["association"], KIND_SYSTEM)
        self.assertEqual(row["category"], "Sovereignty: Upgrade")
        self.assertEqual(row["feed_key"], "JZV-F4")
        self.assertEqual(row["published_at"], "2026-04-24T12:28:47+00:00")
        self.assertTrue(row["received_at"])
        status = feed_statuses(self.conn)[0]
        self.assertEqual((status["items_seen"], status["items_linked"]), (8, 8))
        self.assertIsNone(status["last_error"])

    def test_reimport_after_sde_promotes_association(self) -> None:
        first = import_feed(self.conn, "JZV-F4", body=fixture_body())
        self.assertEqual((first.new, first.linked), (8, 0))
        insert_vale(self.conn)
        second = import_feed(self.conn, "JZV-F4", body=fixture_body())
        self.assertEqual((second.new, second.promoted), (0, 8))
        linked = self.conn.execute(
            "SELECT COUNT(*) FROM dotlan_events WHERE association != 'nenhuma'"
        ).fetchone()[0]
        self.assertEqual(linked, 8)

    def test_failure_keeps_items_and_records_state(self) -> None:
        insert_vale(self.conn)
        import_feed(self.conn, "JZV-F4", body=fixture_body())

        def broken(url, headers):
            return 503, b"busy"

        report = import_feed(self.conn, "JZV-F4", client=DotlanClient(fetcher=broken))
        self.assertIn("RSS indisponível", report.error)
        self.assertEqual(count_dotlan_events(self.conn), 8)
        status = feed_statuses(self.conn)[0]
        self.assertIn("503", status["last_error"])
        self.assertIsNotNone(status["last_success"])

    def test_unreadable_feed_is_an_error(self) -> None:
        report = import_feed(self.conn, "JZV-F4", body=b"<html>oops")
        self.assertIn("RSS ilegível", report.error)
        self.assertEqual(count_dotlan_events(self.conn), 0)

    def test_dotlan_never_touches_presence(self) -> None:
        from eve_intel.ui.feed_model import feed_rows, systems_to_pulse

        insert_vale(self.conn)
        import_feed(self.conn, "JZV-F4", body=fixture_body())
        for table in ("chat_events", "mentions", "alerts", "kills"):
            count = self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            self.assertEqual(count, 0, table)
        self.assertEqual(systems_to_pulse(self.conn, 0), {})
        self.assertEqual(
            feed_rows(self.conn, limit=50, now=datetime.now(), expiry_minutes=30), []
        )

    def test_list_and_context(self) -> None:
        from eve_intel.ui.feed_model import dotlan_context

        insert_vale(self.conn)
        import_feed(self.conn, "JZV-F4", body=fixture_body())
        only_system = list_dotlan_events(self.conn, system_id=JZV_ID, limit=50)
        self.assertEqual(len(only_system), 4)   # 4 itens de soberania
        context = dotlan_context(self.conn, JZV_ID, VALE_ID, limit=50)
        self.assertEqual(len(context), 8)       # + 4 incursões (só região)
        self.assertEqual(context[0].published, "2026-04-24 12:28 UTC")
        self.assertEqual(context[0].scope, "sistema")
        scopes = {row.scope for row in context}
        self.assertIn("região Vale of the Silent", scopes)


class ClientTest(unittest.TestCase):
    def test_user_agent_url_and_cadence(self) -> None:
        calls: list[tuple[str, dict]] = []
        sleeps: list[float] = []
        # 1º pedido: marca 0.0; 2º: consulta em 0.5 (faltam 1.5 s), marca 0.5
        clock = iter([0.0, 0.5, 0.5])

        def fetcher(url, headers):
            calls.append((url, dict(headers)))
            return 200, b"<rss/>"

        client = DotlanClient(fetcher=fetcher, clock=lambda: next(clock),
                              sleep=sleeps.append, min_interval_s=2.0)
        client.fetch_feed("JZV-F4")
        client.fetch_feed("JZV-F4")
        self.assertEqual(calls[0][0], "https://evemaps.dotlan.net/feed/JZV-F4")
        self.assertIn("eve-intel", calls[0][1]["User-Agent"])
        self.assertEqual(sleeps, [1.5])

    def test_non_200_raises(self) -> None:
        client = DotlanClient(fetcher=lambda url, headers: (404, b""))
        with self.assertRaises(DotlanHTTPError):
            client.fetch_feed("NADA-1")


class StatusTest(_DbCase):
    def status(self, **kwargs):
        from eve_intel.ui.feed_model import dotlan_status

        return dotlan_status(self.conn, **kwargs)

    def test_four_states(self) -> None:
        self.assertEqual(self.status().state, "ausente")
        self.assertIn("desabilitado", self.status().detail)
        self.assertIn("nenhuma consulta", self.status(auto_import=True).detail)

        import_feed(self.conn, "JZV-F4", body=fixture_body())      # sem SDE
        self.assertEqual(self.status().state, "atencao")
        self.assertIn("sem associação confiável", self.status().detail)

        insert_vale(self.conn)
        import_feed(self.conn, "JZV-F4", body=fixture_body())
        ok = self.status()
        self.assertEqual(ok.state, "ok")
        self.assertIsNotNone(ok.last_ok)

        import_feed(self.conn, "JZV-F4",
                    client=DotlanClient(fetcher=lambda url, headers: (500, b"")))
        failed = self.status()
        self.assertEqual(failed.state, "erro")
        self.assertEqual(failed.last_ok, ok.last_ok)

    def test_listed_in_source_statuses(self) -> None:
        from eve_intel.ui.feed_model import source_statuses

        names = [status.name for status in source_statuses(self.conn)]
        self.assertIn("DOTLAN", names)


class MigrationTest(unittest.TestCase):
    OLD_DOTLAN = """
        CREATE TABLE dotlan_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL, system_id INTEGER, region_id INTEGER,
            title TEXT NOT NULL, link TEXT NOT NULL, published_at TEXT NOT NULL,
            received_at TEXT NOT NULL, raw_xml TEXT, UNIQUE (source_id));
        CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO schema_meta VALUES ('schema_version', '2');
        INSERT INTO dotlan_events (source_id, title, link, published_at, received_at)
            VALUES ('1', 'antigo', 'http://x/ticker/1', '2026-01-01', '2026-01-01');
    """

    def test_old_database_gains_columns(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "intel.db"
            raw = sqlite3.connect(path)
            raw.executescript(self.OLD_DOTLAN)
            raw.close()

            database = Database(path)
            conn = database.connect()
            database.init_schema(conn)
            try:
                columns = columns_of(conn, "dotlan_events")
                for name in ("category", "constellation_id", "association", "feed_key"):
                    self.assertIn(name, columns)
                self.assertEqual(schema_version(conn), SCHEMA_VERSION)
                self.assertEqual(count_dotlan_events(conn), 1)   # dado preservado
                database.init_schema(conn)                       # idempotente
                self.assertEqual(schema_version(conn), SCHEMA_VERSION)
            finally:
                database.close()

    def test_fresh_database_is_current(self) -> None:
        with TemporaryDirectory() as tmp:
            database, conn = new_db(Path(tmp))
            try:
                self.assertEqual(schema_version(conn), SCHEMA_VERSION)
                self.assertIn("dotlan_feeds", {
                    row[0] for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'")
                })
            finally:
                database.close()


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name) / "home"
        previous = os.environ.get("EVE_INTEL_HOME")
        os.environ["EVE_INTEL_HOME"] = str(self.home)

        def restore() -> None:
            if previous is None:
                os.environ.pop("EVE_INTEL_HOME", None)
            else:
                os.environ["EVE_INTEL_HOME"] = previous

        self.addCleanup(restore)
        database = Database(self.home / "intel.db")
        conn = database.connect()
        database.init_schema(conn)
        insert_vale(conn)
        database.close()

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        from eve_intel.app import main

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def count(self) -> int:
        conn = sqlite3.connect(self.home / "intel.db")
        try:
            return conn.execute("SELECT COUNT(*) FROM dotlan_events").fetchone()[0]
        finally:
            conn.close()

    def test_check_then_import_twice_then_list(self) -> None:
        from eve_intel.app import EXIT_OK

        code, out, _ = self.run_cli("--dotlan-check", "--dotlan-file", str(FIXTURE))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("feed JZV-F4", out)                  # home das prefs
        self.assertIn("8 associado(s)", out)
        self.assertIn("nada gravado", out)
        self.assertEqual(self.count(), 0)

        code, out, _ = self.run_cli("--dotlan-import", "JZV-F4", "--dotlan-file", str(FIXTURE))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("8 novo(s), 0 duplicado(s)", out)
        code, out, _ = self.run_cli("--dotlan-import", "JZV-F4", "--dotlan-file", str(FIXTURE))
        self.assertIn("0 novo(s), 8 duplicado(s)", out)
        self.assertEqual(self.count(), 8)

        code, out, _ = self.run_cli("--dotlan", "JZV-F4")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("http://evemaps.dotlan.net/ticker/10024568", out)
        self.assertIn("Vale of the Silent", out)

    def test_missing_file(self) -> None:
        from eve_intel.app import EXIT_NOT_FOUND

        code, _, err = self.run_cli("--dotlan-check", "--dotlan-file", "/nao/existe.xml")
        self.assertEqual(code, EXIT_NOT_FOUND)
        self.assertIn("nao encontrado", err)


FIXTURE_PUCRP = Path(__file__).parent / "fixtures" / "dotlan_feed_p-ucrp.xml"
PUCRP_ID = 30003674
TENAL_ID = 10000045


class PucrpReferenceTest(_DbCase):
    """Referência do usuário: P-UCRP (Tenal), feed real de 2026-12-04."""

    def setUp(self) -> None:
        super().setUp()
        with self.conn:
            self.conn.execute(
                "INSERT INTO regions (region_id, name, sde_version) VALUES (?, 'Tenal', 'test')",
                (TENAL_ID,),
            )
            self.conn.execute(
                "INSERT INTO systems (system_id, name, region_id, x, y, security, "
                "sde_version) VALUES (?, 'P-UCRP', ?, 0, 0, -0.2, 'test')",
                (PUCRP_ID, TENAL_ID),
            )

    def test_parse_and_associate(self) -> None:
        report = check_feed(self.conn, "P-UCRP", body=FIXTURE_PUCRP.read_bytes())
        self.assertIsNone(report.error)
        self.assertTrue(report.title_matches)
        self.assertEqual(len(report.entries), 4)
        for item, assoc in report.entries:
            self.assertTrue(item.category.startswith("Sovereignty: "))
            self.assertEqual((assoc.kind, assoc.system_id, assoc.region_id),
                             (KIND_SYSTEM, PUCRP_ID, TENAL_ID), item.title)
        newest = report.entries[0][0]
        self.assertEqual(newest.source_id, "10441625")
        self.assertEqual(newest.category, "Sovereignty: Transfer")
        self.assertEqual(newest.published_at, "2026-09-04T22:59:44+00:00")

    def test_import_twice_and_wrong_feed_title(self) -> None:
        body = FIXTURE_PUCRP.read_bytes()
        self.assertEqual(import_feed(self.conn, "P-UCRP", body=body).new, 4)
        again = import_feed(self.conn, "P-UCRP", body=body)
        self.assertEqual((again.new, again.duplicates), (0, 4))
        # arquivo de outro sistema: o título denuncia (aviso na CLI)
        self.assertFalse(check_feed(self.conn, "JZV-F4", body=body).title_matches)


class SdeInteractionTest(_DbCase):
    """Importar DOTLAN antes do SDE não pode travar o `--import-sde`."""

    def test_unlinked_items_do_not_block_and_survive_sde_import(self) -> None:
        from eve_intel.sde import import_sde
        from tests.factories import make_sde_dir

        import_feed(self.conn, "P-UCRP", body=FIXTURE_PUCRP.read_bytes())  # sem SDE
        import_sde(self.conn, make_sde_dir(self.base))                      # não bloqueia
        self.assertEqual(count_dotlan_events(self.conn), 4)                 # itens mantidos

    def test_linked_items_block_without_force_and_go_with_force(self) -> None:
        from eve_intel.db.repositories.sde import SdeImportBlocked
        from eve_intel.sde import import_sde
        from tests.factories import make_sde_dir

        insert_vale(self.conn)
        import_feed(self.conn, "JZV-F4", body=fixture_body())               # 8 associados
        import_feed(self.conn, "P-UCRP", body=FIXTURE_PUCRP.read_bytes())   # 4 sem associação
        with self.assertRaises(SdeImportBlocked) as caught:
            import_sde(self.conn, make_sde_dir(self.base))
        self.assertEqual(caught.exception.counts["dotlan_events"], 8)
        import_sde(self.conn, make_sde_dir(self.base), force=True)
        remaining = self.conn.execute(
            "SELECT COUNT(*), SUM(association = 'nenhuma') FROM dotlan_events"
        ).fetchone()
        self.assertEqual(tuple(remaining), (4, 4))


@unittest.skipUnless(
    __import__("importlib.util").util.find_spec("PySide6") is not None, "PySide6 ausente"
)
class DetailPanelTest(_DbCase):
    def test_panel_lists_context_with_source_link(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from eve_intel.ui.feed_model import dotlan_context
        from eve_intel.ui.system_detail import SystemDetailPanel

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        insert_vale(self.conn)
        import_feed(self.conn, "JZV-F4", body=fixture_body())

        panel = SystemDetailPanel()
        panel.show_dotlan(dotlan_context(self.conn, JZV_ID, VALE_ID))
        text = panel.dotlan_context.text()
        self.assertIn("2026-04-24 12:28 UTC", text)
        self.assertIn('href="http://evemaps.dotlan.net/ticker/10024568"', text)
        self.assertIn("-&gt; 5", text)            # título escapado no rich text
        panel.show_dotlan([])
        self.assertIn("--dotlan-import", panel.dotlan_context.text())
        panel.clear()
        self.assertEqual(panel.dotlan_context.text(), "—")


if __name__ == "__main__":
    unittest.main()
