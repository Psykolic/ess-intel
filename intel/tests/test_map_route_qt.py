"""Rota destacada na cena: seleção, avistamento, expiração e rebuild."""

from __future__ import annotations

import importlib.util
import os
import unittest
from datetime import datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.map.data import MapData
from eve_intel.map.renderer import LayoutNode

HAS_QT = importlib.util.find_spec("PySide6") is not None

NOW = datetime(2026, 12, 5, 12, 0, 0)


def route_data() -> MapData:
    """1(home)-2-3-4-5, com 4 ligado também a 3: dois caminhos de 5 a 1."""
    systems = {
        system_id: LayoutNode(
            system_id=system_id,
            name=f"S{system_id}",
            region_id=1,
            x=float(system_id * 10),
            y=float(system_id * 7),
            security=0.5,
            distance=system_id - 1,
            is_home=system_id == 1,
        )
        for system_id in (1, 2, 3, 4, 5)
    }
    return MapData.from_dict(
        home_id=1,
        home_region_id=1,
        systems=systems,
        gates=((1, 2), (1, 3), (2, 4), (3, 4), (4, 5)),
    )


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MapSceneRouteTest(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])
        self.data = route_data()

    def _scene(self, *, now=None):
        from eve_intel.map.scene import MapScene

        scene = MapScene(now=now)
        scene.set_expiry_minutes(30)
        return scene

    def test_sighting_draws_the_route_to_the_home(self) -> None:
        scene = self._scene(now=lambda: NOW)
        scene.rebuild(self.data)
        scene.set_sighting(5, NOW)

        self.assertEqual(scene.route_path, (5, 4, 2, 1))
        self.assertEqual(scene.route_count, 3)
        self.assertEqual(scene.edge_count, len(self.data.gates), "stargates intactos")

    def test_route_lines_are_cosmetic_between_gates_and_boxes(self) -> None:
        from eve_intel.map import styles

        scene = self._scene(now=lambda: NOW)
        scene.rebuild(self.data)
        scene.set_sighting(5, NOW)

        self.assertTrue(scene._route_items)
        for item in scene._route_items:
            pen = item.pen()
            self.assertTrue(pen.isCosmetic())
            self.assertAlmostEqual(pen.widthF(), styles.ROUTE_LINE_WIDTH)
            self.assertEqual(
                pen.color().getRgb()[:3], styles.COLOR_ROUTE_SIGHTING
            )
            self.assertGreater(item.zValue(), styles.Z_EDGE)
            self.assertLess(item.zValue(), styles.Z_NODE)

    def test_selection_has_priority_and_deselect_returns_to_sighting(self) -> None:
        from eve_intel.map import styles

        scene = self._scene(now=lambda: NOW)
        scene.rebuild(self.data)
        scene.set_sighting(5, NOW)

        scene.select(2)
        self.assertEqual(scene.route_path, (2, 1), "rota da seleção")
        self.assertTrue(scene.node_item(2).isSelected())
        for item in scene._route_items:
            self.assertEqual(
                item.pen().color().getRgb()[:3], styles.COLOR_ROUTE_SELECT
            )

        scene.select(None)
        self.assertEqual(scene.route_path, (5, 4, 2, 1), "volta ao avistamento")
        for item in scene._route_items:
            self.assertEqual(
                item.pen().color().getRgb()[:3], styles.COLOR_ROUTE_SIGHTING
            )

    def test_expired_sighting_removes_the_route_with_injected_clock(self) -> None:
        clock = [NOW]
        scene = self._scene(now=lambda: clock[0])
        scene.rebuild(self.data)
        scene.set_sighting(5, NOW)

        clock[0] = NOW + timedelta(minutes=30)
        self.assertTrue(scene.refresh_sighting(), "no limite ainda vale")
        self.assertEqual(scene.route_path, (5, 4, 2, 1))

        clock[0] = NOW + timedelta(minutes=30, seconds=1)
        self.assertFalse(scene.refresh_sighting())
        self.assertEqual(scene.route_path, ())
        self.assertEqual(scene.route_count, 0)

    def test_old_sighting_does_not_draw_at_set_time(self) -> None:
        scene = self._scene(now=lambda: NOW)
        scene.rebuild(self.data)
        scene.set_sighting(5, NOW - timedelta(minutes=31))
        self.assertEqual(scene.route_path, ())

    def test_newer_sighting_replaces_the_route(self) -> None:
        scene = self._scene(now=lambda: NOW)
        scene.rebuild(self.data)
        scene.set_sighting(5, NOW - timedelta(minutes=5))
        self.assertEqual(scene.route_path, (5, 4, 2, 1))

        scene.set_sighting(3, NOW)
        self.assertEqual(scene.route_path, (3, 1))

    def test_route_survives_rebuild_and_keeps_the_selection(self) -> None:
        scene = self._scene(now=lambda: NOW)
        scene.rebuild(self.data)
        scene.set_sighting(5, NOW)
        scene.select(4)

        scene.rebuild(self.data)
        self.assertTrue(scene.node_item(4).isSelected(), "seleção preservada")
        self.assertEqual(scene.route_path, (4, 2, 1))
        self.assertEqual(scene.route_count, 2)

    def test_sighting_before_the_layout_is_ready_is_drawn_on_rebuild(self) -> None:
        scene = self._scene(now=lambda: NOW)
        scene.set_sighting(5, NOW)
        self.assertEqual(scene.route_path, ())

        scene.rebuild(self.data)
        self.assertEqual(scene.route_path, (5, 4, 2, 1))

    def test_target_outside_the_layout_has_no_route(self) -> None:
        scene = self._scene(now=lambda: NOW)
        scene.rebuild(self.data)
        scene.set_sighting(99, NOW)
        self.assertEqual(scene.route_path, ())
        self.assertEqual(scene.route_count, 0)


if __name__ == "__main__":
    unittest.main()
