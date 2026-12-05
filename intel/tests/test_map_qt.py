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
from eve_intel.map.boxlayout import BOX_H, BOX_W, box_layout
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


def k4_data() -> MapData:
    """Quatro sistemas com stargate entre todos (K4): faces e tracejados."""
    from eve_intel.map.renderer import LayoutNode

    ids = [101, 102, 103, 104]
    systems = {
        system_id: LayoutNode(
            system_id=system_id,
            name=f"S{system_id}",
            region_id=10000001,
            x=float(index * 10),
            y=float(index * 7),
            security=-0.2,
            distance=index,
            is_home=system_id == 101,
        )
        for index, system_id in enumerate(ids)
    }
    gates = tuple(
        (a, b) for index, a in enumerate(ids) for b in ids[index + 1:]
    )
    return MapData.from_dict(
        home_id=101,
        home_region_id=10000001,
        systems=systems,
        gates=gates,
    )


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

    def test_rebuild_creates_nodes_edges_and_home(self) -> None:
        scene, layout = self._scene()
        self.assertEqual(scene.node_count, len(layout.nodes))
        self.assertEqual(scene.edge_count, len(layout.edges))
        # proximidade 0-5 + folga 2 → 101..107 + 201 (dist 7) = 8 nós; 7 arestas
        self.assertEqual(scene.node_count, 8)
        self.assertEqual(scene.edge_count, 7)
        home = scene.node_item(101)
        self.assertIsNotNone(home)
        self.assertTrue(home.is_home)
        self.assertEqual(home.childItems(), [])   # sem item filho

    def test_box_border_uses_security_color_and_grey_without_route(self) -> None:
        from eve_intel.map import styles

        scene, _ = self._scene()
        self.assertEqual(
            scene.node_item(102)._border_color().getRgb()[:3],
            styles.security_color(0.8),
        )
        self.assertEqual(
            scene.node_item(106)._border_color().getRgb()[:3],
            styles.security_color(-0.1),
        )
        self.assertAlmostEqual(
            scene.node_item(102)._border_width(), styles.BOX_BORDER_WIDTH
        )
        scene.set_mode(MODE_REGIAO, self.data, max_jumps=5)
        isolated = scene.node_item(300)
        self.assertIsNotNone(isolated)
        self.assertEqual(
            isolated._border_color().getRgb()[:3],
            styles.COLOR_UNREACHABLE,
            "sem rota: borda cinza",
        )

    def test_detail_line_shows_jumps_and_security(self) -> None:
        from eve_intel.map import styles

        scene, _ = self._scene()
        self.assertEqual(scene.node_item(102)._detail, "1j · 0.8")
        self.assertEqual(scene.node_item(101)._detail, "home · 0.9")
        self.assertEqual(
            scene.node_item(101)._detail_color().getRgb()[:3], styles.COLOR_HOME
        )
        self.assertEqual(
            scene.node_item(102)._detail_color().getRgb()[:3],
            styles.COLOR_LABEL_JUMPS,
        )
        scene.set_mode(MODE_REGIAO, self.data, max_jumps=5)
        self.assertEqual(
            scene.node_item(300)._detail, "? · ?", "sem rota e sem segurança"
        )

    def test_box_texts_fit_without_elision(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QFont, QFontMetricsF

        from eve_intel.map import styles

        detail_font = QFont()
        detail_font.setPixelSize(styles.BOX_JUMPS_FONT)
        detail_metrics = QFontMetricsF(detail_font)
        for text in ("home · -0.9", "16j · -1.0"):
            self.assertEqual(
                detail_metrics.elidedText(
                    text, Qt.TextElideMode.ElideRight, styles.BOX_TEXT_WIDTH
                ),
                text,
            )

        half_h = BOX_H / 2.0
        boxes = []
        for size, bold, center_y in (
            (styles.BOX_NAME_FONT, True, styles.BOX_NAME_Y),
            (styles.BOX_JUMPS_FONT, False, styles.BOX_JUMPS_Y),
        ):
            font = QFont()
            font.setPixelSize(size)
            font.setBold(bold)
            metrics = QFontMetricsF(font)
            baseline = center_y + (metrics.ascent() - metrics.descent()) / 2.0
            top = baseline - metrics.ascent()
            bottom = baseline + metrics.descent()
            self.assertGreaterEqual(top, -half_h)   # dentro da caixa
            self.assertLessEqual(bottom, half_h)
            boxes.append((top, bottom))
        self.assertLessEqual(boxes[0][1], boxes[1][0], "linhas não se sobrepõem")

    def test_selection_and_hover_highlight_the_box(self) -> None:
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QGraphicsSceneHoverEvent

        from eve_intel.map import styles

        scene, _ = self._scene()
        item = scene.node_item(102)
        scene.select(102)
        self.assertEqual(
            item._border_color().getRgb()[:3], styles.COLOR_SELECT_RING
        )
        self.assertAlmostEqual(item._border_width(), styles.BOX_SELECT_WIDTH)

        scene.select(None)
        event = QGraphicsSceneHoverEvent(QEvent.Type.GraphicsSceneHoverEnter)
        item.hoverEnterEvent(event)
        self.assertEqual(
            item._border_color().getRgb()[:3], styles.COLOR_HOVER_RING
        )
        self.assertAlmostEqual(item._border_width(), styles.BOX_HOVER_WIDTH)

    def test_home_box_has_golden_border(self) -> None:
        from eve_intel.map import styles

        scene, _ = self._scene()
        home = scene.node_item(101)
        other = next(
            item for item in scene._nodes.values() if not item.is_home
        )
        self.assertEqual(
            home._border_color().getRgb()[:3], styles.COLOR_HOME, "borda do home"
        )
        self.assertAlmostEqual(home._border_width(), styles.BOX_HOME_BORDER_WIDTH)
        self.assertGreater(home._border_width(), other._border_width())
        self.assertEqual(home.childItems(), [])
        self.assertFalse(hasattr(scene, "_home_star"))

    def test_rebuild_is_repeatable_without_leaking_items(self) -> None:
        scene, _ = self._scene()
        first = scene.node_count
        scene.rebuild(self.data)
        self.assertEqual(scene.node_count, first)
        # nós + linhas de stargate (o home não tem item filho)
        self.assertEqual(len(scene.items()), first + scene.edge_count)

    def test_each_node_sits_at_a_box_layout_position(self) -> None:
        from PySide6.QtCore import QPointF

        scene, layout = self._scene()
        positions = box_layout(layout)
        self.assertEqual(len(positions), len(layout.nodes))
        for item in scene._nodes.values():
            expected = QPointF(*positions[item.system_id])
            self.assertAlmostEqual(item.pos().x(), expected.x())
            self.assertAlmostEqual(item.pos().y(), expected.y())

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
        from eve_intel.map import styles

        scene, _ = self._scene()
        scene.set_reduced_motion(True)
        self.assertTrue(scene.pulse(103))
        item = scene.node_item(103)
        self.assertAlmostEqual(item.pulse_level, 0.65, places=3)
        self.assertEqual(item._fill_color().getRgb()[:3], styles.COLOR_BOX_PULSE)
        # some depois do tempo configurado (sem animação)
        self.assertTrue(scene._static_pulse_timer.isActive())
        scene._static_pulse_timer.stop()
        scene._clear_static_pulse()
        self.assertEqual(item.pulse_level, 0.0)
        self.assertEqual(item._fill_color().getRgb()[:3], styles.COLOR_BOX)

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

    def test_box_shape_covers_the_border(self) -> None:
        from PySide6.QtCore import QPointF

        scene, _ = self._scene()
        item = scene.node_item(102)
        local = QPointF(BOX_W / 2.0 - 3.0, 0.0)
        self.assertTrue(item.shape().contains(local))

    def test_scene_rect_covers_the_boxes_and_the_pulse_ring(self) -> None:
        from eve_intel.map import styles

        scene, layout = self._scene()
        rect = scene.sceneRect()
        pulse = styles.BOX_PULSE_START + styles.BOX_PULSE_SPREAD
        for node in layout.nodes:
            item = scene.node_item(node.system_id)
            box = item.mapToScene(item.shape().boundingRect()).boundingRect()
            ring = box.adjusted(-pulse, -pulse, pulse, pulse)
            self.assertTrue(rect.contains(box), f"sistema {node.system_id} fora")
            self.assertTrue(rect.contains(ring), f"pulso {node.system_id} fora")

    def test_one_straight_line_per_stargate(self) -> None:
        from PySide6.QtCore import QPointF

        data = k4_data()
        from eve_intel.map.scene import MapScene

        scene = MapScene()
        layout = scene.rebuild(data)
        positions = box_layout(layout)
        self.assertEqual(scene.edge_count, len(data.gates))
        for line in scene._edges:
            self.assertEqual(line.line().p1(), QPointF(*positions[line.from_id]))
            self.assertEqual(line.line().p2(), QPointF(*positions[line.to_id]))
        pairs = {(edge.from_id, edge.to_id) for edge in scene._edges}
        self.assertEqual(pairs, {(a, b) for a, b in data.gates})

    def test_gate_lines_do_not_steal_click_hover_or_menu(self) -> None:
        scene, _ = self._scene()
        self.assertTrue(scene._edges)
        for item in scene._edges:
            self.assertFalse(item.acceptedMouseButtons())
            self.assertFalse(item.acceptHoverEvents())

    def test_gate_lines_are_thin_straight_and_below_boxes(self) -> None:
        from PySide6.QtCore import Qt

        from eve_intel.map import styles

        scene, _ = self._scene()
        node = scene.node_item(101)
        self.assertTrue(scene._edges)
        for line in scene._edges:
            pen = line.pen()
            self.assertTrue(pen.isCosmetic())
            self.assertLessEqual(pen.widthF(), 1.5)
            self.assertEqual(pen.style(), Qt.PenStyle.SolidLine)
            self.assertEqual(pen.color().getRgb()[:3], styles.COLOR_EDGE)
            self.assertLess(line.zValue(), node.zValue())

    def test_background_is_plain_without_sky_or_hex_grid(self) -> None:
        from eve_intel.map import styles

        scene, _ = self._scene()
        self.assertEqual(
            scene.backgroundBrush().color().getRgb()[:3], styles.COLOR_BACKGROUND
        )
        self.assertFalse(hasattr(scene, "_stars"))
        self.assertFalse(hasattr(scene, "_paint_hex_grid"))

    def test_pulse_ring_stays_inside_the_bounding_rect(self) -> None:
        from PySide6.QtCore import QRectF

        from eve_intel.map import styles

        scene, _ = self._scene()
        item = scene.node_item(103)
        spread = styles.BOX_PULSE_START + styles.BOX_PULSE_SPREAD
        outer_ring = QRectF(
            -BOX_W / 2.0 - spread,
            -BOX_H / 2.0 - spread,
            BOX_W + spread * 2.0,
            BOX_H + spread * 2.0,
        )
        self.assertTrue(item.boundingRect().contains(outer_ring))
        # o anel começa colado na caixa e expande conforme o nível cai
        self.assertGreater(
            item._pulse_ring_rect(0.0).width(),
            item._pulse_ring_rect(1.0).width(),
        )

    def test_pulse_paints_the_box_reddish(self) -> None:
        from eve_intel.map import styles

        scene, _ = self._scene()
        item = scene.node_item(103)
        self.assertEqual(item._fill_color().getRgb()[:3], styles.COLOR_BOX)
        item.set_pulse_level(0.6)
        self.assertEqual(item._fill_color().getRgb()[:3], styles.COLOR_BOX_PULSE)
        item.stop_pulse()
        self.assertEqual(item._fill_color().getRgb()[:3], styles.COLOR_BOX)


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
        self.view.close()
        self.view.deleteLater()
        self._app.processEvents()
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

    def _send_wheel(self, delta: int) -> None:
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent

        event = QWheelEvent(
            QPointF(10.0, 10.0),
            QPointF(10.0, 10.0),
            QPoint(),
            QPoint(0, delta),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        self._app.sendEvent(self.view.viewport(), event)

    def test_zoom_buttons_scale_from_current_zoom(self) -> None:
        # o "Zoom +" multiplica o zoom atual por 1,25 (não por zoom * fator).
        for start in (0.75, 1.0, 2.0):
            self.view.set_zoom(start, absolute=True)
            self.view.zoom_in()
            self.assertAlmostEqual(self.view.zoom, start * 1.25)
            self.assertAlmostEqual(self.view.transform().m11(), start * 1.25)
            self.view.zoom_out()
            self.assertAlmostEqual(self.view.zoom, start)
            self.assertAlmostEqual(self.view.transform().m11(), start)

    def test_wheel_notch_uses_factor_per_click(self) -> None:
        from eve_intel.map import styles

        self.view.set_zoom(1.0, absolute=True)
        self._send_wheel(120)
        self.assertAlmostEqual(self.view.zoom, styles.ZOOM_WHEEL_FACTOR)
        self.assertAlmostEqual(
            self.view.transform().m11(), styles.ZOOM_WHEEL_FACTOR
        )
        self._send_wheel(-120)
        self.assertAlmostEqual(self.view.zoom, 1.0)
        self.assertAlmostEqual(self.view.transform().m11(), 1.0)

    def test_wheel_fractional_delta_is_proportional(self) -> None:
        from eve_intel.map import styles

        self.view.set_zoom(1.0, absolute=True)
        self._send_wheel(15)
        self.assertAlmostEqual(
            self.view.zoom, styles.ZOOM_WHEEL_FACTOR ** (15.0 / 120.0)
        )
        self.assertAlmostEqual(self.view.transform().m11(), self.view.zoom)

    def test_fit_to_bounds_sets_scene_rect_and_zoom(self) -> None:
        self.view.fit_to_bounds()
        self.assertGreater(self.view.zoom, 0.0)

    def test_fit_real_region_keeps_min_zoom_and_shows_home(self) -> None:
        from eve_intel.map import styles
        from eve_intel.map.scene import MapScene
        from eve_intel.map.view import MapView
        from tests.test_map_boxlayout import build_layout, load_region

        layout = build_layout(load_region())
        scene = MapScene()
        scene.rebuild(self.data, layout)
        view = MapView(scene)
        try:
            view.resize(800, 500)
            view.show()
            self._app.processEvents()
            view.fit_to_bounds()
            self._app.processEvents()

            self.assertGreaterEqual(view.zoom, styles.MIN_FIT_ZOOM)
            home = scene.node_item(layout.home_id)
            self.assertIsNotNone(home)
            viewport = view.viewport().rect()
            point = view.mapFromScene(home.scenePos())
            # o home pode ficar perto da borda do enquadramento em caixas; o
            # importante é que ele esteja visível no mapa ajustado.
            self.assertTrue(viewport.contains(point), f"home em {point}")
        finally:
            view.close()
            view.deleteLater()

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

    def test_node_item_at_resolves_node_and_home(self) -> None:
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

        home = self.scene.node_item(101)
        self.assertIs(self.view._node_item_at(viewport_point(home.scenePos())), home)

    def test_node_item_at_ignores_the_gate_line_below(self) -> None:
        from PySide6.QtCore import QPointF

        self.view.fit_to_bounds()
        self._app.processEvents()

        line = next(
            (edge for edge in self.scene._edges if 101 in (edge.from_id, edge.to_id)),
            None,
        )
        self.assertIsNotNone(line)
        other_id = line.to_id if line.from_id == 101 else line.from_id
        home = self.scene.node_item(101)
        other = self.scene.node_item(other_id)
        direction = other.pos() - home.pos()
        length = (direction.x() ** 2 + direction.y() ** 2) ** 0.5
        # a 10 unidades do centro, sob a linha do stargate, mas na caixa do home
        point = home.pos() + QPointF(
            direction.x() / length * 10.0,
            direction.y() / length * 10.0,
        )
        view_pos = self.view.viewport().mapFrom(
            self.view, self.view.mapFromScene(point)
        )
        self.assertIs(self.view._node_item_at(view_pos), home)

    def test_click_on_box_emits_activated_once(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        self.view.fit_to_bounds()
        self._app.processEvents()
        item = self.scene.node_item(102)
        pos = self.view.viewport().mapFrom(
            self.view, self.view.mapFromScene(item.scenePos())
        )
        received: list[int] = []
        self.scene.system_activated.connect(received.append)
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self._app.processEvents()
        self.assertEqual(received, [102], "um clique = um sinal")

    def test_click_on_box_over_a_gate_line_still_activates_once(self) -> None:
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtTest import QTest

        self.view.fit_to_bounds()
        self._app.processEvents()
        line = next(edge for edge in self.scene._edges if 101 in (edge.from_id, edge.to_id))
        other_id = line.to_id if line.from_id == 101 else line.from_id
        home = self.scene.node_item(101)
        other = self.scene.node_item(other_id)
        direction = other.pos() - home.pos()
        length = (direction.x() ** 2 + direction.y() ** 2) ** 0.5
        point = home.pos() + QPointF(
            direction.x() / length * 10.0,
            direction.y() / length * 10.0,
        )
        pos = self.view.viewport().mapFrom(
            self.view, self.view.mapFromScene(point)
        )
        received: list[int] = []
        self.scene.system_activated.connect(received.append)
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self._app.processEvents()
        self.assertEqual(received, [101])


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MapViewNearestTest(unittest.TestCase):
    """Alvo por clique/hover/contexto: caixa ou sistema a até 40 px de tela.

    A cena sintética tem caixas em x = 0 (id 1), 100 (id 2) e 300 (id 3),
    com y = 0; a view recebe zoom explícito para provar que o alcance é em
    pixels de tela, não em unidades de cena.
    """

    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        from eve_intel.map.items import SystemNodeItem
        from eve_intel.map.renderer import LayoutNode
        from eve_intel.map.scene import MapScene
        from eve_intel.map.view import MapView

        self._app = QApplication.instance() or QApplication([])
        self.scene = MapScene()
        self.items: dict[int, object] = {}
        for system_id, x in ((1, 0.0), (2, 100.0), (3, 300.0)):
            node = LayoutNode(
                system_id=system_id,
                name=f"S{system_id}",
                region_id=1,
                x=0.0,
                y=0.0,
                security=0.9,
                distance=system_id,
                is_home=system_id == 1,
            )
            item = SystemNodeItem(node, (x, 0.0))
            self.scene.addItem(item)
            self.scene._nodes[system_id] = item
            self.items[system_id] = item
        self.scene.setSceneRect(-160.0, -120.0, 620.0, 240.0)
        self.view = MapView(self.scene)
        self.view.resize(800, 600)
        self.view.auto_fit = False
        self.view.show()
        self._app.processEvents()
        self.received: list[int] = []
        self.scene.system_activated.connect(self.received.append)

    def tearDown(self) -> None:
        self.view.close()
        self.view.deleteLater()

    def _set_zoom(self, zoom: float, center_x: float = 0.0) -> None:
        from PySide6.QtCore import QPointF

        self.view.resetTransform()
        self.view.scale(zoom, zoom)
        self.view.centerOn(QPointF(center_x, 0.0))
        self._app.processEvents()

    def _viewport_point(self, scene_point):
        return self.view.viewport().mapFrom(
            self.view, self.view.mapFromScene(scene_point)
        )

    def _click(self, scene_point) -> list[int]:
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        self.received.clear()
        QTest.mouseClick(
            self.view.viewport(),
            Qt.MouseButton.LeftButton,
            pos=self._viewport_point(scene_point),
        )
        self._app.processEvents()
        return list(self.received)

    def test_click_within_40_px_activates_the_nearest_at_any_zoom(self) -> None:
        from PySide6.QtCore import QPointF

        for zoom in (0.75, 1.0, 2.0):
            self._set_zoom(zoom)
            # 30 px de tela à esquerda da caixa 1 (que termina em x = -46)
            point = QPointF(-46.0 - 30.0 / zoom, 0.0)
            self.assertEqual(self._click(point), [1], f"zoom {zoom}")

    def test_click_beyond_40_px_activates_nothing_at_any_zoom(self) -> None:
        from PySide6.QtCore import QPointF

        for zoom in (0.75, 1.0, 2.0):
            self._set_zoom(zoom)
            # 45 px de tela à esquerda da caixa 1; id 2 está longe demais
            point = QPointF(-46.0 - 45.0 / zoom, 0.0)
            self.assertEqual(self._click(point), [], f"zoom {zoom}")

    def test_between_two_boxes_the_nearest_wins(self) -> None:
        from PySide6.QtCore import QPointF

        # caixa 1 termina em x = 46; caixa 2 começa em x = 54
        for zoom in (0.75, 1.0, 2.0):
            self._set_zoom(zoom)
            self.assertEqual(self._click(QPointF(48.0, 0.0)), [1], f"zoom {zoom}")
            self.assertEqual(self._click(QPointF(52.0, 0.0)), [2], f"zoom {zoom}")

    def test_click_on_the_box_emits_once(self) -> None:
        from PySide6.QtCore import QPointF

        self._set_zoom(1.0)
        self.assertEqual(self._click(QPointF(100.0, 0.0)), [2])

    def test_drag_does_not_activate(self) -> None:
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtTest import QTest

        self._set_zoom(1.0)
        start = self._viewport_point(QPointF(-76.0, 0.0))   # 30 px à esquerda
        end = start + QPoint(30, 0)
        self.received.clear()
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(self.view.viewport(), end)
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=end)
        self._app.processEvents()
        self.assertEqual(self.received, [])

    def test_hover_highlights_the_near_box_and_uses_a_hand_cursor(self) -> None:
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtTest import QTest

        self._set_zoom(1.0)
        far = self._viewport_point(QPointF(-150.0, 0.0))
        QTest.mouseMove(self.view.viewport(), far)
        self._app.processEvents()
        self.assertFalse(self.items[1]._hover)

        near = self._viewport_point(QPointF(-66.0, 0.0))   # 20 px à esquerda
        QTest.mouseMove(self.view.viewport(), near)
        self._app.processEvents()
        self.assertTrue(self.items[1]._hover)
        self.assertEqual(
            self.view.viewport().cursor().shape(), Qt.CursorShape.PointingHandCursor
        )
        self.assertEqual(
            self.view.cursor().shape(), Qt.CursorShape.PointingHandCursor
        )

        QTest.mouseMove(self.view.viewport(), far)
        self._app.processEvents()
        self.assertFalse(self.items[1]._hover)
        self.assertEqual(
            self.view.viewport().cursor().shape(), Qt.CursorShape.OpenHandCursor
        )

    def test_hover_clears_when_leaving_the_map(self) -> None:
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtTest import QTest

        self._set_zoom(1.0)
        far = self._viewport_point(QPointF(-150.0, 0.0))
        QTest.mouseMove(self.view.viewport(), far)
        self._app.processEvents()
        near = self._viewport_point(QPointF(-66.0, 0.0))
        QTest.mouseMove(self.view.viewport(), near)
        self._app.processEvents()
        self.assertTrue(self.items[1]._hover)

        self.view.leaveEvent(QEvent(QEvent.Type.Leave))
        self._app.processEvents()
        self.assertFalse(self.items[1]._hover)

    def test_context_menu_near_a_box_targets_that_system(self) -> None:
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QContextMenuEvent

        class FakeMenu:
            def exec(self, *args) -> None:
                pass

        self._set_zoom(1.0)
        opened: list[int] = []

        def build_menu(item):
            opened.append(item.system_id)
            return FakeMenu()

        self.view._build_node_menu = build_menu
        pos = self._viewport_point(QPointF(-66.0, 0.0))   # 20 px à esquerda
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, QPoint(0, 0))
        self.view.contextMenuEvent(event)
        self.assertEqual(opened, [1])


if __name__ == "__main__":
    unittest.main()
