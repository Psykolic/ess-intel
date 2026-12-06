"""Fundo do mapa (nebulosa + holograma tático): cache, determinismo e anéis."""

from __future__ import annotations

import importlib.util
import math
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eve_intel.map import styles

HAS_QT = importlib.util.find_spec("PySide6") is not None


def _lit(image, x: int, y: int, radius: int = 3) -> bool:
    """Algum pixel na vizinhança saiu do preto (traço anti-serrilhado)."""
    for py in range(max(0, y - radius), min(image.height(), y + radius + 1)):
        for px in range(max(0, x - radius), min(image.width(), x + radius + 1)):
            if image.pixelColor(px, py).value() > 0:
                return True
    return False


def _ring_point(home, radius=None, angle_deg: float = 20.0):
    from PySide6.QtCore import QPointF

    radius = radius if radius is not None else styles.BACKGROUND_RING_RADII[0]
    angle = math.radians(angle_deg)
    return QPointF(
        home.x() + radius * math.cos(angle),
        home.y() + radius * math.sin(angle),
    )


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class BackgroundPixmapTest(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        self._app = QApplication.instance() or QApplication([])

    def test_same_size_reuses_the_cached_pixmap(self) -> None:
        from PySide6.QtCore import QSize

        from eve_intel.map.background import MapBackground

        background = MapBackground()
        first = background.pixmap_for(QSize(320, 200), 1.0)
        again = background.pixmap_for(QSize(320, 200), 1.0)
        self.assertIs(first, again)
        self.assertEqual(background.generation, 1)

    def test_resize_and_dpr_rebuild_the_cache(self) -> None:
        from PySide6.QtCore import QSize

        from eve_intel.map.background import MapBackground

        background = MapBackground()
        background.pixmap_for(QSize(320, 200), 1.0)
        background.pixmap_for(QSize(320, 200), 1.0)
        self.assertEqual(background.generation, 1)

        background.pixmap_for(QSize(400, 200), 1.0)
        self.assertEqual(background.generation, 2)

        hidpi = background.pixmap_for(QSize(400, 200), 2.0)
        self.assertEqual(background.generation, 3)
        self.assertAlmostEqual(hidpi.devicePixelRatio(), 2.0)

    def test_two_generations_are_identical(self) -> None:
        from PySide6.QtGui import QImage

        from eve_intel.map.background import build_background_pixmap

        def pixels(pixmap):
            image = pixmap.toImage().convertToFormat(
                QImage.Format.Format_ARGB32
            )
            return bytes(image.constBits())

        first = build_background_pixmap(320, 200, 1.0)
        second = build_background_pixmap(320, 200, 1.0)
        self.assertEqual(pixels(first), pixels(second))

    def test_home_rings_move_with_the_home(self) -> None:
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QImage, QPainter

        from eve_intel.map.background import draw_home_rings

        def paint(home: QPointF) -> QImage:
            image = QImage(800, 600, QImage.Format.Format_ARGB32)
            image.fill(QColor(0, 0, 0, 255))
            painter = QPainter(image)
            draw_home_rings(painter, home)
            painter.end()
            return image

        left = QPointF(200.0, 300.0)
        right = QPointF(500.0, 300.0)
        left_point = _ring_point(left)
        right_point = _ring_point(right)

        left_image = paint(left)
        self.assertTrue(_lit(left_image, int(left_point.x()), int(left_point.y())))
        self.assertFalse(
            _lit(left_image, int(right_point.x()), int(right_point.y()))
        )

        right_image = paint(right)
        self.assertTrue(
            _lit(right_image, int(right_point.x()), int(right_point.y()))
        )
        self.assertFalse(
            _lit(right_image, int(left_point.x()), int(left_point.y()))
        )


def _map_data():
    from eve_intel.map.data import MapData
    from eve_intel.map.renderer import LayoutNode

    systems = {
        system_id: LayoutNode(
            system_id=system_id,
            name=f"S{system_id}",
            region_id=1,
            x=float(index * 40),
            y=0.0,
            security=0.9,
            distance=index,
            is_home=system_id == 1,
        )
        for index, system_id in enumerate((1, 2, 3))
    }
    return MapData.from_dict(
        home_id=1,
        home_region_id=1,
        systems=systems,
        gates=((1, 2), (2, 3)),
    )


@unittest.skipUnless(HAS_QT, "PySide6 ausente")
class MapViewBackgroundTest(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        from eve_intel.map.scene import MapScene
        from eve_intel.map.view import MapView

        self._app = QApplication.instance() or QApplication([])
        self.scene = MapScene()
        self.scene.rebuild(_map_data())
        self.view = MapView(self.scene)
        self.view.resize(800, 600)
        self.view.show()
        self._app.processEvents()

    def tearDown(self) -> None:
        self.view.close()
        self.view.deleteLater()
        self._app.processEvents()

    def test_cache_is_reused_on_pan_and_zoom(self) -> None:
        from PySide6.QtCore import QPointF

        self.view.grab()
        generation = self.view._background.generation
        self.assertEqual(generation, 1)

        home = self.scene.node_item(1).scenePos()
        for zoom in (0.5, 2.0):
            self.view.resetTransform()
            self.view.scale(zoom, zoom)
            self.view.centerOn(home + QPointF(120.0, -80.0))
            self._app.processEvents()
            self.view.grab()
        self.assertEqual(self.view._background.generation, generation)

        self.view.resize(700, 500)
        self._app.processEvents()
        self.view.grab()
        self.assertEqual(self.view._background.generation, generation + 1)

    def test_view_uses_full_viewport_updates(self) -> None:
        from PySide6.QtWidgets import QGraphicsView

        self.assertEqual(
            self.view.viewportUpdateMode(),
            QGraphicsView.ViewportUpdateMode.FullViewportUpdate,
        )

    def test_map_without_layout_does_not_break(self) -> None:
        from eve_intel.map.scene import MapScene
        from eve_intel.map.view import MapView

        empty = MapScene()
        view = MapView(empty)
        try:
            view.resize(400, 300)
            view.show()
            self._app.processEvents()
            self.assertIsNone(view._home_scene_pos())
            view.grab()
            self.assertEqual(view._background.generation, 1)
        finally:
            view.close()
            view.deleteLater()
            self._app.processEvents()


if __name__ == "__main__":
    unittest.main()
