"""Tailer: encoding, linha parcial, truncamento, sessão, offsets."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.logs.tailer import LogfileTailer, TailerError, detect_encoding
from tests.chatlog_factories import HEADER_LINES, build_chatlog, write_lines


class EncodingDetectionTest(unittest.TestCase):
    def test_bom_utf16_le(self) -> None:
        self.assertEqual(detect_encoding(b"\xff\xfehello"), "utf-16-le")

    def test_bom_utf16_be(self) -> None:
        self.assertEqual(detect_encoding(b"\xfe\xffhello"), "utf-16-be")

    def test_bom_utf8_sig(self) -> None:
        self.assertEqual(detect_encoding(b"\xef\xbb\xbfhello"), "utf-8-sig")

    def test_utf16_le_without_bom(self) -> None:
        raw = "hello world".encode("utf-16-le")  # zeros intercalados
        self.assertEqual(detect_encoding(raw), "utf-16-le")

    def test_plain_utf8(self) -> None:
        self.assertEqual(detect_encoding(b"[ 2026.11.26 ] X > oi\n"), "utf-8")


class TailerTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def _read_texts(self, tailer: LogfileTailer) -> list[str]:
        return [line.text for line in tailer.poll_once().lines]


class FullReadTest(TailerTestBase):
    def test_reads_all_complete_lines(self) -> None:
        path = build_chatlog(self.dir / "a.txt")
        tailer = LogfileTailer(path=path)
        texts = self._read_texts(tailer)

        # cabeçalho (5 campos + separadores) + 3 linhas de chat
        self.assertIn("[ 2026.11.26 13:01:00 ] Asdrubous > JZV-F4 clear?", texts)
        self.assertIn("JZV-F4 +3 neuts", " ".join(texts))
        self.assertEqual(tailer.stats.lines_read, 3)

    def test_header_parsed_once(self) -> None:
        path = build_chatlog(self.dir / "a.txt")
        tailer = LogfileTailer(path=path)
        tailer.poll_once()
        self.assertIsNotNone(tailer.header)
        self.assertEqual(tailer.header.channel_id, "intel.neo")
        self.assertEqual(tailer.header.listener, "Psykolic")
        self.assertEqual(tailer.stats.sessions, 1)

    def test_header_not_counted_as_chat_line(self) -> None:
        path = build_chatlog(self.dir / "a.txt")
        tailer = LogfileTailer(path=path)
        result = tailer.poll_once()

        header_events = [line for line in result.lines if line.started_new_session]
        chat_lines = [line for line in result.lines if not line.started_new_session]
        self.assertEqual(len(header_events), 1)  # o bloco é um único evento
        self.assertEqual(len(chat_lines), 3)  # as 3 linhas de chat
        for chat in chat_lines:
            self.assertNotIn("Channel ID", chat.text)
            self.assertFalse(chat.text.startswith("\t"))

    def test_session_header_parsed_from_first_read(self) -> None:
        path = build_chatlog(self.dir / "a2.txt")
        tailer = LogfileTailer(path=path)
        tailer.poll_once()
        self.assertEqual(tailer.header.channel_id, "intel.neo")
        self.assertEqual(tailer.header.listener, "Psykolic")
        self.assertEqual(
            tailer.header.session_id, "intel.neo|Psykolic|2026.11.26 13:00:00"
        )

    def test_offset_reaches_end_of_file(self) -> None:
        path = build_chatlog(self.dir / "a.txt")
        size = path.stat().st_size
        tailer = LogfileTailer(path=path)
        tailer.poll_once()
        self.assertEqual(tailer.offset, size)
        self.assertEqual(tailer.partial_bytes, 0)

    def test_second_poll_is_silent(self) -> None:
        path = build_chatlog(self.dir / "a.txt")
        tailer = LogfileTailer(path=path)
        tailer.poll_once()
        self.assertEqual(tailer.poll_once().lines, ())

    def test_utf8_file(self) -> None:
        path = build_chatlog(self.dir / "b.txt", encoding="utf-8")
        tailer = LogfileTailer(path=path)
        self.assertEqual(tailer.detected_encoding, "utf-8")  # escrito sem BOM
        texts = self._read_texts(tailer)
        self.assertTrue(any("7RM-N0 clr" in t for t in texts))

    def test_utf8_sig_file(self) -> None:
        path = build_chatlog(self.dir / "b2.txt", encoding="utf-8-sig")
        tailer = LogfileTailer(path=path)
        self.assertEqual(tailer.detected_encoding, "utf-8-sig")
        texts = self._read_texts(tailer)
        self.assertTrue(any("JZV-F4" in t for t in texts))

    def test_utf16_be_file(self) -> None:
        path = build_chatlog(self.dir / "c.txt", encoding="utf-16-be")
        tailer = LogfileTailer(path=path)
        self.assertEqual(tailer.detected_encoding, "utf-16-be")
        self.assertTrue(self._read_texts(tailer))

    def test_explicit_encoding_overrides_detection(self) -> None:
        path = build_chatlog(self.dir / "d.txt")
        tailer = LogfileTailer(path=path, encoding="utf-16-le")
        tailer.poll_once()
        self.assertEqual(tailer.header.listener, "Psykolic")


class PartialLineTest(TailerTestBase):
    def test_partial_line_waits_for_newline(self) -> None:
        path = self.dir / "parcial.txt"
        write_lines(path, ["linha um", "linha doi"], "utf-16-le")
        # remove o \n final → linha incompleta
        raw = path.read_bytes()
        path.write_bytes(raw[:-2])  # tira \n (2 bytes em utf-16-le)

        tailer = LogfileTailer(path=path)
        result = tailer.poll_once()
        self.assertEqual(len(result.lines), 1)
        self.assertEqual(result.lines[0].text, "linha um")
        self.assertGreater(tailer.partial_bytes, 0)

        # completa a linha: agora é emitida (sem duplicar o parcial)
        with open(path, "ab") as handle:
            handle.write("s".encode("utf-16-le") + b"\n\x00")
        result = tailer.poll_once()
        self.assertEqual([line.text for line in result.lines], ["linha dois"])
        self.assertEqual(tailer.offset, path.stat().st_size)

    def test_resume_from_offset_keeps_partial_bytes(self) -> None:
        path = self.dir / "resume.txt"
        write_lines(path, ["um", "dois", "três"], "utf-16-le")
        size = path.stat().st_size
        tailer = LogfileTailer(path=path)
        tailer.poll_once()
        self.assertEqual(tailer.offset, size)

        # novo tailer a partir do offset confirmado: nada a reler
        resumed = LogfileTailer(path=path, start_offset=size)
        self.assertEqual(resumed.poll_once().lines, ())

    def test_offset_advances_only_by_complete_lines(self) -> None:
        path = self.dir / "b.txt"
        write_lines(path, ["um"], "utf-16-le")
        raw = path.read_bytes()
        path.write_bytes(raw[:-2])  # sem \n
        tailer = LogfileTailer(path=path)
        tailer.poll_once()
        self.assertEqual(tailer.offset, 0)  # nada completo ainda


class TruncationTest(TailerTestBase):
    def test_shrinking_file_resets_and_reports(self) -> None:
        path = build_chatlog(self.dir / "rot.txt")
        tailer = LogfileTailer(path=path)
        tailer.poll_once()
        size_before = tailer.offset

        # "rotação": arquivo encolhe com conteúdo novo
        write_lines(path, ["nova sessão linha 1"], "utf-16-le")
        new_size = path.stat().st_size
        result = tailer.poll_once()

        self.assertIsNotNone(result.truncation)
        self.assertGreater(result.truncation.previous_offset, 0)
        self.assertEqual(result.truncation.lost_bytes, size_before - new_size)
        self.assertTrue(any("nova sessão" in line.text for line in result.lines))
        self.assertEqual(tailer.stats.truncations, 1)

    def test_identical_size_is_not_truncation(self) -> None:
        path = build_chatlog(self.dir / "ok.txt")
        tailer = LogfileTailer(path=path)
        tailer.poll_once()
        result = tailer.poll_once()
        self.assertIsNone(result.truncation)
        self.assertEqual(result.lines, ())


class SessionChangeTest(TailerTestBase):
    def test_new_session_header_mid_file(self) -> None:
        path = build_chatlog(self.dir / "s.txt")
        with open(path, "ab") as handle:
            handle.write("\n".join(HEADER_LINES).encode("utf-16-le") + b"\n\x00")
            handle.write(
                "[ 2026.11.26 14:00:00 ] Dari > JZV-F4 clear".encode("utf-16-le")
                + b"\n\x00"
            )

        tailer = LogfileTailer(path=path)
        result = tailer.poll_once()
        sessions = [line for line in result.lines if line.started_new_session]
        self.assertEqual(len(sessions), 2)  # cabeçalho original + sessão nova
        self.assertEqual(tailer.header.channel_id, "intel.neo")
        self.assertTrue(any("JZV-F4 clear" in line.text for line in result.lines))

        # rodada seguinte: silenciosa (nada relido)
        self.assertEqual(tailer.poll_once().lines, ())

    def test_start_at_end_skips_history(self) -> None:
        path = build_chatlog(self.dir / "fim.txt")
        tailer = LogfileTailer(path=path, start_at_end=True)
        tailer.initialize()  # offset inicial é definido na inicialização
        self.assertEqual(tailer.offset, path.stat().st_size)
        self.assertEqual(tailer.poll_once().lines, ())

    def test_start_offset_starts_there(self) -> None:
        path = build_chatlog(self.dir / "meio.txt")
        size = path.stat().st_size
        tailer = LogfileTailer(path=path, start_offset=size // 2)
        lines = tailer.poll_once().lines
        self.assertTrue(lines)  # lê a segunda metade
        self.assertGreaterEqual(tailer.offset, size // 2)


class ErrorTest(TailerTestBase):
    def test_missing_file_raises_tailer_error(self) -> None:
        tailer = LogfileTailer(path=self.dir / "nao-existe.txt")
        with self.assertRaises(TailerError):
            tailer.poll_once()


if __name__ == "__main__":
    unittest.main()
