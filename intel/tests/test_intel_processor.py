"""Processador de intel: identify → interpret → persist (fase 2B).

Aceite da especificação (seção 5, etapa 1B): mesma linha em sete arquivos,
pergunta/clear/ambiguidade/direção, linha parcial completada após reinício e
processamento único.
"""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.db import Database
from eve_intel.db.repositories import logfiles
from eve_intel.db.repositories.events import (
    count_events,
    list_events,
    mentions_by_class,
    mentions_of,
    observations_count,
    observations_of,
)
from eve_intel.intel import IntelProcessor
from eve_intel.intel.models import ResolvedMention
from eve_intel.intel.processor import _merge_mentions, process_lines
from eve_intel.intel.vocabulary import Vocabulary
from eve_intel.logs.models import ChatLine
from eve_intel.logs.watcher import ChatlogWatcher
from tests.chatlog_factories import build_chatlog

APP_START = datetime(2026, 11, 26, 11, 0, 0)  # antes da sessão: lê do cabeçalho

SIGHTING = "sighting"
QUESTION = "question"
CLEAR = "clear"
DIRECTION = "direction"

# sistemas de teste (inseridos direto; topologia sintética em tests/factories.py)
TEST_SYSTEMS = [
    ("JZV-F4", 9001),
    ("JZV-F5", 9002),
    ("I60-9Q", 9003),
]


def insert_systems(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO regions (region_id, name, sde_version) VALUES (?, ?, ?)",
        (10000001, "Regiao Alfa", "test"),
    )
    for index, (name, system_id) in enumerate(TEST_SYSTEMS):
        conn.execute(
            "INSERT INTO systems (system_id, name, region_id, x, y, security, sde_version) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (system_id, name, 10000001, float(index), 0.0, -0.1, "test"),
        )
    conn.commit()


def header_for(listener: str, channel_name: str = "NEO Intel",
               channel_id: str = "intel.neo") -> list[str]:
    return [
        "\t-------------------------------------------------------------",
        f"\tChannel ID:      '{channel_id}'",
        f"\tChannel Name:    '{channel_name}'",
        f"\tListener:        {listener}",
        "\tSession started: 2026.11.26 13:00:00",
        "\t-------------------------------------------------------------",
    ]


SAMPLE_LINES = [
    "[ 2026.11.26 13:01:00 ] Asdrubous > JZV-F4 clear?",
    "[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +3 neuts",
    "[ 2026.11.26 13:03:00 ] Dari > I60-9Q clr",
    "[ 2026.11.26 13:04:00 ] Alguem > oi pessoal, bom dia",
]


class ProcessorFixtureTest(unittest.TestCase):
    """Base: banco com sistemas + chatlog + watcher, prontos para processar."""

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.folder = self.base / "Chatlogs"
        self.folder.mkdir(parents=True)
        self.database = Database(self.base / "intel.db")
        self.conn = self.database.connect()
        # Fecha antes de o TemporaryDirectory apagar a pasta (Windows recusa
        # remover um intel.db aberto): registre antes do init_schema.
        self.addCleanup(self.database.close)
        self.database.init_schema(self.conn)

    def write_log(
        self, name: str, lines: list[str] | None = None,
        header: list[str] | None = None,
    ) -> Path:
        return build_chatlog(
            self.folder / name, lines=lines, header=header or header_for("Psykolic")
        )

    def make_processor(
        self, *, vocabulary=None, channels=None, persist: bool = True
    ) -> IntelProcessor:
        return IntelProcessor(
            self.conn,
            vocabulary=vocabulary,
            channels=channels,
            persist=persist,
        )

    def poll(self) -> list[ChatLine]:
        watcher = ChatlogWatcher(
            folder=self.folder, conn=self.conn, app_started_at=APP_START
        )
        return watcher.poll_once()


