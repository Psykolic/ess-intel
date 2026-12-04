"""Fase 4 — regras da janela de configuração (sem Qt) e filtro de canais."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.intel.vocabulary import Vocabulary
from eve_intel.sde import import_sde
from eve_intel.ui.config_model import (
    CONTROLLED_FIELDS,
    EXCLUDED_FIELDS,
    ConfigError,
    apply_draft,
    discover_channels,
    draft_from,
    validate_draft,
)
from tests.chatlog_factories import build_chatlog
from tests.factories import HOME_ID, make_sde_dir


def header(channel: str, listener: str) -> list[str]:
    return [
        "\t-------------------------------------------------------------",
        f"\tChannel ID:      '{channel.lower()}'",
        f"\tChannel Name:    '{channel}'",
        f"\tListener:        {listener}",
        "\tSession started: 2026.12.04 13:00:00",
        "\t-------------------------------------------------------------",
    ]


class _SdeCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.database = Database(self.base / "intel.db")
        self.conn = self.database.connect()
        self.database.init_schema(self.conn)
        import_sde(self.conn, make_sde_dir(self.base))
        self.addCleanup(self.database.close)
        self.prefs = Preferences(home_system="Home-One")
        self.prefs_file = self.base / "prefs.json"
        self.vocab_file = self.base / "vocabulary.yaml"

    def draft(self, **changes):
        draft = draft_from(self.prefs, Vocabulary.defaults())
        for name, value in changes.items():
            setattr(draft.prefs, name, value)
        return draft


class ValidationTest(_SdeCase):
    def test_defaults_are_valid_and_home_canonicalized(self) -> None:
        result = validate_draft(self.conn, self.draft(home_system="home-one"))
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.canonical_home, "Home-One")

    def test_blocking_problems(self) -> None:
        cases = {
            "home_system": ("NAO-EXISTE", "não existe no SDE"),
            "max_jumps": (-1, "menor que o mínimo"),
            "expiry_minutes": (0, "maior que zero"),
            "log_folder": ("/nao/existe", "pasta não encontrada"),
            "sound_file": ("/nao/existe.wav", "arquivo não encontrado"),
        }
        for name, (value, expected) in cases.items():
            with self.subTest(name):
                result = validate_draft(self.conn, self.draft(**{name: value}))
                self.assertFalse(result.ok)
                self.assertIn(expected, " ".join(result.errors))

    def test_sound_must_be_wav(self) -> None:
        mp3 = self.base / "alerta.mp3"
        mp3.write_bytes(b"x")
        result = validate_draft(self.conn, self.draft(sound_file=str(mp3)))
        self.assertIn(".wav", " ".join(result.errors))
        wav = self.base / "alerta.wav"
        wav.write_bytes(b"x")
        self.assertTrue(validate_draft(self.conn, self.draft(sound_file=str(wav))).ok)

    def test_without_sde_home_is_only_a_warning(self) -> None:
        result = validate_draft(None, self.draft(home_system="QUALQUER"))
        self.assertTrue(result.ok)
        self.assertIn("SDE não importado", " ".join(result.warnings))

    def test_vocabulary_rules(self) -> None:
        draft = self.draft()
        cases = [
            (("um", "Home-One"), None),                        # ok
            (("VINTE", "VinteUm"), None),                      # ok (maiúsculas)
            (("um", "Dois"), "repetida"),                      # duplicata
            (("clr", "Dois"), "palavra de 'clear'"),
            (("x y", "Dois"), "sem espaços"),
            (("zz", "Nenhum"), "não existe no SDE"),
            (("dois", "Tres"), "esconderia o sistema real"),
            (("", "Dois"), "obrigatórios"),
        ]
        draft.vocab_systems = [row for row, _ in cases]
        result = validate_draft(self.conn, draft)
        joined = " | ".join(result.errors)
        for (key, _target), expected in cases:
            if expected:
                self.assertIn(expected, joined, key)
        self.assertEqual(len(result.errors), sum(1 for _, e in cases if e))

    def test_unknown_channel_is_a_warning(self) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO log_files (path, session_id, channel, observer, "
                "first_seen, last_check) "
                "VALUES ('/x.txt', 's', 'NEO Intel', 'Psykolic', 'a', 'a')"
            )
        ok = validate_draft(self.conn, self.draft(channels=["NEO Intel"]))
        self.assertEqual(ok.warnings, [])
        typo = validate_draft(self.conn, self.draft(channels=["neo intel"]))
        self.assertTrue(typo.ok)
        self.assertIn("'neo intel'", " ".join(typo.warnings))

    def test_redundant_entry_is_a_warning(self) -> None:
        draft = self.draft()
        draft.vocab_systems = [("dois", "Dois")]
        result = validate_draft(self.conn, draft)
        self.assertTrue(result.ok)
        self.assertIn("redundante", " ".join(result.warnings))


class ApplyTest(_SdeCase):
    def test_cancel_semantics_draft_is_a_deep_copy(self) -> None:
        draft = self.draft()
        draft.prefs.channels.append("Novo")
        draft.prefs.home_system = "Dois"
        self.assertEqual(self.prefs.channels, [])
        self.assertEqual(self.prefs.home_system, "Home-One")
        self.assertFalse(self.prefs_file.exists())

    def test_apply_writes_prefs_vocab_and_moves_home(self) -> None:
        draft = self.draft(home_system="tres", min_jumps=1, max_jumps=3,
                           channels=["NEO Intel", " NEO Intel "], expiry_minutes=45)
        draft.vocab_systems = [("um", "Home-One")]
        draft.vocab_aliases = [("red", "hostil")]
        result = apply_draft(self.conn, self.prefs, draft,
                             prefs_file=self.prefs_file, vocabulary_file=self.vocab_file)
        self.assertTrue(result.home_changed)
        self.assertEqual(result.prefs.home_system, "Tres")
        self.assertEqual(result.prefs.channels, ["NEO Intel"])
        self.assertIn("expiry_minutes", result.changed_fields)
        self.assertEqual(self.prefs.home_system, "Home-One")   # original intocado

        saved = Preferences.load(self.prefs_file)
        self.assertEqual((saved.home_system, saved.min_jumps, saved.max_jumps),
                         ("Tres", 1, 3))
        vocab = Vocabulary.load(self.vocab_file)
        self.assertEqual(dict(vocab.systems), {"um": "Home-One"})
        self.assertEqual(dict(vocab.aliases), {"red": "hostil"})
        home_row = self.conn.execute(
            "SELECT distance FROM distances WHERE home_system_id = "
            "(SELECT system_id FROM systems WHERE name = 'Tres') AND system_id = ?",
            (HOME_ID,),
        ).fetchone()
        self.assertEqual(home_row[0], 2)                         # Tres → Home-One

    def test_invalid_draft_writes_nothing(self) -> None:
        draft = self.draft(home_system="NAO-EXISTE")
        with self.assertRaises(ConfigError):
            apply_draft(self.conn, self.prefs, draft,
                        prefs_file=self.prefs_file, vocabulary_file=self.vocab_file)
        self.assertFalse(self.prefs_file.exists())
        self.assertFalse(self.vocab_file.exists())

    def test_vocab_round_trip_reaches_the_resolver(self) -> None:
        from eve_intel.intel.vocabulary import SystemResolver

        draft = self.draft()
        draft.vocab_systems = [("h1", "Home-One")]
        apply_draft(self.conn, self.prefs, draft,
                    prefs_file=self.prefs_file, vocabulary_file=self.vocab_file)
        resolver = SystemResolver.from_connection(self.conn, Vocabulary.load(self.vocab_file))
        self.assertEqual(resolver.resolve("H1").system_name, "Home-One")
        again = draft_from(Preferences.load(self.prefs_file), Vocabulary.load(self.vocab_file))
        self.assertEqual(again.vocab_systems, [("h1", "Home-One")])

    def test_every_pref_has_a_control_or_a_reason(self) -> None:
        names = {f.name for f in dataclasses.fields(Preferences)}
        self.assertEqual(names, set(CONTROLLED_FIELDS) | set(EXCLUDED_FIELDS))
        self.assertFalse(set(CONTROLLED_FIELDS) & set(EXCLUDED_FIELDS))


class DiscoverChannelsTest(unittest.TestCase):
    def test_groups_by_channel_newest_first_with_limit(self) -> None:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            build_chatlog(folder / "NEO Intel_20261204_130000_1.txt",
                          header=header("NEO Intel", "Psykolic"))
            build_chatlog(folder / "NEO Intel_20261204_130000_2.txt",
                          header=header("NEO Intel", "Asdrubous"))
            build_chatlog(folder / "Local_20261204_120000_1.txt",
                          header=header("Local", "Psykolic"))
            build_chatlog(folder / "Antigo_20201101_100000_1.txt",
                          header=header("Antigo", "Psykolic"))

            channels = discover_channels(folder)
            self.assertEqual([c.name for c in channels], ["Antigo", "Local", "NEO Intel"])
            neo = channels[-1]
            self.assertEqual(neo.listeners, ("Asdrubous", "Psykolic"))
            self.assertEqual(neo.files, 2)
            # limite pega os mais recentes pela data do nome, não pelo nome
            recent = discover_channels(folder, limit=3)
            self.assertNotIn("Antigo", [c.name for c in recent])
            self.assertEqual(discover_channels(folder / "nada"), [])


class ChannelFilterCliTest(unittest.TestCase):
    """`prefs.channels` agora filtra o `--process-logs` (antes era ignorado)."""

    def setUp(self) -> None:
        from datetime import datetime, timedelta, timezone

        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.home = base / "home"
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
        import_sde(conn, make_sde_dir(base))
        database.close()

        # sessão "no futuro" = criada durante a execução → lida desde o cabeçalho
        session = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y.%m.%d %H:%M:%S")
        when = (datetime.now(timezone.utc) + timedelta(minutes=1)).strftime("%Y.%m.%d %H:%M:%S")
        self.logs = base / "logs"
        for channel in ("NEO Intel", "Outro"):
            lines = header(channel, "Psykolic")
            lines[4] = f"\tSession started: {session}"
            build_chatlog(self.logs / f"{channel}_20261204130000.txt", header=lines,
                          lines=[f"[ {when} ] Killer > Home-One +3 neuts"])

    def run_cli(self, *args: str) -> str:
        from eve_intel.app import main

        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(list(args))
        return out.getvalue()

    def set_channels(self, channels: list[str]) -> None:
        from eve_intel.utils import prefs_path

        prefs = Preferences.load(prefs_path(create=True))
        prefs.home_system = "Home-One"
        prefs.channels = channels
        prefs.save(prefs_path())

    def events(self) -> list[str]:
        import sqlite3

        conn = sqlite3.connect(self.home / "intel.db")
        try:
            return [row[0] for row in conn.execute("SELECT channel FROM chat_events")]
        finally:
            conn.close()

    def test_only_chosen_channel_generates_events(self) -> None:
        self.set_channels(["NEO Intel"])
        out = self.run_cli("--process-logs", str(self.logs))
        self.assertEqual(self.events(), ["NEO Intel"])
        self.assertIn("1 de canais não escolhidos", out)
        # o offset do canal ignorado avança: a segunda rodada não relê nada
        again = self.run_cli("--process-logs", str(self.logs))
        self.assertNotIn("canais não escolhidos", again)

    def test_empty_list_means_all_channels(self) -> None:
        self.set_channels([])
        self.run_cli("--process-logs", str(self.logs))
        self.assertEqual(sorted(self.events()), ["NEO Intel", "Outro"])


if __name__ == "__main__":
    unittest.main()
