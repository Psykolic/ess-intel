"""Posicionamento de rótulos sem colisão (Qt-free)."""

from __future__ import annotations

import unittest

from eve_intel.map.labels import LEFT, RIGHT, TOP, LabelBox, label_rect, place_labels


def box(key: int, x: float, y: float, *, priority: int = 1, forced: bool = False) -> LabelBox:
    return LabelBox(key=key, x=x, y=y, width_px=80, height_px=16, offset_px=10,
                    node_radius=5, priority=(priority, key), forced=forced)


class PlaceLabelsTest(unittest.TestCase):
    def test_isolated_label_goes_right(self) -> None:
        self.assertEqual(place_labels([box(1, 0, 0)], 1.0), {1: RIGHT})

    def test_neighbor_on_the_right_pushes_label_left(self) -> None:
        sides = place_labels([box(1, 0, 0, priority=0), box(2, 60, 0)], 1.0)
        self.assertEqual(sides[1], LEFT)          # nó 2 ocupa a direita do 1
        self.assertEqual(sides[2], RIGHT)

    def test_crowded_label_is_hidden_but_forced_one_stays(self) -> None:
        crowd = [box(k, dx, dy) for k, (dx, dy) in enumerate(
            [(60, 0), (-60, 0), (0, -25), (0, 25)], start=2)]
        sides = place_labels([box(1, 0, 0, priority=5), *crowd], 1.0)
        self.assertIsNone(sides[1])
        sides = place_labels([box(1, 0, 0, priority=5, forced=True), *crowd], 1.0)
        self.assertEqual(sides[1], RIGHT)

    def test_more_zoom_means_more_room(self) -> None:
        pair = [box(1, 0, 0, priority=0), box(2, 30, 0)]
        far = place_labels(pair, 0.5)
        near = place_labels(pair, 4.0)
        self.assertEqual(near, {1: RIGHT, 2: RIGHT})
        self.assertNotEqual(far, near)

    def test_rect_geometry_scales_with_zoom(self) -> None:
        self.assertEqual(label_rect(box(1, 0, 0), RIGHT, 1.0), (10, -8, 90, 8))
        self.assertEqual(label_rect(box(1, 0, 0), RIGHT, 2.0), (5, -4, 45, 4))
        x0, y0, x1, y1 = label_rect(box(1, 0, 0), TOP, 1.0)
        self.assertEqual((x0, y1), (-40, -10))


if __name__ == "__main__":
    unittest.main()