class BasicPipelineTest(ProcessorFixtureTest):
    def setUp(self) -> None:
        super().setUp()
        insert_systems(self.conn)
        self.path = self.write_log("Intel_Neo_Psykolic_20261126100000.txt", SAMPLE_LINES)

    def test_events_observations_and_mentions_are_recorded(self) -> None:
        lines = self.poll()
        processor = self.make_processor()
        results = process_lines(processor, lines)

        # 3 mensagens com intel; ruído = linha "oi pessoal" + o cabeçalho de sessão
        self.assertEqual(len(results), 3)
        self.assertEqual(processor.stats.noise, 2)
        self.assertEqual(count_events(self.conn), 3)

        event = count_event_for(self.conn, "Killer", "JZV-F4 +3 neuts")
        self.assertIsNotNone(event)
        mentions = mentions_of(self.conn, event["event_id"])
        self.assertEqual(len(mentions), 1)
        mention = mentions[0]
        self.assertEqual(mention["class"], SIGHTING)
        self.assertEqual(mention["system_id"], 9001)
        self.assertEqual(mention["system_name"], "JZV-F4")
        self.assertEqual(mention["quantity"], 3)
        self.assertEqual(mention["ambiguous"], 0)
        self.assertEqual(mention["occurrence_at"], "2026-11-26T13:02:00")
        self.assertEqual(observations_count(self.conn, event["event_id"]), 1)

    def test_classes_question_clear_sighting(self) -> None:
        lines = self.poll()
        process_lines(self.make_processor(), lines)
        rows = {row["author"]: row for row in list_events(self.conn)}
        self.assertEqual(row_class(rows["Asdrubous"]), QUESTION)
        self.assertEqual(row_class(rows["Killer"]), SIGHTING)
        self.assertEqual(row_class(rows["Dari"]), CLEAR)

    def test_original_text_preserved_and_normalized_stored(self) -> None:
        lines = self.poll()
        results = process_lines(self.make_processor(), lines)
        killer = [r for r in results if r.event.author == "Killer"][0]
        self.assertEqual(killer.event.original_text, "JZV-F4 +3 neuts")
        self.assertEqual(killer.event.normalized_text, "jzv-f4 +3 neuts")
        row = count_event_for(self.conn, "Killer", "JZV-F4 +3 neuts")
        self.assertEqual(row["original_text"], "JZV-F4 +3 neuts")

    def test_dedup_key_shape(self) -> None:
        lines = self.poll()
        results = process_lines(self.make_processor(), lines)
        killer = [r for r in results if r.event.author == "Killer"][0]
        self.assertEqual(
            killer.event.dedup_key,
            "NEO Intel|Killer|2026.11.26 13:02:00|jzv-f4 +3 neuts",
        )
        row = count_event_for(self.conn, "Killer", "JZV-F4 +3 neuts")
        self.assertEqual(row["dedup_key"], killer.event.dedup_key)

    def test_offset_advances_to_end_of_file(self) -> None:
        lines = self.poll()
        process_lines(self.make_processor(), lines)
        offset = logfiles.confirmed_offset(self.conn, self.path)
        self.assertEqual(offset, self.path.stat().st_size)

    def test_interpretation_column_summarizes_classes(self) -> None:
        lines = self.poll()
        process_lines(self.make_processor(), lines)
        row = count_event_for(self.conn, "Dari", "I60-9Q clr")
        self.assertIn("clear", row["interpretation"])

    def test_mentions_by_class_helper(self) -> None:
        lines = self.poll()
        process_lines(self.make_processor(), lines)
        counts = mentions_by_class(self.conn)
        self.assertEqual(counts[SIGHTING], 1)
        self.assertEqual(counts[QUESTION], 1)
        self.assertEqual(counts[CLEAR], 1)


class MarkedSystemResolutionTest(ProcessorFixtureTest):
    """Convenção do canal: sistema marcado com `*` deve resolver e gerar menção."""

    def setUp(self) -> None:
        super().setUp()
        insert_systems(self.conn)
        self.conn.execute(
            "INSERT INTO systems (system_id, name, region_id, x, y, security, sde_version) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (9011, "OE-4HB", 10000001, 9.0, 0.0, -0.1, "test"),
        )
        self.conn.commit()

    def test_marked_line_resolves_system_and_class(self) -> None:
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=[
                "[ 2026.11.26 13:02:00 ] Killer > OE-4HB* Nazgylka",
                "[ 2026.11.26 13:03:00 ] Dari > OE-4HB* clr",
            ],
        )
        results = process_lines(self.make_processor(), self.poll())
        self.assertEqual(len(results), 2)
        by_author = {result.event.author: result for result in results}

        sighting = mentions_of(self.conn, by_author["Killer"].event_id)[0]
        self.assertEqual(sighting["system_id"], 9011)
        self.assertEqual(sighting["system_name"], "OE-4HB")
        self.assertEqual(sighting["class"], SIGHTING)

        clear = mentions_of(self.conn, by_author["Dari"].event_id)[0]
        self.assertEqual(clear["system_id"], 9011)
        self.assertEqual(clear["system_name"], "OE-4HB")
        self.assertEqual(clear["class"], CLEAR)

    def test_marked_vocabulary_token_resolves_with_quantity(self) -> None:
        # `F4*` é abreviação de vocabulário; o `*` não pode esconder o token
        vocab = Vocabulary.from_dict({"systems": {"f4": "JZV-F4"}})
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=["[ 2026.11.26 13:02:00 ] Killer > F4* +3 neuts"],
        )
        results = process_lines(self.make_processor(vocabulary=vocab), self.poll())
        self.assertEqual(len(results), 1)
        mention = mentions_of(self.conn, results[0].event_id)[0]
        self.assertEqual(mention["system_id"], 9001)
        self.assertEqual(mention["system_name"], "JZV-F4")
        self.assertEqual(mention["class"], SIGHTING)
        self.assertEqual(mention["quantity"], 3)


