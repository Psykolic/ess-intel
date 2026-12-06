"""Aba Intel sem SDE: download pela tela, home e recuperação de falhas.

O download real é substituído por um zip pequeno de `tests/factories.py`; nada
aqui toca a rede nem o relógio. A janela roda offscreen (CI headless).
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sqlite3
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.sde import import_sde
from eve_intel.sde.reader import SdeReadError
from eve_intel.utils.paths import prefs_path
from tests.factories import make_sde_dir, make_sde_zip
from tests.qt_wait import pump, wait_for_layout

HAS_QT = importlib.util.find_spec("PySide6") is not None
FINAL_NAME = "eve-online-static-data-3215377-yaml.zip"


class _FakeLive:
    def __init__(self) -> None:
        self.prefs = None

    def reconfigure(self, prefs) -> None:
        self.prefs = prefs

    def stop(self, timeout_ms: int = 5000) -> bool:   # noqa: ARG002
        return True

    def is_finished(self) -> bool:
        return True


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class SdeSetupPanelTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

        patcher = mock.patch.dict("os.environ", {"EVE_INTEL_HOME": str(self.base / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)

        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])
        self.db_path = self.base / "intel.db"
        self.database = Database(self.db_path)
        conn = self.database.connect()
        self.database.init_schema(conn)
        self.addCleanup(self.database.close)
        self.windows: list = []

    def tearDown(self) -> None:
        for window in self.windows:
            window.close()

    def _window(self, home: str = "Home-One"):
        from eve_intel.ui.main_window import MainWindow

        window = MainWindow(
            prefs=Preferences(home_system=home), db_path=self.db_path
        )
        self.windows.append(window)
        return window

    def _fake_download(self, calls: list | None = None):
        fixture = make_sde_zip(self.base)

        def download(url, dest, *, progress=None, cancelled=None):   # noqa: ARG001
            self.assertNotEqual(threading.current_thread(), threading.main_thread())
            dest = Path(dest)
            dest.mkdir(parents=True, exist_ok=True)
            target = dest / FINAL_NAME
            shutil.copyfile(fixture, target)
            if calls is not None:
                calls.append(target)
            if progress is not None:
                progress(target.stat().st_size, target.stat().st_size)
            return target

        return download

    def _ready(self, window) -> bool:
        return wait_for_layout(self._app, window) and window.sde_setup.isHidden()

    # ------------------------------------------------------------------ #

    def test_download_builds_the_map_and_refreshes_live_intel(self) -> None:
        window = self._window()
        live = _FakeLive()
        window._live = live
        calls: list = []

        with mock.patch(
            "eve_intel.ui.sde_import_worker.download_sde",
            side_effect=self._fake_download(calls),
        ):
            window.sde_setup.home_edit.setText("Home-One")
            window.sde_setup.download_button.click()
            self.assertTrue(self._ready(window))

        self.assertEqual(len(calls), 1)
        self.assertIsNotNone(window.map_scene)
        self.assertTrue(window.placeholder.isHidden())
        self.assertIn("11 sistemas", window.sde_status.text())
        self.assertEqual(window._prefs.home_system, "Home-One")
        self.assertEqual(Preferences.load(prefs_path()).home_system, "Home-One")
        self.assertEqual(window._map_data.home_id, 101)
        self.assertIsNotNone(live.prefs)
        self.assertEqual(live.prefs.home_system, "Home-One")

    def test_invalid_home_after_download_asks_to_fix_without_downloading_again(
        self,
    ) -> None:
        window = self._window()
        calls: list = []
        Preferences(home_system="Home-One").save(prefs_path())

        with mock.patch(
            "eve_intel.ui.sde_import_worker.download_sde",
            side_effect=self._fake_download(calls),
        ):
            window.sde_setup.home_edit.setText("NaoExiste")
            window.sde_setup.download_button.click()
            self.assertTrue(
                pump(self._app, lambda: not window.sde_setup.save_button.isHidden())
            )

            self.assertIsNone(window.map_scene)
            self.assertFalse(window.sde_setup.save_button.isHidden())
            self.assertTrue(window.sde_setup.download_button.isHidden())
            self.assertIn("não existe", window.sde_setup.message_label.text())
            self.assertIn("11 sistemas", window.sde_setup.message_label.text())
            # não gravou um home inválido
            self.assertEqual(Preferences.load(prefs_path()).home_system, "Home-One")

            window.sde_setup.home_edit.setText("Tres")
            window.sde_setup.save_button.click()
            self.assertTrue(self._ready(window))

        self.assertEqual(len(calls), 1, "salvar o home não pode baixar de novo")
        self.assertEqual(window._prefs.home_system, "Tres")
        self.assertEqual(window._map_data.home_id, 103)

    def test_home_missing_with_sde_already_imported_offers_only_the_field(self) -> None:
        conn = self.database.connect()
        import_sde(conn, make_sde_dir(self.base))

        window = self._window(home="NaoExiste")
        self.assertIsNone(window.map_scene)
        self.assertTrue(window.sde_setup.download_button.isHidden())
        self.assertFalse(window.sde_setup.save_button.isHidden())
        self.assertIn("não existe", window.sde_setup.message_label.text())

        window.sde_setup.home_edit.setText("Tres")
        window.sde_setup.save_button.click()
        self.assertTrue(self._ready(window))
        self.assertEqual(window._prefs.home_system, "Tres")
        self.assertEqual(window._map_data.home_id, 103)

    def test_failure_shows_a_clear_message_and_tentar_de_novo_works(self) -> None:
        window = self._window()
        good = self._fake_download()
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise SdeReadError("sem internet")
            return good(*args, **kwargs)

        with mock.patch(
            "eve_intel.ui.sde_import_worker.download_sde", side_effect=flaky
        ):
            window.sde_setup.home_edit.setText("Home-One")
            window.sde_setup.download_button.click()
            self.assertTrue(
                pump(self._app, lambda: not window.sde_setup.retry_button.isHidden())
            )
            self.assertIn("sem internet", window.sde_setup.message_label.text())
            self.assertEqual(
                window.sde_setup.retry_button.text(), "Tentar de novo"
            )
            self.assertIsNone(window.map_scene)

            window.sde_setup.retry_button.click()
            self.assertTrue(self._ready(window))

        self.assertEqual(calls["n"], 2)
        self.assertIsNotNone(window.map_scene)

    def test_import_retries_when_the_live_pipeline_is_writing(self) -> None:
        from eve_intel.ui import sde_import_worker as worker

        attempts: list = []

        def replace(conn, dataset):   # noqa: ARG001
            attempts.append(dataset)
            if len(attempts) < 3:
                raise sqlite3.OperationalError("database is locked")
            return "versao"

        with mock.patch.object(worker, "replace_topology", side_effect=replace), \
                mock.patch.object(worker.time, "sleep") as sleep:
            result = worker._replace_with_retry(object(), "dados")

        self.assertEqual(result, "versao")
        self.assertEqual(len(attempts), 3)
        self.assertEqual(sleep.call_count, 2)

    def test_closing_the_window_during_the_download_does_not_block(self) -> None:
        window = self._window()
        started = threading.Event()
        release = threading.Event()

        def blocking_download(url, dest, *, progress=None, cancelled=None):   # noqa: ARG001
            started.set()
            release.wait(10)
            return self.base / "nao-usado.zip"

        try:
            with mock.patch(
                "eve_intel.ui.sde_import_worker.download_sde",
                side_effect=blocking_download,
            ):
                window.sde_setup.download_button.click()
                self.assertTrue(started.wait(10))
                worker = window.sde_controller.thread
                self.assertTrue(worker.daemon)

                window.close()   # volta na hora; a thread é daemon e cancelada
                self.assertTrue(window.sde_controller._closed)
                release.set()
                self.assertTrue(pump(self._app, lambda: not worker.is_alive()))
        finally:
            release.set()
            window.close()


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class SdeSetupLayoutTest(unittest.TestCase):
    """Os rótulos do painel não podem ser cortados na vertical (render real).

    A janela principal 800x600 não existe (mínimo 1100x680); o painel é testado
    numa janela hospedeira do mesmo tamanho pedido.
    """

    SIZES = ((1200, 800), (800, 600))
    LABELS = ("explanation_label", "message_label", "progress_label")

    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

    def _panel_window(self):
        from PySide6.QtWidgets import QVBoxLayout, QWidget

        from eve_intel.ui.sde_setup import SdeSetupPanel

        host = QWidget()
        layout = QVBoxLayout(host)
        panel = SdeSetupPanel(host)
        layout.addWidget(panel)
        host.show()
        self.addCleanup(host.close)
        return host, panel

    @staticmethod
    def _states(panel):
        return {
            "sem SDE": lambda: panel.show_no_sde("Home-One"),
            "baixando": lambda: (
                panel.start_download(),
                panel.show_download_progress(12 * 1024 * 1024, 96 * 1024 * 1024),
            ),
            "erro": lambda: panel.show_error(
                "Não foi possível baixar os dados do mapa: sem internet. "
                "Confira a conexão e tente de novo."
            ),
            "home inexistente": lambda: panel.show_home_missing("NaoExiste"),
        }

    def test_visible_labels_fit_their_height_and_progress_is_one_line(self) -> None:
        host, panel = self._panel_window()
        for width, height in self.SIZES:
            host.resize(width, height)
            self._app.processEvents()
            for name, show in self._states(panel).items():
                with self.subTest(janela=(width, height), estado=name):
                    show()
                    self._app.processEvents()
                    for label_name in self.LABELS:
                        label = getattr(panel, label_name)
                        if label.isHidden():
                            continue
                        self.assertGreaterEqual(
                            label.height(),
                            label.heightForWidth(label.width()),
                            f"{label_name} cortado em {width}x{height}",
                        )
                    if name == "baixando" and (width, height) == (1200, 800):
                        progress = panel.progress_label
                        self.assertFalse(progress.isHidden())
                        self.assertIn("MB de", progress.text())
                        self.assertLessEqual(
                            progress.heightForWidth(progress.width()),
                            progress.fontMetrics().height(),
                            "o progresso deve caber em uma linha",
                        )


if __name__ == "__main__":
    unittest.main()
