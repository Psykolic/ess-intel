"""Projeção de exibição: escala arbitrária do SDE → espaço fixo da cena."""

from __future__ import annotations

import unittest

from eve_intel.map.renderer import (
    DISPLAY_SPAN,
    MODE_PROXIMIDADE,
    LayoutNode,
    MapLayout,
    project_display,
)


def node(system_id: int, x: float, y: float, *, is_home: bool = False) -> LayoutNode:
    return LayoutNode(
        system_id=system_id,
        name=f"S{system_id}",
        region_id=10000001,
        x=x,
        y=y,
        security=0.5,
        distance=1 if not is_home else 0,
        is_home=is_home,
    )


def layout_with(*nodes: LayoutNode) -> MapLayout:
    xs = [n.x for n in nodes]
    ys = [n.y for n in nodes]
    return MapLayout(
        nodes=tuple(nodes),
        edges=(),
        home_id=nodes[0].system_id,
        mode=MODE_PROXIMIDADE,
        bounds=_bounds(xs, ys),
        excluded_unreachable=0,
    )


def _bounds(xs: list[float], ys: list[float]):
    from eve_intel.map.renderer import Bounds

    return Bounds(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


class ProjectDisplayTest(unittest.TestCase):
    def test_maps_to_fixed_span(self) -> None:
        layout = layout_with(
            node(101, 0.0, 0.0, is_home=True),
            node(102, 1000.0, 0.0),
            node(103, 1000.0, 1000.0),
        )
        projected = project_display(layout)
        self.assertAlmostEqual(projected.bounds.width, DISPLAY_SPAN)
        self.assertAlmostEqual(projected.bounds.height, DISPLAY_SPAN)
        self.assertAlmostEqual(projected.bounds.min_x, 0.0)
        self.assertAlmostEqual(projected.bounds.min_y, 0.0)

    def test_origin_translated_to_zero(self) -> None:
        layout = layout_with(
            node(101, -5000.0, -3000.0, is_home=True),
            node(102, -1000.0, 3000.0),
        )
        projected = project_display(layout)
        home = next(n for n in projected.nodes if n.is_home)
        self.assertAlmostEqual(home.x, 0.0)
        self.assertAlmostEqual(home.y, 0.0)

    def test_uniform_scale_preserves_relative_distances(self) -> None:
        # grade desigual: 1000 em x, 10 em y → escala uniforme (limitada por x)
        layout = layout_with(
            node(101, 0.0, 0.0, is_home=True),
            node(102, 1000.0, 5.0),
            node(103, 1000.0, 10.0),
        )
        projected = project_display(layout)
        b = projected.bounds
        # escala uniforme: altura projetada / largura projetada = 10/1000
        self.assertAlmostEqual(b.height / b.width, 0.01, places=6)

        pn = {n.system_id: n for n in projected.nodes}
        original = {n.system_id: n for n in layout.nodes}
        scale = DISPLAY_SPAN / 1000.0  # limitado pelo eixo x (uniforme)
        for system_id in (102, 103):
            dx = pn[system_id].x - pn[101].x
            dy = pn[system_id].y - pn[101].y
            odx = original[system_id].x - original[101].x
            ody = original[system_id].y - original[101].y
            # distância preserva a razão nos DOIS eixos (escala única)
            self.assertAlmostEqual(dx / odx, scale, places=9)
            self.assertAlmostEqual(dy / ody, scale, places=9)

    def test_metadata_survives(self) -> None:
        layout = MapLayout(
            nodes=(node(101, 500.0, 250.0, is_home=True),),
            edges=(),
            home_id=101,
            mode=MODE_PROXIMIDADE,
            bounds=_bounds([500.0], [250.0]),
            excluded_unreachable=3,
        )
        projected = project_display(layout)
        self.assertEqual(projected.home_id, 101)
        self.assertEqual(projected.mode, MODE_PROXIMIDADE)
        self.assertEqual(projected.excluded_unreachable, 3)
        only = projected.nodes[0]
        self.assertEqual(only.system_id, 101)
        self.assertTrue(only.is_home)
        self.assertEqual(only.name, "S101")
        self.assertEqual(only.security, 0.5)

    def test_tiny_scale_expands_for_visible_nodes(self) -> None:
        # o caso que quebrou o hit-test: 1 unidade de espaçamento na base de teste
        layout = layout_with(
            node(101, 0.0, 0.0, is_home=True),
            node(102, 1.0, 0.0),
        )
        projected = project_display(layout)
        gap = abs(projected.nodes[1].x - projected.nodes[0].x)
        self.assertAlmostEqual(gap, DISPLAY_SPAN)
        self.assertGreater(gap, 26.0)  # maior que o raio do nó: não sobrepõe

    def test_single_node_keeps_span(self) -> None:
        # _bounds_of dá span mínimo a um único nó: a projeção não colapsa
        layout = layout_with(node(101, 7.5, -2.5, is_home=True))
        projected = project_display(layout)
        self.assertGreater(projected.bounds.width, 0.0)
        self.assertGreater(projected.bounds.height, 0.0)
        self.assertAlmostEqual(projected.nodes[0].x, 0.0)
        self.assertAlmostEqual(projected.nodes[0].y, 0.0)

    def test_empty_layout_unchanged(self) -> None:
        empty = MapLayout(
            nodes=(),
            edges=(),
            home_id=0,
            mode=MODE_PROXIMIDADE,
            bounds=_bounds([0.0], [0.0]),
            excluded_unreachable=0,
        )
        projected = project_display(empty)
        self.assertEqual(projected.nodes, ())
        self.assertEqual(projected.bounds.width, 0.0)


if __name__ == "__main__":
    unittest.main()