class SevenAccountsTest(ProcessorFixtureTest):
    """Regra operacional: sete contas, um evento, sete observações."""

    def test_same_line_in_seven_files_is_one_event(self) -> None:
        insert_systems(self.conn)
        listeners = [f"Conta{i}" for i in range(1, 8)]
        line = "[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +3 neuts"
        for index, listener in enumerate(listeners):
            self.write_log(
                f"Intel_Neo_{listener}_2026112610{index:02d}00.txt",
                lines=[line],
                header=header_for(listener),
            )

        lines = self.poll()
        processor = self.make_processor()
        results = process_lines(processor, lines)

        # 7 mensagens (o watcher também emite o bloco de cabeçalho de cada arquivo)
        message_lines = [line for line in lines if line.header is None]
        self.assertEqual(len(message_lines), 7)
        self.assertEqual(len(results), 7)
        self.assertEqual(count_events(self.conn), 1)
        self.assertEqual(processor.stats.events_new, 1)
        self.assertEqual(processor.stats.events_duplicate, 6)
        self.assertEqual(processor.stats.observations, 7)

        event = list_events(self.conn)[0]
        self.assertEqual(event["observations"], 7)
        self.assertEqual(len(mentions_of(self.conn, event["event_id"])), 1)
        # cada observação aponta para seu arquivo
        paths = {obs["path"] for obs in observations_of(self.conn, event["event_id"])}
        self.assertEqual(len(paths), 7)

    def test_second_author_is_a_second_event(self) -> None:
        insert_systems(self.conn)
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=[
                "[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +3 neuts",
                "[ 2026.11.26 13:02:00 ] Dari > JZV-F4 +3 neuts",
            ],
        )
        lines = self.poll()
        results = process_lines(self.make_processor(), lines)
        self.assertEqual(count_events(self.conn), 2)
        self.assertEqual(len(results), 2)


class SingleProcessingTest(ProcessorFixtureTest):
    def setUp(self) -> None:
        super().setUp()
        insert_systems(self.conn)
        self.path = self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt", SAMPLE_LINES
        )

    def test_reprocessing_same_line_adds_no_rows(self) -> None:
        lines = self.poll()
        processor = self.make_processor()
        first = process_lines(processor, lines)
        self.assertTrue(first[0].new_event)
        self.assertTrue(first[0].observation_recorded)

        # reprocessa as mesmas linhas (simula releitura/redo da transação)
        again = process_lines(processor, lines)
        self.assertEqual(len(again), 3)
        for result in again:
            self.assertFalse(result.new_event)
            self.assertFalse(result.observation_recorded)
        self.assertEqual(count_events(self.conn), 3)
        self.assertEqual(observations_count(self.conn, again[0].event_id), 1)
        self.assertEqual(len(mentions_of(self.conn, again[0].event_id)), 1)

    def test_restart_does_not_reprocess(self) -> None:
        lines = self.poll()
        process_lines(self.make_processor(), lines)
        events_before = count_events(self.conn)
        mentions_before = sum(mentions_by_class(self.conn).values())

        # "reinicia": novo watcher do mesmo banco/pasta
        second = self.poll()
        self.assertEqual(second, [])
        results = process_lines(self.make_processor(), second)
        self.assertEqual(results, [])
        self.assertEqual(count_events(self.conn), events_before)
        self.assertEqual(sum(mentions_by_class(self.conn).values()), mentions_before)

    def test_appended_line_after_restart_is_processed_once(self) -> None:
        lines = self.poll()
        process_lines(self.make_processor(), lines)

        with open(self.path, "ab") as handle:
            handle.write(
                "[ 2026.11.26 13:10:00 ] Novo > I60-9Q +1".encode("utf-16-le")
                + b"\n\x00"
            )
        second = self.poll()
        results = process_lines(self.make_processor(), second)
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].new_event)
        self.assertEqual(results[0].event.mentions[0].system_id, 9003)


