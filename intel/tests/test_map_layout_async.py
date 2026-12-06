"""Disposição do mapa fora da thread da interface.

Cobre a abertura, a troca de modo (descarte por geração) e o fechamento da
janela com o cálculo em andamento. Sem sleep fixo e sem depender do relógio: os
laços só esperam a condição observada; o `box_layout` é substituído por uma
função que bloqueia num `Event` enquanto roda na thread de trabalho.
"""

from __future__ import annotations

import gc
import importlib.util
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.sde import import_sde
from tests.factories import make_sde_dir
from tests.qt_wait import pump, wait_for_layout

HAS_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MapLayoutAsyncTest(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        patcher = mock.patch.dict("os.environ", {"EVE_INTEL_HOME": str(base / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.database = Database(base / "intel.db")
        conn = self.database.connect()
        self.database.init_schema(conn)
        import_sde(conn, make_sde_dir(base))
        conn.close()
        self.addCleanup(self.database.close)
        self.db_path = base / "intel.db"
        self._windows: list = []

    def tearDown(self) -> None:
        for window in self._windows:
            window.close()
        self.database.close()

    def _window(self, ready: bool = True):
        from eve_intel.ui.main_window import MainWindow

        window = MainWindow(
            prefs=Preferences(home_system="Home-One"), db_path=self.db_path
        )
        self._windows.append(window)
        if ready:
            self.assertTrue(wait_for_layout(self._app, window))
        return window

    def test_layout_loader_warms_the_box_cache(self) -> None:
        from eve_intel.map import boxlayout

        boxlayout._compute_cached.cache_clear()
        self._window()
        self.assertGreater(boxlayout._compute_cached.cache_info().currsize, 0)

    def test_trigger_returns_before_the_layout_is_calculated(self) -> None:
        from eve_intel.map import boxlayout
        from eve_intel.map import scene as scene_module
        from eve_intel.map.renderer import MODE_PROXIMIDADE, MODE_REGIAO

        window = self._window()
        scene = window.map_scene
        self.assertEqual(scene.layout.mode, MODE_PROXIMIDADE)

        started = threading.Event()
        release = threading.Event()
        on_ui_thread: list[str] = []
        real_box_layout = boxlayout.box_layout

        def blocking_box_layout(layout):
            if threading.current_thread() is threading.main_thread():
                if not release.is_set():
                    on_ui_thread.append(layout.mode)
                return real_box_layout(layout)   # rebuild final: cache quente
            started.set()
            self.assertTrue(release.wait(10))
            return real_box_layout(layout)

        try:
            with mock.patch.object(scene_module, "box_layout", blocking_box_layout), \
                    mock.patch.object(boxlayout, "box_layout", blocking_box_layout):
                window.mode_combo.setCurrentIndex(
                    window.mode_combo.findData(MODE_REGIAO)
                )
                # a chamada voltou: o mapa anterior continua na tela
                self.assertEqual(window._mode, MODE_REGIAO)
                self.assertEqual(scene.layout.mode, MODE_PROXIMIDADE)
                self.assertEqual(on_ui_thread, [], "calculou na thread da interface")
                self.assertTrue(started.wait(10), "a thread de trabalho não começou")

                # seleção, pulso e ajuste durante o cálculo não se perdem
                window._on_system_activated(103)
                scene.set_reduced_motion(True)
                self.assertTrue(window.pulse_system(103))
                window._on_fit()

                release.set()
                self.assertTrue(wait_for_layout(self._app, window))
        finally:
            release.set()

        self.assertEqual(scene.layout.mode, MODE_REGIAO)
        self.assertTrue(scene.node_item(103).isSelected())
        self.assertAlmostEqual(scene.node_item(103).pulse_level, 0.65, places=3)

    def test_newer_request_discards_the_older_layout(self) -> None:
        from eve_intel.map import boxlayout
        from eve_intel.map import scene as scene_module

        window = self._window()
        scene = window.map_scene
        self.assertEqual(scene.node_count, 8)   # recorte 0–5 + folga
        loader = window._layout_loader

        started: dict[int, threading.Event] = {}
        release: dict[int, threading.Event] = {}
        real_box_layout = boxlayout.box_layout

        def blocking_box_layout(layout):
            if threading.current_thread() is threading.main_thread():
                return real_box_layout(layout)
            key = len(layout.nodes)
            started.setdefault(key, threading.Event()).set()
            release.setdefault(key, threading.Event()).wait(10)
            return real_box_layout(layout)

        try:
            with mock.patch.object(scene_module, "box_layout", blocking_box_layout), \
                    mock.patch.object(boxlayout, "box_layout", blocking_box_layout):
                window._prefs.max_jumps = 1                # recorte menor: 4 nós
                window._apply_layout()
                self.assertTrue(started[4].wait(10))
                old_thread = loader.threads[-1]

                window._prefs.max_jumps = 2                # pedido novo: 5 nós
                window._apply_layout()
                self.assertTrue(started[5].wait(10))
                self.assertEqual(loader.generation, 3)     # abertura + 2 pedidos

                release[4].set()                           # resposta antiga chega
                self.assertTrue(
                    pump(
                        self._app,
                        lambda: not old_thread.is_alive() and loader._results.empty(),
                    )
                )
                self.assertEqual(scene.node_count, 8)      # descartada; mapa antigo
                self.assertTrue(window._layout_pending)

                release[5].set()
                self.assertTrue(wait_for_layout(self._app, window))
        finally:
            for event in release.values():
                event.set()

        self.assertEqual(scene.node_count, 5)
        self.assertEqual(
            {node.system_id for node in scene.layout.nodes}, {101, 102, 103, 104, 105}
        )

    def test_layout_failure_shows_error_and_retry(self) -> None:
        from eve_intel.ui import map_layout_loader
        from eve_intel.ui.main_window import LAYOUT_ERROR_TEXT

        with mock.patch.object(
            map_layout_loader,
            "build_layout",
            side_effect=RuntimeError("falha simulada no cálculo"),
        ):
            window = self._window(ready=False)
            self.assertTrue(
                pump(self._app, lambda: not window.retry_button.isHidden())
            )

        self.assertIn(LAYOUT_ERROR_TEXT, window.placeholder.text())
        self.assertIn("falha simulada no cálculo", window.placeholder.text())
        self.assertTrue(window.map_view.isHidden())
        self.assertFalse(window._layout_pending)

        window.retry_button.click()
        self.assertTrue(wait_for_layout(self._app, window))
        self.assertTrue(window.placeholder.isHidden())
        self.assertTrue(window.retry_button.isHidden())

    def test_closing_the_window_during_the_calculation_is_safe(self) -> None:
        from eve_intel.map import boxlayout
        from eve_intel.map import scene as scene_module
        from eve_intel.ui.main_window import LOADING_TEXT

        started = threading.Event()
        release = threading.Event()
        real_box_layout = boxlayout.box_layout

        def blocking_box_layout(layout):
            if threading.current_thread() is threading.main_thread():
                return real_box_layout(layout)
            started.set()
            release.wait(10)
            return real_box_layout(layout)

        try:
            with mock.patch.object(scene_module, "box_layout", blocking_box_layout), \
                    mock.patch.object(boxlayout, "box_layout", blocking_box_layout):
                window = self._window(ready=False)   # o construtor voltou na hora
                self.assertTrue(started.wait(10))
                loader = window._layout_loader
                worker = loader.threads[0]
                self.assertTrue(worker.daemon)
                self.assertEqual(window.placeholder.text(), LOADING_TEXT)
                self.assertTrue(window.map_view.isHidden())
                window._on_fit()                       # pedidos antes do mapa
                window.pulse_system(103)

                window.close()
                self.assertIsNone(window._layout_loader)
                release.set()
                self.assertTrue(pump(self._app, lambda: not worker.is_alive()))

                gc.collect()                           # janela coletada: nada explode
                self._app.processEvents()
        finally:
            release.set()


if __name__ == "__main__":
    unittest.main()
