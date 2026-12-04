"""Parsers do SDE: localização, gates bidirecionais, segurança YAML/CSV."""

from __future__ import annotations

import unittest

from eve_intel.sde.parsers import (
    SdeParseError,
    apply_security,
    parse_gates,
    parse_regions,
    parse_security,
    parse_systems,
)
from tests.factories import (
    REGIONS_YAML,
    SECURITY_CSV,
    SECURITY_YAML,
    STARGATES_YAML,
    SYSTEMS_YAML,
)


class RegionParserTest(unittest.TestCase):
    def test_localized_and_plain_names(self) -> None:
        regions = parse_regions(REGIONS_YAML)
        self.assertEqual(len(regions), 2)
        self.assertEqual(regions[0].region_id, 10000001)
        self.assertEqual(regions[0].name, "Regiao Alfa")  # dicionario localizado
        self.assertEqual(regions[1].name, "Regiao Beta")  # string pura

    def test_empty_document(self) -> None:
        self.assertEqual(parse_regions(""), [])

    def test_not_a_list_raises(self) -> None:
        with self.assertRaises(SdeParseError):
            parse_regions("systems: {}")


class SystemParserTest(unittest.TestCase):
    def test_positions_and_region(self) -> None:
        systems = parse_systems(SYSTEMS_YAML)
        self.assertEqual(len(systems), 11)
        home = next(s for s in systems if s.system_id == 101)
        self.assertEqual(home.name, "Home-One")
        self.assertEqual(home.region_id, 10000001)
        self.assertEqual((home.x, home.y, home.z), (0.0, 0.0, 0.0))
        # z ausente = 0.0
        dois = next(s for s in systems if s.system_id == 102)
        self.assertEqual(dois.z, 0.0)

    def test_security_applied(self) -> None:
        systems = parse_systems(SYSTEMS_YAML)
        security = {101: 0.9, 106: -0.1}
        merged = apply_security(systems, security)
        self.assertEqual(merged[0].security, 0.9)
        self.assertTrue(merged[0].is_highsec)
        self.assertFalse(merged[0].is_nullsec)
        seis = next(s for s in merged if s.system_id == 106)
        self.assertTrue(seis.is_nullsec)


class GateParserTest(unittest.TestCase):
    def test_bidirectional_pairs_deduplicated(self) -> None:
        gates = parse_gates(STARGATES_YAML)
        pairs = {g.canonical for g in gates}
        self.assertIn((101, 102), pairs)
        self.assertIn((107, 201), pairs)  # inter-regional
        self.assertIn((201, 202), pairs)
        # 300 não tem stargate; destino 8888 inexistente é ignorado
        self.assertNotIn((101, None), pairs)
        for gate in gates:
            self.assertNotIn(None, gate.canonical)

    def test_no_duplicate_pairs(self) -> None:
        gates = parse_gates(STARGATES_YAML)
        seen = [g.canonical for g in gates]
        self.assertEqual(len(seen), len(set(seen)))

    def test_isolated_system_has_no_gate(self) -> None:
        gates = parse_gates(STARGATES_YAML)
        for gate in gates:
            self.assertNotIn(300, gate.canonical)


class SecurityParserTest(unittest.TestCase):
    def test_yaml_security(self) -> None:
        security = parse_security(SECURITY_YAML, is_csv=False)
        self.assertEqual(security[101], 0.9)
        self.assertEqual(security[106], -0.1)
        self.assertEqual(security[201], 0.0)

    def test_csv_security(self) -> None:
        security = parse_security(SECURITY_CSV, is_csv=True)
        self.assertEqual(security[102], 0.8)
        self.assertEqual(security[201], 0.0)
        # 101 não está no CSV → ausente (None pela seek)
        self.assertIsNone(parse_security(SECURITY_CSV, is_csv=True).get(101))


if __name__ == "__main__":
    unittest.main()


# Trecho no formato atual da CCP (build 3772124, 2026-12-02): dicionário por ID,
# nomes localizados, position2D, securityStatus no sistema e destination aninhado.
CCP_REGIONS = """\
10000045:
  constellationIDs: [20000530]
  name: {de: Tenal, en: Tenal}
  position: {x: 1.0, y: 2.0, z: 3.0}
"""

CCP_SYSTEMS = """\
30003674:
  constellationID: 20000530
  name: {de: P-UCRP, en: P-UCRP}
  position: {x: -1.0e+16, y: 2.0e+15, z: 7.0e+16}
  position2D: {x: -4.5e+16, y: 5.9e+17}
  regionID: 10000045
  securityStatus: -0.851
  stargateIDs: [50013771]
30003675:
  constellationID: 20000530
  name: {en: VIZINHO-1}
  position: {x: 1.0e+16, y: 0.0, z: -2.0e+16}
  regionID: 10000045
  securityStatus: -0.5
"""

CCP_STARGATES = """\
50013771:
  destination: {solarSystemID: 30003675, stargateID: 50013772}
  solarSystemID: 30003674
  typeID: 16
50013772:
  destination: {solarSystemID: 30003674, stargateID: 50013771}
  solarSystemID: 30003675
  typeID: 16
"""


class CcpCurrentFormatTest(unittest.TestCase):
    def test_regions_keyed_by_id(self) -> None:
        regions = parse_regions(CCP_REGIONS)
        self.assertEqual([(r.region_id, r.name) for r in regions], [(10000045, "Tenal")])

    def test_systems_keyed_by_id_with_2d_position_and_security(self) -> None:
        systems = {s.system_id: s for s in parse_systems(CCP_SYSTEMS)}
        pucrp = systems[30003674]
        self.assertEqual((pucrp.name, pucrp.region_id), ("P-UCRP", 10000045))
        self.assertEqual((pucrp.x, pucrp.y), (-4.5e16, 5.9e17))   # position2D
        self.assertAlmostEqual(pucrp.security, -0.851)
        vizinho = systems[30003675]                                # sem position2D:
        self.assertEqual((vizinho.x, vizinho.y), (1.0e16, 2.0e16))  # (x, -z)
        # arquivo de segurança separado, quando existe, manda; ausente mantém o do sistema
        merged = {s.system_id: s.security for s in apply_security(systems.values(), {})}
        self.assertAlmostEqual(merged[30003674], -0.851)

    def test_nested_destination_gates(self) -> None:
        gates = parse_gates(CCP_STARGATES)
        self.assertEqual([g.canonical for g in gates], [(30003674, 30003675)])