class PartialLineTest(ProcessorFixtureTest):
    def test_partial_line_completes_after_restart(self) -> None:
        insert_systems(self.conn)
        path = self.write_log("Intel_Neo_Psykolic_20261126100000.txt", [])
        processor = self.make_processor()
        watcher = ChatlogWatcher(
            folder=self.folder, conn=self.conn, app_started_at=APP_START,
            on_line=processor.process_line,
        )

        with open(path, "ab") as handle:
            handle.write("[ 2026.11.26 13:05:00 ] Parcial > JZV-".encode("utf-16-le"))
        watcher.poll_once()
        self.assertEqual(count_events(self.conn), 0)
        # o offset confirmado cobre só as linhas completas (cabeçalho); a linha
        # parcial fica no buffer do tailer
        offset = logfiles.confirmed_offset(self.conn, path)
        self.assertLess(offset, path.stat().st_size)

        # a quebra de linha chega: a linha completa é processada uma única vez
        with open(path, "ab") as handle:
            handle.write("F4 +2\n".encode("utf-16-le"))
        watcher.poll_once()
        self.assertEqual(count_events(self.conn), 1)
        mentions = mentions_of(self.conn, 1)
        self.assertEqual(mentions[0]["system_id"], 9001)
        self.assertEqual(mentions[0]["quantity"], 2)
        self.assertEqual(logfiles.confirmed_offset(self.conn, path), path.stat().st_size)

        # rodada seguinte: nada novo
        watcher.poll_once()
        self.assertEqual(count_events(self.conn), 1)


class AmbiguityTest(ProcessorFixtureTest):
    def test_prefix_ambiguity_keeps_evidence_without_system(self) -> None:
        insert_systems(self.conn)  # JZV-F4 e JZV-F5
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=["[ 2026.11.26 13:02:00 ] Killer > JZV-F +3"],
        )
        lines = self.poll()
        results = process_lines(self.make_processor(), lines)
        self.assertEqual(len(results), 1)
        mention = results[0].event.mentions[0]
        self.assertTrue(mention.ambiguous)
        self.assertIsNone(mention.system_id)
        self.assertFalse(mention.unresolved)
        stored = mentions_of(self.conn, results[0].event_id)[0]
        self.assertEqual(stored["ambiguous"], 1)
        self.assertIsNone(stored["system_id"])

    def test_vocabulary_ambiguity(self) -> None:
        insert_systems(self.conn)
        vocab = Vocabulary.from_dict(
            {"systems": {"jzv": "JZV"}, "aliases": {}}
        )
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=["[ 2026.11.26 13:02:00 ] Killer > jzv +3"],
        )
        lines = self.poll()
        results = process_lines(self.make_processor(vocabulary=vocab), lines)
        mention = results[0].event.mentions[0]
        self.assertTrue(mention.ambiguous)

    def test_unresolved_token_makes_no_event(self) -> None:
        insert_systems(self.conn)
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=["[ 2026.11.26 13:02:00 ] Killer > ZZZ-999 +3"],
        )
        lines = self.poll()
        processor = self.make_processor()
        results = process_lines(processor, lines)
        self.assertEqual(results, [])
        self.assertEqual(count_events(self.conn), 0)
        self.assertEqual(processor.stats.unresolved_tokens, ["zzz-999"])

    def test_direction_mention_records_both_systems(self) -> None:
        insert_systems(self.conn)
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=["[ 2026.11.26 13:02:00 ] Killer > JZV-F4 -> I60-9Q"],
        )
        lines = self.poll()
        results = process_lines(self.make_processor(), lines)
        mention = results[0].event.mentions[0]
        self.assertEqual(mention.mention_class, DIRECTION)
        stored = mentions_of(self.conn, results[0].event_id)[0]
        self.assertEqual(stored["direction_from"], 9001)
        self.assertEqual(stored["direction_to"], 9003)


