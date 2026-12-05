"""Estilos do mapa: LOD por zoom, cores por segurança, clamps (sem Qt)."""

from __future__ import annotations

import unittest

from eve_intel.map import styles


class StylesTest(unittest.TestCase):
    def test_security_colors(self) -> None:
        self.assertEqual(styles.security_color(0.9), styles.COLOR_HIGHSEC)
        self.assertEqual(styles.security_color(0.45), styles.COLOR_HIGHSEC)  # limite
        self.assertEqual(styles.security_color(0.2), styles.COLOR_LOWSEC)
        self.assertEqual(styles.security_color(0.0), styles.COLOR_NULLSEC)
        self.assertEqual(styles.security_color(-0.3), styles.COLOR_NULLSEC)
        self.assertEqual(styles.security_color(None), styles.COLOR_UNKNOWN)

    def test_lod_thresholds_monotonic(self) -> None:
        # longe: só nós; médio: chegam arestas; perto: rótulos
        self.assertTrue(styles.show_nodes(0.2))
        self.assertFalse(styles.show_edges(0.29))
        self.assertTrue(styles.show_edges(0.30))
        self.assertFalse(styles.show_labels(0.49))
        self.assertTrue(styles.show_labels(0.5))
        self.assertFalse(styles.is_label_priority(1.59))
        self.assertTrue(styles.is_label_priority(1.6))

    def test_node_radius_grows_with_zoom_but_is_bounded(self) -> None:
        small = styles.node_radius(0.5)
        large = styles.node_radius(4.0)
        self.assertGreater(large, small)
        huge = styles.node_radius(50.0)
        self.assertLess(huge, large * 2.0)  # crescimento limitado
        home = styles.node_radius(1.0, is_home=True)
        normal = styles.node_radius(1.0)
        self.assertGreater(home, normal)

    def test_edge_width_shrinks_when_far(self) -> None:
        self.assertEqual(styles.edge_width(1.0), styles.EDGE_WIDTH)
        self.assertLess(styles.edge_width(0.3), styles.EDGE_WIDTH)
        self.assertGreaterEqual(styles.edge_width(0.3), styles.EDGE_WIDTH_MIN)

    def test_zoom_clamp(self) -> None:
        self.assertEqual(styles.clamp_zoom(0.0), styles.MIN_ZOOM)
        self.assertEqual(styles.clamp_zoom(1000.0), styles.MAX_ZOOM)
        self.assertEqual(styles.clamp_zoom(1.0), 1.0)

    def test_fit_zoom_floor_is_above_manual_min_zoom(self) -> None:
        # o enquadramento automático não reduz abaixo de 0,75 (nome legível);
        # a roda do mouse continua podendo afastar até MIN_ZOOM.
        self.assertGreaterEqual(styles.MIN_FIT_ZOOM, 0.75)
        self.assertLess(styles.MIN_ZOOM, styles.MIN_FIT_ZOOM)
        self.assertEqual(styles.clamp_zoom(styles.MIN_FIT_ZOOM), styles.MIN_FIT_ZOOM)

    def test_box_detail_font_is_readable_at_min_fit_zoom(self) -> None:
        # a segunda linha da caixa cresceu para 13 px na unidade de cena;
        # o enquadramento mínimo (0,75) continua mostrando ~10 px de tela
        self.assertEqual(styles.BOX_JUMPS_FONT, 13)
        self.assertGreaterEqual(
            styles.BOX_JUMPS_FONT * styles.MIN_FIT_ZOOM, 9.0
        )

    def test_with_alpha(self) -> None:
        self.assertEqual(styles.with_alpha((1, 2, 3), 128), (1, 2, 3, 128))


if __name__ == "__main__":
    unittest.main()
