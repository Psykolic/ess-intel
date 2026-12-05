"""Mapa Qt: cena, pulso, reduced motion, zoom, menu de contexto.

Roda somente com PySide6 (plataforma offscreen para CI headless); sem Qt é
ignorado, como os testes de UI da fase 0.
"""

from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.config import Preferences
from eve_intel.db import Database
from eve_intel.map.data import MapData
from eve_intel.map.renderer import MODE_REGIAO
from eve_intel.sde import import_sde
from tests.factories import make_sde_dir

HAS_QT = importlib.util.find_spec("PySide6") is not None


def make_map_data(base: Path) -> tuple[Database, MapData]:
    database = Database(base / "intel.db")
    conn = database.connect()
    database.init_schema(conn)
    import_sde(conn, make_sde_dir(base))

    from eve_intel.sde.service import recompute_distances_for_prefs

    prefs = Preferences(home_system="Home-One")
    home_distances = recompute_distances_for_prefs(conn, prefs)
    data = MapData.from_db(conn, home_distances.home.system_id)
    return database, data


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MapSceneTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)

        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

        self.database, self.data = make_map_data(base)

    def tearDown(self) -> None:
        self.database.close()

    def _scene(self):
        from eve_intel.map.scene import MapScene

        scene = MapScene()
        layout = scene.rebuild(self.data)
        return scene, layout

    # ------------------------------------------------------------------ #

    def test_rebuild_creates_nodes_edges_and_home_star(self) -> None:
        scene, layout = self._scene()
        self.assertEqual(scene.node_count, len(layout.nodes))
        self.assertEqual(scene.edge_count, len(layout.edges))
        # proximidade 0-5 + folga 2 → 101..107 + 201 (dist 7) = 8 nós; 7 arestas
        self.assertEqual(scene.node_count, 8)
        self.assertEqual(scene.edge_count, 7)
        self.assertTrue(scene._home_star is not None)
        self.assertEqual(scene._home_star.parentItem().system_id, 101)

    def test_rebuild_is_repeatable_without_leaking_items(self) -> None:
        scene, _ = self._scene()
        first = scene.node_count
        scene.rebuild(self.data)
        self.assertEqual(scene.node_count, first)
        # nós + rótulos (camada própria) + arestas + estrela
        self.assertEqual(len(scene.items()), first * 2 + scene.edge_count + 1)

    def test_home_label_is_always_shown_after_the_star(self) -> None:
        from eve_intel.map import styles

        scene, _ = self._scene()
        for zoom in (0.5, 1.0, 3.0):
            scene.set_zoom(zoom)
            self.assertIsNotNone(scene.label_side(101))
            label = scene._nodes[101].label
            self.assertGreaterEqual(label.offset_px(zoom), styles.HOME_STAR_SIZE)
        scene.set_zoom(0.3)                                   # abaixo do LOD: some
        self.assertFalse(scene._nodes[101].label.isVisible())

    def test_selected_label_shows_even_without_room(self) -> None:
        scene, _ = self._scene()
        scene.set_zoom(0.5)
        label = scene._nodes[103].label
        label.apply(None, 0.5)                                # sem lado livre
        self.assertFalse(label.isVisible())
        scene.select(103)
        self.assertTrue(label.isVisible())

    def test_mode_switch_changes_layout(self) -> None:
        scene, _ = self._scene()
        region_layout = scene.set_mode(MODE_REGIAO, self.data, max_jumps=5)
        self.assertEqual(region_layout.mode, MODE_REGIAO)
        # região A = 101..107 + isolado 300 = 8 nós (inclui o sem-rota)
        self.assertEqual(scene.node_count, 8)

    def test_pulse_animates_and_stops(self) -> None:
        scene, _ = self._scene()
        item = scene.node_item(103)
        self.assertIsNotNone(item)
        self.assertEqual(item.pulse_level, 0.0)

        self.assertTrue(scene.pulse(103, duration_ms=5000))
        self.assertIsNotNone(item._animation)
        self._app.processEvents()
        self.assertGreaterEqual(item.pulse_level, 0.0)

        item.stop_pulse()
        from PySide6.QtCore import QAbstractAnimation
        self.assertEqual(item._animation.state(), QAbstractAnimation.State.Stopped)
        self.assertEqual(item.pulse_level, 0.0)

    def test_pulse_again_after_animation_finished(self) -> None:
        # Regressão: com DeleteWhenStopped o 2º pulso no mesmo sistema, depois
        # do 1º terminar, chamava stop() num objeto C++ apagado (RuntimeError),
        # travando o feed e repetindo os pulsos a cada segundo.
        import time

        from PySide6.QtCore import QAbstractAnimation
        scene, _ = self._scene()
        item = scene.node_item(103)
        self.assertTrue(scene.pulse(103, duration_ms=120))
        deadline = time.monotonic() + 3
        while (item._animation.state() != QAbstractAnimation.State.Stopped
               and time.monotonic() < deadline):
            self._app.processEvents()
            time.sleep(0.01)
        self._app.processEvents()
        self.assertEqual(item._animation.state(), QAbstractAnimation.State.Stopped)

        self.assertTrue(scene.pulse(103, duration_ms=5000))   # não pode levantar
        self.assertEqual(item._animation.state(), QAbstractAnimation.State.Running)
        item.stop_pulse()

    def test_pulse_unknown_system_returns_false(self) -> None:
        scene, _ = self._scene()
        self.assertFalse(scene.pulse(9999))

    def test_reduced_motion_uses_static_pulse(self) -> None:
        scene, _ = self._scene()
        scene.set_reduced_motion(True)
        self.assertTrue(scene.pulse(103))
        item = scene.node_item(103)
        self.assertAlmostEqual(item.pulse_level, 0.65, places=3)
        # some depois do tempo configurado (sem animação)
        self.assertTrue(scene._static_pulse_timer.isActive())
        scene._static_pulse_timer.stop()
        scene._clear_static_pulse()
        self.assertEqual(item.pulse_level, 0.0)

    def test_select_is_single_selection(self) -> None:
        scene, _ = self._scene()
        scene.select(103)
        self.assertTrue(scene.node_item(103).isSelected())
        self.assertFalse(scene.node_item(102).isSelected())
        scene.select(None)
        self.assertFalse(scene.node_item(103).isSelected())

    def test_set_zoom_updates_lod_on_items(self) -> None:
        scene, _ = self._scene()
        scene.set_zoom(0.2)  # abaixo do limite de arestas
        scene.set_zoom(2.0)
        item = scene.node_item(102)
        self.assertEqual(item._zoom, 2.0)


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MapViewTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)

        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

        self.database, self.data = make_map_data(base)

        from eve_intel.map.scene import MapScene
        from eve_intel.map.view import MapView

        self.scene = MapScene()
        self.scene.rebuild(self.data)
        self.view = MapView(self.scene)
        self.view.resize(800, 600)
        self.view.show()

    def tearDown(self) -> None:
        self.database.close()

    def test_auto_fit_until_user_zooms(self) -> None:
        # o 1º fit acontece com a área ainda minúscula; o resize reenquadra
        self.assertTrue(self.view.auto_fit)
        self.view.resize(400, 300)
        self._app.processEvents()
        small = self.view.zoom
        self.view.resize(1200, 900)
        self._app.processEvents()
        self.assertGreater(self.view.zoom, small)
        # depois de um zoom do usuário, o resize não mexe no enquadramento
        self.view.zoom_in()
        self.assertFalse(self.view.auto_fit)
        chosen = self.view.zoom
        self.view.resize(500, 400)
        self._app.processEvents()
        self.assertEqual(self.view.zoom, chosen)
        self.view.fit_to_bounds()                # "Ajustar" volta ao automático
        self.assertTrue(self.view.auto_fit)

    def test_wheel_zoom_is_clamped(self) -> None:
        for _ in range(50):
            self.view.zoom_in()
        self.assertLessEqual(self.view.zoom, 8.0)
        for _ in range(200):
            self.view.zoom_out()
        self.assertGreaterEqual(self.view.zoom, 0.08)

    def test_fit_to_bounds_sets_scene_rect_and_zoom(self) -> None:
        self.view.fit_to_bounds()
        self.assertGreater(self.view.zoom, 0.0)

    def test_context_menu_actions_emit_signals(self) -> None:
        item = self.scene.node_item(101)
        menu = self.view._build_node_menu(item)
        actions = menu.actions()
        self.assertEqual(len(actions), 3)

        signals = (
            self.view.set_home_requested,
            self.view.open_in_dotlan_requested,
            self.view.copy_name_requested,
        )
        for action, signal in zip(actions, signals, strict=True):
            received: list[int] = []
            signal.connect(received.append)
            action.trigger()
            self.assertEqual(received, [101], f"acao {action.text()}")

    def test_node_item_at_resolves_node_and_home_star(self) -> None:
        self.view.fit_to_bounds()
        self._app.processEvents()

        def viewport_point(scene_point):
            """Coordenadas da viewport (o que `event.pos()` entrega): a cadeia
            frame → viewport, não `mapFromScene` puro (que devolve frame)."""
            return self.view.viewport().mapFrom(
                self.view, self.view.mapFromScene(scene_point)
            )

        item = self.scene.node_item(102)
        view_pos = viewport_point(item.scenePos())
        self.assertIs(self.view._node_item_at(view_pos), item)

        home_star = self.scene._home_star
        star_pos = viewport_point(
            home_star.mapToScene(home_star.boundingRect().center())
        )
        self.assertIs(self.view._node_item_at(star_pos), self.scene.node_item(101))

    def test_node_click_emits_activated(self) -> None:
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtWidgets import QGraphicsSceneMouseEvent

        item = self.scene.node_item(102)
        received: list[int] = []
        item.activated.connect(received.append)

        # o framework entrega QGraphicsSceneMouseEvent a QGraphicsItem
        event = QGraphicsSceneMouseEvent(QEvent.Type.GraphicsSceneMousePress)
        event.setButton(Qt.MouseButton.LeftButton)
        event.setButtons(Qt.MouseButton.LeftButton)
        item.mousePressEvent(event)
        self.assertEqual(received, [102])


if __name__ == "__main__":
    unittest.main()