class DuplicateMentionTest(ProcessorFixtureTest):
    """Nome e prefixo do mesmo sistema não podem duplicar a menção.

    O UNIQUE(event_id, system_id, class, occurrence_at) estourava e o watcher
    relia a mesma linha para sempre, parando o canal.
    """

    def setUp(self) -> None:
        super().setUp()
        insert_systems(self.conn)
        self.conn.execute(
            "INSERT INTO systems (system_id, name, region_id, x, y, security, sde_version) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (9010, "AB-CDE", 10000001, 9.0, 0.0, -0.1, "test"),
        )
        self.conn.commit()

    def test_name_and_prefix_of_the_same_system_are_one_mention(self) -> None:
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=[
                "[ 2026.11.26 13:02:00 ] Killer > AB-CDE AB-C",
                "[ 2026.11.26 13:03:00 ] Killer > AB-CDE +3 AB-C +2",
                "[ 2026.11.26 13:04:00 ] Killer > AB-CDE clr AB-C clr",
            ],
        )
        lines = self.poll()
        results = process_lines(self.make_processor(), lines)
        self.assertEqual(len(results), 3)
        self.assertEqual(count_events(self.conn), 3)
        for result in results:
            mentions = mentions_of(self.conn, result.event_id)
            self.assertEqual(len(mentions), 1)
            self.assertEqual(mentions[0]["system_id"], 9010)

    def test_first_mention_keeps_missing_quantity_and_direction(self) -> None:
        first = ResolvedMention(
            snippet="a", mention_class=SIGHTING, system_id=9010, system_name="AB-CDE"
        )
        repeated = ResolvedMention(
            snippet="b", mention_class=SIGHTING, system_id=9010, system_name="AB-CDE",
            quantity=3, direction_from_id=9010, direction_to_id=9003,
        )
        merged = _merge_mentions([first, repeated])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].snippet, "a")       # fica a primeira
        self.assertEqual(merged[0].quantity, 3)
        self.assertEqual(merged[0].direction_from_id, 9010)
        self.assertEqual(merged[0].direction_to_id, 9003)


class WatcherSkipTest(ProcessorFixtureTest):
    """Linha problemática não trava o canal: após 3 rodadas, só ela é pulada."""

    def setUp(self) -> None:
        super().setUp()
        insert_systems(self.conn)

    def test_bad_line_is_skipped_and_the_rest_becomes_events(self) -> None:
        path = self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=[
                # quantidade gigante estoura o INTEGER do SQLite (determinístico)
                "[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +" + "9" * 40,
                "[ 2026.11.26 13:03:00 ] Dari > JZV-F4 +1",
                "[ 2026.11.26 13:04:00 ] Novo > I60-9Q +1",
            ],
        )
        processor = self.make_processor()
        watcher = ChatlogWatcher(
            folder=self.folder,
            conn=self.conn,
            app_started_at=APP_START,
            on_line=processor.process_line,
            isolate_errors=True,
        )

        with self.assertLogs("eve_intel.logs.watcher", level="WARNING") as captured:
            for _ in range(3):
                watcher.poll_once()

        warnings = [record.getMessage() for record in captured.records]
        self.assertTrue(
            any("OverflowError" in message and path.name in message
                for message in warnings)
        )
        # o aviso não carrega o texto do chat
        self.assertFalse(any("JZV-F4" in message for message in warnings))
        self.assertEqual(watcher.stats.lines_skipped, 1)
        self.assertEqual(count_events(self.conn), 2)   # as linhas 3 e 4
        self.assertEqual(logfiles.confirmed_offset(self.conn, path),
                         path.stat().st_size)

        # nada é relido depois do pulo
        watcher.poll_once()
        self.assertEqual(watcher.stats.lines_skipped, 1)
        self.assertEqual(count_events(self.conn), 2)

    def test_valid_line_before_the_bad_line_is_an_event_exactly_once(self) -> None:
        """Válida, falha, válida, válida: 1, 3 e 4 viram evento uma vez; a 2 não."""
        path = self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=[
                "[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +1",
                "[ 2026.11.26 13:03:00 ] Killer > JZV-F5 +" + "9" * 40,
                "[ 2026.11.26 13:04:00 ] Dari > I60-9Q +1",
                "[ 2026.11.26 13:05:00 ] Novo > JZV-F4 +2",
            ],
        )
        processor = self.make_processor()
        watcher = ChatlogWatcher(
            folder=self.folder,
            conn=self.conn,
            app_started_at=APP_START,
            on_line=processor.process_line,
            isolate_errors=True,
        )

        for _ in range(3):
            watcher.poll_once()

        self.assertEqual(watcher.stats.lines_skipped, 1)
        self.assertEqual(count_events(self.conn), 3)
        texts = sorted(event["original_text"] for event in list_events(self.conn))
        self.assertEqual(texts, sorted(["JZV-F4 +1", "I60-9Q +1", "JZV-F4 +2"]))
        self.assertEqual(logfiles.confirmed_offset(self.conn, path),
                         path.stat().st_size)

        # a linha já processada não vira evento de novo (dedup cobre a releitura)
        watcher.poll_once()
        self.assertEqual(count_events(self.conn), 3)


