"""Descoberta: pasta padrão, nome de arquivo, cabeçalho, encoding."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from eve_intel.logs import discover
from eve_intel.logs.discover import (
    decode_prefix,
    default_chatlogs_dir,
    describe_file,
    iter_log_files,
    parse_eve_timestamp,
    parse_filename,
    parse_header_block,
    read_prefix,
    strip_quotes,
)
from tests.chatlog_factories import HEADER_LINES, build_chatlog


class DiscoveryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    # ------------------------------------------------------------------ #

    def test_filename_yields_hint_and_stamp(self) -> None:
        path = Path("Intel_Neo_Psykolic_20261126130000.txt")
        hint, stamp = parse_filename(path)
        self.assertEqual(hint, "Intel_Neo_Psykolic")
        self.assertEqual(stamp, "20261126130000")

    def test_filename_without_stamp(self) -> None:
        hint, stamp = parse_filename(Path("qualquer.txt"))
        self.assertEqual(hint, "qualquer")
        self.assertEqual(stamp, "")

    def test_default_dir_points_to_windows_layout(self) -> None:
        with mock.patch.object(discover, "_documents_dir_from_known_folder",
                               return_value=None), \
                mock.patch.object(Path, "home", return_value=self.dir / "home"):
            path = default_chatlogs_dir()
        self.assertIsNotNone(path)
        self.assertEqual(path.parts[-3:], ("EVE", "logs", "Chatlogs"))

    def test_redirected_documents_known_folder_is_used(self) -> None:
        documents = self.dir / "Documentos redirecionados"
        chatlogs = documents / "EVE" / "logs" / "Chatlogs"
        chatlogs.mkdir(parents=True)
        with mock.patch.object(discover, "_documents_dir_from_known_folder",
                               return_value=documents), \
                mock.patch.object(Path, "home", return_value=self.dir / "home"):
            path = default_chatlogs_dir()
        self.assertEqual(path, chatlogs)

    def test_onedrive_documentos_localized_is_used(self) -> None:
        chatlogs = self.dir / "home" / "OneDrive" / "Documentos" / "EVE" / "logs" / "Chatlogs"
        chatlogs.mkdir(parents=True)
        with mock.patch.object(discover, "_documents_dir_from_known_folder",
                               return_value=None), \
                mock.patch.object(Path, "home", return_value=self.dir / "home"):
            path = default_chatlogs_dir()
        self.assertEqual(path, chatlogs)

    def test_parse_eve_timestamp(self) -> None:
        parsed = parse_eve_timestamp("2026.11.26 13:00:00")
        self.assertIsNotNone(parsed)
        self.assertEqual((parsed.year, parsed.month, parsed.day), (2026, 11, 26))
        self.assertEqual((parsed.hour, parsed.minute, parsed.second), (13, 0, 0))
        self.assertIsNone(parse_eve_timestamp("lixo"))
        self.assertIsNone(parse_eve_timestamp(""))

    def test_header_block_full(self) -> None:
        header = parse_header_block(HEADER_LINES)
        self.assertIsNotNone(header)
        self.assertEqual(header.channel_id, "intel.neo")
        self.assertEqual(header.channel_name, "NEO Intel")
        self.assertEqual(header.listener, "Psykolic")
        self.assertEqual(header.session_started_raw, "2026.11.26 13:00:00")
        self.assertEqual(header.started_at.year, 2026)
        self.assertEqual(header.session_id, "intel.neo|Psykolic|2026.11.26 13:00:00")

    def test_header_block_partial_is_none(self) -> None:
        # só Channel ID: ainda não é sessão (coleta incremental do tailer)
        self.assertIsNone(parse_header_block(["\tChannel ID: 'intel.neo'"]))

    def test_header_block_without_header_lines_is_none(self) -> None:
        self.assertIsNone(parse_header_block(["[ 2026.11.26 13:01:00 ] X > oi"]))

    def test_strip_quotes(self) -> None:
        self.assertEqual(strip_quotes("'intel.neo'"), "intel.neo")
        self.assertEqual(strip_quotes('"x"'), "x")
        self.assertEqual(strip_quotes("sem"), "sem")

    def test_describe_file_utf16(self) -> None:
        path = build_chatlog(self.dir / "Intel_Neo_Psykolic_20261126130000.txt")
        meta = describe_file(path, "utf-16-le")
        self.assertEqual(meta.channel_id, "intel.neo")
        self.assertEqual(meta.channel, "NEO Intel")
        self.assertEqual(meta.listener, "Psykolic")
        self.assertEqual(meta.encoding, "utf-16-le")
        self.assertGreater(meta.size_bytes, 0)
        self.assertEqual(meta.name_hint, "Intel_Neo_Psykolic")

    def test_describe_file_without_header_uses_filename(self) -> None:
        path = self.dir / "sem-cabecalho.txt"
        path.write_text("apenas texto\n", encoding="utf-8")
        meta = describe_file(path, "utf-8")
        self.assertEqual(meta.channel_id, "")
        self.assertEqual(meta.channel, "sem-cabecalho")
        self.assertEqual(meta.listener, "")

    def test_iter_log_files_only_txt_sorted(self) -> None:
        build_chatlog(self.dir / "b_segundo.txt")
        build_chatlog(self.dir / "a_primeiro.txt")
        (self.dir / "nota.md").write_text("x", encoding="utf-8")
        files = iter_log_files(self.dir)
        self.assertEqual([p.name for p in files], ["a_primeiro.txt", "b_segundo.txt"])

    def test_iter_log_files_missing_folder(self) -> None:
        self.assertEqual(iter_log_files(self.dir / "nao-existe"), [])

    def test_read_prefix_and_decode(self) -> None:
        path = build_chatlog(self.dir / "x.txt")
        raw = read_prefix(path)
        self.assertTrue(raw.startswith(b"\xff\xfe"))
        lines = decode_prefix(raw, "utf-16-le")
        self.assertTrue(any("Channel ID" in line for line in lines))


class KnownFolderTest(unittest.TestCase):
    """`_documents_dir_from_known_folder` com a API do Windows simulada.

    Nada aqui toca a pasta real: o ponteiro devolvido é liberado pelo próprio
    teste, inclusive quando o HRESULT indica falha.
    """

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def run_known_folder(self, hresult: int, value: str | None):
        import ctypes

        freed: list[int] = []
        # buffer vivo durante a chamada: substitui a memória que a API aloca
        allocated = ctypes.create_unicode_buffer(value) if value is not None else None

        class FakeShell32:
            def SHGetKnownFolderPath(self, guid, flags, token, out):
                if allocated is not None:
                    address = ctypes.cast(allocated, ctypes.c_void_p).value
                    pointer = ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))
                    pointer.contents.value = address
                return hresult

        class FakeOle32:
            def CoTaskMemFree(self, pointer):
                freed.append(getattr(pointer, "value", 0))

        windll = type(
            "FakeWinDll", (), {"shell32": FakeShell32(), "ole32": FakeOle32()}
        )()
        with mock.patch.object(discover.sys, "platform", "win32"), \
                mock.patch.object(ctypes, "windll", windll, create=True):
            result = discover._documents_dir_from_known_folder()
        return result, freed

    def test_success_returns_the_path_and_frees_the_pointer(self) -> None:
        result, freed = self.run_known_folder(0, str(self.base))
        self.assertEqual(result, self.base)
        self.assertEqual(len(freed), 1)
        self.assertTrue(freed[0])   # ponteiro não nulo liberado uma vez

    def test_failure_hresult_still_frees_the_returned_pointer(self) -> None:
        result, freed = self.run_known_folder(0x80004005, str(self.base))
        self.assertIsNone(result)
        self.assertEqual(len(freed), 1)
        self.assertTrue(freed[0])

    def test_null_pointer_has_nothing_to_free(self) -> None:
        result, freed = self.run_known_folder(0x80004005, None)
        self.assertIsNone(result)
        self.assertEqual(freed, [])


if __name__ == "__main__":
    unittest.main()
