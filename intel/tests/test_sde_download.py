"""Download do SDE: nome final, progresso, arquivo temporário e zip inválido."""

from __future__ import annotations

import io
import sys
import types
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from eve_intel.sde.reader import (
    SdeDownloadCancelled,
    SdeReadError,
    download_sde,
    open_container,
)
from tests.factories import make_sde_zip, sde_files

FINAL_URL = "https://cdn.example/eve-online-static-data-3215377-yaml.zip"


class _FakeHTTPError(Exception):
    pass


class _FakeResponse:
    def __init__(self, url: str, chunks, *, status: int = 200, headers=None) -> None:
        self.url = url
        self.status_code = status
        self.headers = headers or {}
        self._chunks = chunks

    def iter_bytes(self):
        yield from self._chunks


class _FakeStream:
    def __init__(self, response: _FakeResponse) -> None:
        self.response = response

    def __enter__(self) -> _FakeResponse:
        return self.response

    def __exit__(self, *exc_info) -> bool:
        return False


def _fake_httpx(response: _FakeResponse) -> types.ModuleType:
    module = types.ModuleType("httpx")
    module.HTTPError = _FakeHTTPError
    module.stream = lambda *args, **kwargs: _FakeStream(response)   # noqa: ARG005
    return module


class DownloadSdeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.dest = self.base / "cache"
        self.zip_bytes = make_sde_zip(self.base).read_bytes()

    def _download(self, response: _FakeResponse, **options):
        with mock.patch.dict(sys.modules, {"httpx": _fake_httpx(response)}):
            return download_sde("https://example/latest.zip", self.dest, **options)

    def test_uses_the_redirected_name_and_reports_progress(self) -> None:
        progress: list[tuple[int, int | None]] = []
        response = _FakeResponse(
            FINAL_URL,
            [self.zip_bytes],
            headers={"content-length": str(len(self.zip_bytes))},
        )

        path = self._download(response, progress=lambda done, total: progress.append((done, total)))

        self.assertEqual(path.name, "eve-online-static-data-3215377-yaml.zip")
        self.assertEqual(path.read_bytes(), self.zip_bytes)
        self.assertEqual(progress[-1], (len(self.zip_bytes), len(self.zip_bytes)))

    def test_final_name_supplies_the_build_when_zip_has_no_phobos(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for member, content in sde_files().items():
                archive.writestr(member, content)
        response = _FakeResponse(FINAL_URL, [buffer.getvalue()])

        path = self._download(response)

        self.assertEqual(open_container(path).build(), "3215377")

    def test_interrupted_download_leaves_nothing_in_the_cache(self) -> None:
        def broken_chunks():
            yield self.zip_bytes[:100]
            raise OSError("conexao caiu")

        response = _FakeResponse(FINAL_URL, broken_chunks())

        with self.assertRaises(OSError):
            self._download(response)

        self.assertEqual(list(self.dest.iterdir()), [])

    def test_corrupt_zip_is_not_kept_as_valid_cache(self) -> None:
        response = _FakeResponse(FINAL_URL, [b"isto nao e um zip"])

        with self.assertRaises(SdeReadError):
            self._download(response)

        self.assertEqual(list(self.dest.iterdir()), [])

    def test_network_error_becomes_a_clear_sde_error(self) -> None:
        def broken_chunks():
            raise _FakeHTTPError("sem rota para o servidor")
            yield b""   # pragma: no cover

        response = _FakeResponse(FINAL_URL, broken_chunks())

        with self.assertRaises(SdeReadError) as caught:
            self._download(response)

        self.assertIn("conexão", str(caught.exception))
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_cancel_stops_the_download_without_a_final_file(self) -> None:
        response = _FakeResponse(FINAL_URL, [self.zip_bytes])

        with self.assertRaises(SdeDownloadCancelled):
            self._download(response, cancelled=lambda: True)

        self.assertEqual(list(self.dest.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