class ChannelTest(ProcessorFixtureTest):
    def test_channel_filter_blocks_other_channels(self) -> None:
        insert_systems(self.conn)
        self.write_log("Intel_Neo_Psykolic_20261126100000.txt", SAMPLE_LINES)
        lines = self.poll()
        processor = self.make_processor(channels=["Outro Canal"])
        results = process_lines(processor, lines)
        self.assertEqual(results, [])
        self.assertEqual(count_events(self.conn), 0)

    def test_channel_comes_from_header(self) -> None:
        insert_systems(self.conn)
        self.write_log(
            "Intel_Neo_Psykolic_20261126100000.txt",
            lines=["[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +3"],
            header=header_for("Psykolic", channel_name="Canal do Tau"),
        )
        lines = self.poll()
        results = process_lines(self.make_processor(), lines)
        self.assertEqual(results[0].event.channel, "Canal do Tau")

    def test_same_line_in_two_channels_is_two_events(self) -> None:
        insert_systems(self.conn)
        line = "[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +3"
        self.write_log("Intel_Neo_Psykolic_20261126100000.txt", lines=[line])
        self.write_log(
            "Intel_Neo_Dari_20261126100100.txt",
            lines=[line],
            header=header_for("Dari", channel_name="Outro Intel"),
        )
        lines = self.poll()
        process_lines(self.make_processor(), lines)
        self.assertEqual(count_events(self.conn), 2)


class NoSdeTest(ProcessorFixtureTest):
    def test_without_systems_no_events_are_created(self) -> None:
        self.write_log("Intel_Neo_Psykolic_20261126100000.txt", SAMPLE_LINES)
        lines = self.poll()
        processor = self.make_processor()
        results = process_lines(processor, lines)
        self.assertEqual(results, [])
        self.assertEqual(count_events(self.conn), 0)
        self.assertEqual(processor.stats.sde_missing, 4)  # as 4 mensagens do exemplo


class DryRunTest(ProcessorFixtureTest):
    def test_persist_false_analyzes_without_writing(self) -> None:
        insert_systems(self.conn)
        self.write_log("Intel_Neo_Psykolic_20261126100000.txt", SAMPLE_LINES)
        lines = self.poll()
        processor = self.make_processor(persist=False)
        events = [
            event for event in
            (processor.analyze_line(line) for line in lines)
            if event is not None
        ]
        self.assertEqual(len(events), 3)
        self.assertEqual(events[1].mentions[0].system_id, 9001)
        self.assertEqual(processor.stats.messages, 4)
        self.assertEqual(processor.stats.noise, 2)  # "oi pessoal" + cabeçalho
        self.assertEqual(count_events(self.conn), 0)

    def test_process_line_with_persist_false_returns_none(self) -> None:
        insert_systems(self.conn)
        self.write_log("Intel_Neo_Psykolic_20261126100000.txt", SAMPLE_LINES)
        lines = self.poll()
        processor = self.make_processor(persist=False)
        results = process_lines(processor, lines)
        self.assertEqual(results, [])
        self.assertEqual(count_events(self.conn), 0)


# ---------------------------------------------------------------------- #
# Utilidades                                                             #
# ---------------------------------------------------------------------- #


def count_event_for(conn: sqlite3.Connection, author: str, original: str):
    for row in conn.execute("SELECT * FROM chat_events WHERE author = ?", (author,)):
        if row["original_text"] == original:
            return row
    return None


def row_class(row: sqlite3.Row) -> str:
    """Primeira classe mencionada na coluna `interpretation` (JSON)."""
    import json

    data = json.loads(row["interpretation"] or "{}")
    classes = data.get("classes", {})
    return next(iter(classes), "")


if __name__ == "__main__":
    unittest.main()
