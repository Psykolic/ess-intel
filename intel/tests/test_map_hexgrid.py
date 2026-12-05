"""Grade hexagonal: disposição determinística dos sistemas (sem Qt)."""

from __future__ import annotations

import json
import random
import time
import unittest
from pathlib import Path

from eve_intel.map import hexgrid
from eve_intel.map.hexgrid import hex_center, hex_distance, hex_layout
from eve_intel.map.renderer import (
    LayoutEdge,
    LayoutNode,
    MapLayout,
    _bounds_of,
)

FIXTURE = Path(__file__).parent / "fixtures" / "hex_region.json"

NEIGHBOURS = ((1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1))


def load_region() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def build_layout(data: dict, *, shuffle_seed: int | None = None) -> MapLayout:
    """Monta o MapLayout da fixture (índice do JSON vira system_id)."""
    home = data["home"]
    nodes = [
        LayoutNode(
            system_id=index,
            name=f"S{index}",
            region_id=1,
            x=float(x),
            y=float(y),
            security=0.5,
            distance=jumps,
            is_home=index == home,
        )
        for index, (x, y, jumps) in enumerate(data["nodes"])
    ]
    edges = [LayoutEdge(a, b) for a, b in data["links"]]
    if shuffle_seed is not None:
        rng = random.Random(shuffle_seed)
        rng.shuffle(nodes)
        rng.shuffle(edges)
    return MapLayout(
        nodes=tuple(nodes),
        edges=tuple(edges),
        home_id=home,
        mode="regiao",
        bounds=_bounds_of(nodes),
    )


def adjacent_links(data: dict, cells: dict[int, tuple[int, int]]) -> int:
    return sum(
        1 for a, b in data["links"] if hex_distance(cells[a], cells[b]) == 1
    )


class HexGeometryTest(unittest.TestCase):
    def test_six_neighbours_are_one_step_away(self) -> None:
        for cell in NEIGHBOURS:
            self.assertEqual(hex_distance((0, 0), cell), 1, cell)
        self.assertEqual(hex_distance((0, 0), (2, 0)), 2)
        self.assertEqual(hex_distance((0, 0), (0, 0)), 0)

    def test_center_follows_pointy_top_formula(self) -> None:
        x, y = hex_center((1, 0), 50.0)
        self.assertAlmostEqual(x, 86.60254037844386)
        self.assertAlmostEqual(y, 0.0)
        x, y = hex_center((0, 1), 50.0)
        self.assertAlmostEqual(x, 43.30127018922193)
        self.assertAlmostEqual(y, 75.0)
        self.assertEqual(hex_center((0, 0), 50.0), (0.0, 0.0))

    def test_distance_is_symmetric(self) -> None:
        self.assertEqual(hex_distance((2, -1), (-1, 2)), hex_distance((-1, 2), (2, -1)))


class HexLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = load_region()
        cls.layout = build_layout(cls.data)
        cls.cells = hex_layout(cls.layout)

    def assert_valid_cells(self, cells: dict[int, tuple[int, int]], data: dict) -> None:
        self.assertEqual(set(cells), set(range(len(data["nodes"]))))
        self.assertEqual(len(set(cells.values())), len(cells), "células sobrepostas")
        self.assertEqual(cells[data["home"]], (0, 0))

    def test_home_at_origin_and_one_cell_per_system(self) -> None:
        self.assert_valid_cells(self.cells, self.data)

    def test_linked_systems_prefer_neighbour_cells(self) -> None:
        # aceite do plano: ao menos 75 das 81 ligações em células vizinhas
        self.assertGreaterEqual(adjacent_links(self.data, self.cells), 75)

    def test_cut_near_home_has_at_most_one_non_neighbour_link(self) -> None:
        cut = {
            index
            for index, (_, _, jumps) in enumerate(self.data["nodes"])
            if jumps <= 5
        }
        inner = [(a, b) for a, b in self.data["links"] if a in cut and b in cut]
        bad = [
            (a, b)
            for a, b in inner
            if hex_distance(self.cells[a], self.cells[b]) != 1
        ]
        self.assertLessEqual(len(bad), 1, bad)

    def test_deterministic_across_input_order(self) -> None:
        for seed in (1, 2, 99):
            shuffled = hex_layout(build_layout(self.data, shuffle_seed=seed))
            self.assertEqual(shuffled, self.cells, f"ordem do seed {seed} mudou o layout")

    def test_region_computed_under_three_seconds(self) -> None:
        hexgrid._compute_cached.cache_clear()
        start = time.perf_counter()
        fresh = hex_layout(build_layout(self.data))
        elapsed = time.perf_counter() - start
        self.assertEqual(fresh, self.cells)
        self.assertLess(elapsed, 3.0)

    def test_result_is_cached_in_memory(self) -> None:
        before = hexgrid._compute_cached.cache_info()
        self.assertEqual(hex_layout(self.layout), self.cells)
        after = hexgrid._compute_cached.cache_info()
        self.assertGreater(after.hits, before.hits)


class DegenerateLayoutTest(unittest.TestCase):
    def make(self, nodes: list[tuple[float, float, int | None]],
             edges: list[tuple[int, int]], home: int = 0) -> MapLayout:
        layout_nodes = [
            LayoutNode(
                system_id=index,
                name=f"S{index}",
                region_id=1,
                x=x,
                y=y,
                security=0.5,
                distance=distance,
                is_home=index == home,
            )
            for index, (x, y, distance) in enumerate(nodes)
        ]
        return MapLayout(
            nodes=tuple(layout_nodes),
            edges=tuple(LayoutEdge(a, b) for a, b in edges),
            home_id=home,
            mode="regiao",
            bounds=_bounds_of(layout_nodes),
        )

    def test_single_system_sits_at_origin(self) -> None:
        self.assertEqual(hex_layout(self.make([(0.0, 0.0, 0)], [])), {0: (0, 0)})

    def test_no_links_places_every_system_without_overlap(self) -> None:
        layout = self.make(
            [(0.0, 0.0, 0), (10.0, 0.0, None), (0.0, 10.0, None), (-5.0, 3.0, None)],
            [],
        )
        cells = hex_layout(layout)
        self.assertEqual(cells[0], (0, 0))
        self.assertEqual(len(set(cells.values())), 4)

    def test_system_without_route_still_gets_a_cell(self) -> None:
        layout = self.make(
            [(0.0, 0.0, 0), (10.0, 0.0, 1), (0.0, 10.0, None)],
            [(0, 1)],
        )
        cells = hex_layout(layout)
        self.assertEqual(cells[0], (0, 0))
        self.assertEqual(hex_distance(cells[0], cells[1]), 1)
        self.assertNotIn(cells[2], (cells[0], cells[1]))

    def test_orientation_of_sde_is_preserved_along_a_chain(self) -> None:
        horizontal = hex_layout(
            self.make(
                [(0.0, 0.0, 0), (10.0, 0.0, 1), (20.0, 0.0, 2), (30.0, 0.0, 3)],
                [(0, 1), (1, 2), (2, 3)],
            )
        )
        self.assertEqual(horizontal[0], (0, 0))
        self.assertTrue(all(cell[1] == 0 for cell in horizontal.values()))
        self.assertTrue(all(horizontal[i][0] < horizontal[i + 1][0] for i in range(3)))

        vertical = hex_layout(
            self.make(
                [(0.0, 0.0, 0), (0.0, 10.0, 1), (0.0, 20.0, 2)],
                [(0, 1), (1, 2)],
            )
        )
        self.assertTrue(all(vertical[i][1] < vertical[i + 1][1] for i in range(2)))


if __name__ == "__main__":
    unittest.main()
