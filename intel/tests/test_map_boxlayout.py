"""Mapa em caixas estilo Dotlan: disposição determinística (sem Qt)."""

from __future__ import annotations

import json
import random
import time
import unittest
from pathlib import Path

from eve_intel.map import boxlayout
from eve_intel.map.boxlayout import BOX_H, BOX_W, box_layout
from eve_intel.map.renderer import LayoutEdge, LayoutNode, MapLayout, _bounds_of

FIXTURE = Path(__file__).parent / "fixtures" / "hex_region.json"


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


def make_layout(
    nodes: list[tuple[float, float]],
    edges: list[tuple[int, int]] | None = None,
    home: int = 0,
) -> MapLayout:
    layout_nodes = [
        LayoutNode(
            system_id=index,
            name=f"S{index}",
            region_id=1,
            x=x,
            y=y,
            security=0.5,
            distance=index,
            is_home=index == home,
        )
        for index, (x, y) in enumerate(nodes)
    ]
    return MapLayout(
        nodes=tuple(layout_nodes),
        edges=tuple(LayoutEdge(a, b) for a, b in (edges or [])),
        home_id=home,
        mode="regiao",
        bounds=_bounds_of(layout_nodes),
    )


def overlapping_pairs(positions: dict[int, tuple[float, float]]) -> list[tuple[int, int]]:
    ids = sorted(positions)
    overlaps: list[tuple[int, int]] = []
    for index, a in enumerate(ids):
        ax, ay = positions[a]
        for b in ids[index + 1:]:
            bx, by = positions[b]
            if abs(bx - ax) < BOX_W and abs(by - ay) < BOX_H:
                overlaps.append((a, b))
    return overlaps


class BoxFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = load_region()
        cls.layout = build_layout(cls.data)
        cls.positions = box_layout(cls.layout)

    def test_one_box_per_system_without_overlap(self) -> None:
        self.assertEqual(set(self.positions), set(range(len(self.data["nodes"]))))
        self.assertEqual(overlapping_pairs(self.positions), [])

    def test_deterministic_across_input_order(self) -> None:
        for seed in (1, 2, 99):
            shuffled = box_layout(build_layout(self.data, shuffle_seed=seed))
            self.assertEqual(
                shuffled, self.positions, f"ordem do seed {seed} mudou o layout"
            )

    def test_result_is_cached_in_memory(self) -> None:
        before = boxlayout._compute_cached.cache_info()
        self.assertEqual(box_layout(self.layout), self.positions)
        after = boxlayout._compute_cached.cache_info()
        self.assertGreater(after.hits, before.hits)


class BoxRulesTest(unittest.TestCase):
    def test_north_from_the_sde_is_up_on_screen(self) -> None:
        layout = make_layout([(0.0, 0.0), (200.0, 100.0), (400.0, 300.0)])
        positions = box_layout(layout)
        self.assertLess(positions[1][1], positions[0][1])
        self.assertLess(positions[2][1], positions[1][1])

    def test_identical_coordinates_are_separated(self) -> None:
        layout = make_layout([(12.0, 34.0)] * 8)
        positions = box_layout(layout)
        self.assertEqual(len(positions), 8)
        self.assertEqual(overlapping_pairs(positions), [])

    def test_single_system_sits_at_origin(self) -> None:
        self.assertEqual(box_layout(make_layout([(5.0, 7.0)])), {0: (0.0, 0.0)})

    def test_empty_layout_returns_empty(self) -> None:
        self.assertEqual(box_layout(make_layout([])), {})

    def test_150_synthetic_systems_are_fast_and_do_not_overlap(self) -> None:
        rng = random.Random(20261205)
        nodes = [(rng.uniform(0.0, 1000.0), rng.uniform(0.0, 1000.0))
                 for _ in range(150)]
        layout = make_layout(nodes)

        boxlayout._compute_cached.cache_clear()
        start = time.perf_counter()
        positions = box_layout(layout)
        elapsed = time.perf_counter() - start

        self.assertEqual(len(positions), 150)
        self.assertEqual(overlapping_pairs(positions), [])
        self.assertLess(elapsed, 15.0)


if __name__ == "__main__":
    unittest.main()
