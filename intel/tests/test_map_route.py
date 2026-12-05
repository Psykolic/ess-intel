"""Rota mínima até o home sobre o layout em caixas (Qt-free)."""

from __future__ import annotations

import unittest

from eve_intel.map.renderer import Bounds, LayoutEdge, LayoutNode, MapLayout
from eve_intel.map.route import route_to_home


def make_layout(
    ids: tuple[int, ...],
    edges: tuple[tuple[int, int], ...],
    *,
    home_id: int,
) -> MapLayout:
    nodes = tuple(
        LayoutNode(
            system_id=system_id,
            name=f"S{system_id}",
            region_id=1,
            x=float(index),
            y=0.0,
            security=0.5,
            distance=index,
            is_home=system_id == home_id,
        )
        for index, system_id in enumerate(ids)
    )
    return MapLayout(
        nodes=nodes,
        edges=tuple(LayoutEdge(a, b) for a, b in edges),
        home_id=home_id,
        mode="regiao",
        bounds=Bounds(0.0, 0.0, float(len(ids)), 1.0),
    )


class RouteToHomeTest(unittest.TestCase):
    def test_shortest_path(self) -> None:
        layout = make_layout(
            (1, 2, 3, 4),
            ((1, 2), (2, 3), (3, 4), (1, 4)),
            home_id=1,
        )
        self.assertEqual(route_to_home(layout, 4), (4, 1))
        self.assertEqual(route_to_home(layout, 3), (3, 2, 1))

    def test_tie_uses_the_lowest_system_id(self) -> None:
        # 5→4→2→1 e 5→4→3→1 têm o mesmo tamanho; 2 < 3 vence.
        layout = make_layout(
            (1, 2, 3, 4, 5),
            ((1, 2), (1, 3), (2, 4), (3, 4), (4, 5)),
            home_id=1,
        )
        self.assertEqual(route_to_home(layout, 5), (5, 4, 2, 1))

    def test_no_path_inside_the_layout(self) -> None:
        layout = make_layout(
            (1, 2, 3),
            ((1, 2),),
            home_id=1,
        )
        self.assertEqual(route_to_home(layout, 3), ())

    def test_target_equals_home(self) -> None:
        layout = make_layout((1, 2, 3), ((1, 2), (2, 3)), home_id=1)
        self.assertEqual(route_to_home(layout, 1), (1,))

    def test_target_outside_the_layout(self) -> None:
        layout = make_layout((1, 2, 3), ((1, 2), (2, 3)), home_id=1)
        self.assertEqual(route_to_home(layout, 99), ())

    def test_edge_direction_does_not_matter(self) -> None:
        layout = make_layout((1, 2, 3), ((3, 2), (2, 1)), home_id=1)
        self.assertEqual(route_to_home(layout, 3), (3, 2, 1))


if __name__ == "__main__":
    unittest.main()
