"""Layout do mapa: proximidade (faixa + folga), região, arestas e bounds."""

from __future__ import annotations

import unittest

from eve_intel.map import MapData, build_layout
from eve_intel.map.renderer import (
    MODE_PROXIMIDADE,
    MODE_REGIAO,
    LayoutNode,
    _bounds_of,
)

HOME = 101


def make_node(
    system_id: int,
    *,
    region: int = 10000001,
    distance: int | None = None,
    name: str | None = None,
    x: float | None = None,
    y: float | None = None,
    security: float | None = 0.9,
) -> LayoutNode:
    return LayoutNode(
        system_id=system_id,
        name=name or f"S{system_id}",
        region_id=region,
        x=x if x is not None else float(system_id % 100),
        y=y if y is not None else float(system_id % 7),
        security=security,
        distance=distance,
        is_home=system_id == HOME,
    )


def make_data(nodes: list[LayoutNode], gates: list[tuple[int, int]]) -> MapData:
    return MapData.from_dict(
        home_id=HOME,
        home_region_id=nodes[0].region_id,
        systems={n.system_id: n for n in nodes},
        gates=tuple(gates),
    )


# cadeia 101..108 (distâncias 0..7) + isolado 300 (sem rota) + região B 201..202
def chain_data() -> MapData:
    nodes = [
        make_node(101, distance=0),
        make_node(102, distance=1),
        make_node(103, distance=2),
        make_node(104, distance=3),
        make_node(105, distance=4),
        make_node(106, distance=5),
        make_node(107, distance=6, region=10000002),
        make_node(108, distance=7, region=10000002),
        make_node(300, distance=None),
    ]
    gates = [
        (101, 102), (102, 103), (103, 104), (104, 105),
        (105, 106), (106, 107), (107, 108),
    ]
    return make_data(nodes, gates)


class ProximityModeTest(unittest.TestCase):
    def test_padding_extends_beyond_sound_range(self) -> None:
        data = chain_data()
        layout = build_layout(data.systems, data.gates, HOME, mode=MODE_PROXIMIDADE, max_jumps=5)
        ids = {n.system_id for n in layout.nodes}
        # faixa sonora 0-5 → 101..106; +2 de folga → 107 e 108 também visíveis
        self.assertEqual(ids, {101, 102, 103, 104, 105, 106, 107, 108})
        self.assertEqual(layout.excluded_unreachable, 1)  # 300

    def test_smaller_padding_cuts_farther_nodes(self) -> None:
        data = chain_data()
        layout = build_layout(
            data.systems, data.gates, HOME, mode=MODE_PROXIMIDADE, max_jumps=5, padding=0
        )
        ids = {n.system_id for n in layout.nodes}
        self.assertEqual(ids, {101, 102, 103, 104, 105, 106})

    def test_home_always_visible_even_with_zero_range(self) -> None:
        data = chain_data()
        layout = build_layout(
            data.systems, data.gates, HOME, mode=MODE_PROXIMIDADE, max_jumps=0, padding=0
        )
        ids = {n.system_id for n in layout.nodes}
        self.assertEqual(ids, {101})
        self.assertTrue(layout.node(101).is_home)

    def test_unreachable_nodes_excluded(self) -> None:
        data = chain_data()
        layout = build_layout(data.systems, data.gates, HOME, mode=MODE_PROXIMIDADE)
        self.assertIsNone(layout.node(300))
        self.assertEqual(layout.excluded_unreachable, 1)

    def test_edges_only_between_visible_nodes(self) -> None:
        data = chain_data()
        # sem folga (corte = 5): 107 e 108 fora → arestas que tocam a borda saem
        layout = build_layout(
            data.systems, data.gates, HOME, mode=MODE_PROXIMIDADE, max_jumps=5, padding=0
        )
        edge_pairs = {(e.from_system, e.to_system) for e in layout.edges}
        self.assertIn((101, 102), edge_pairs)
        self.assertIn((105, 106), edge_pairs)
        self.assertNotIn((106, 107), edge_pairs)
        self.assertNotIn((107, 108), edge_pairs)

        # com folga 2 (corte = 7): todos visíveis e todas as arestas entram
        padded = build_layout(
            data.systems, data.gates, HOME, mode=MODE_PROXIMIDADE, max_jumps=5, padding=2
        )
        padded_pairs = {(e.from_system, e.to_system) for e in padded.edges}
        self.assertIn((106, 107), padded_pairs)
        self.assertIn((107, 108), padded_pairs)


class RegionModeTest(unittest.TestCase):
    def test_region_keeps_whole_home_region_including_unreachable(self) -> None:
        data = chain_data()
        layout = build_layout(data.systems, data.gates, HOME, mode=MODE_REGIAO)
        ids = {n.system_id for n in layout.nodes}
        # região A = 101..106 + isolado 300; 107/108 são região B
        self.assertEqual(ids, {101, 102, 103, 104, 105, 106, 300})
        # 300 (sem rota) permanece: na região o alcance é visual
        self.assertIsNone(layout.node(300).distance)

    def test_edges_within_region_only(self) -> None:
        data = chain_data()
        layout = build_layout(data.systems, data.gates, HOME, mode=MODE_REGIAO)
        region_a = {101, 102, 103, 104, 105, 106, 300}
        for edge in layout.edges:
            self.assertIn(edge.from_system, region_a)
            self.assertIn(edge.to_system, region_a)
        # a aresta 106-107 cruza para a região B e fica fora
        self.assertNotIn((106, 107), {(e.from_system, e.to_system) for e in layout.edges})

    def test_region_mode_ignores_jumps_range(self) -> None:
        data = chain_data()
        layout = build_layout(data.systems, data.gates, HOME, mode=MODE_REGIAO, max_jumps=1)
        ids = {n.system_id for n in layout.nodes}
        self.assertIn(106, ids)


class BoundsTest(unittest.TestCase):
    def test_bounds_span_visible_nodes(self) -> None:
        # make_node: x = id % 100, y = id % 7 → (1, 3) e (10, 4)
        nodes = [make_node(101), make_node(102, x=10.0, y=4.0)]
        bounds = _bounds_of(nodes)
        self.assertEqual((bounds.min_x, bounds.max_x), (1.0, 10.0))
        self.assertEqual((bounds.min_y, bounds.max_y), (3.0, 4.0))

    def test_single_node_region_gets_default_span(self) -> None:
        bounds = _bounds_of([make_node(101)])
        self.assertGreaterEqual(bounds.width, 100.0)
        self.assertGreaterEqual(bounds.height, 100.0)

    def test_empty_nodes_give_null_bounds(self) -> None:
        bounds = _bounds_of([])
        self.assertEqual((bounds.width, bounds.height), (0.0, 0.0))

    def test_layout_bounds_match_nodes(self) -> None:
        data = chain_data()
        layout = build_layout(data.systems, data.gates, HOME, mode=MODE_PROXIMIDADE)
        xs = [n.x for n in layout.nodes]
        self.assertEqual(layout.bounds.min_x, min(xs))


class ValidationTest(unittest.TestCase):
    def test_invalid_mode_raises(self) -> None:
        data = chain_data()
        with self.assertRaises(ValueError):
            build_layout(data.systems, data.gates, HOME, mode="mundo-inteiro")

    def test_home_outside_systems_raises(self) -> None:
        data = chain_data()
        with self.assertRaises(ValueError):
            build_layout(data.systems, data.gates, home_id=999, mode=MODE_PROXIMIDADE)


if __name__ == "__main__":
    unittest.main()
