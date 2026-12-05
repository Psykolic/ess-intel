"""Fixtures sintéticas de SDE (zip e pasta) para testes da fase 1A.

Topologia (versão `test`):

    H(101) -- 102 -- 103 -- 104 -- 105 -- 106 -- 107 -- 201 -- 202 -- 203
    [---- região 10000001 -----]        [---- região 10000002 -----]

    300: sistema isolado (sem gates) na região 10000001

Home 101 → distâncias: 101=0 … 107=6; 201=7; 202=8; 203=9; 300=sem rota.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

REGION_A = 10000001
REGION_B = 10000002
HOME_ID = 101
LAST_IN_RANGE_ID = 106  # 5º jump
SIXTH_ID = 107  # 6º jump, fora da faixa 0-5

REGIONS_YAML = f"""\
- regionID: {REGION_A}
  name:
    en: Regiao Alfa
    de: Region Alpha
- regionID: {REGION_B}
  name: Regiao Beta
"""

SYSTEMS_YAML = """\
- solarSystemID: 101
  solarSystemName: Home-One
  regionID: 10000001
  x: 0
  y: 0
  z: 0
- solarSystemID: 102
  solarSystemName: Dois
  regionID: 10000001
  x: 1
  y: 2
- solarSystemID: 103
  solarSystemName: Tres
  regionID: 10000001
  x: 2
  y: 4
- solarSystemID: 104
  solarSystemName: Quatro
  regionID: 10000001
  x: 3
  y: 6
- solarSystemID: 105
  solarSystemName: Cinco
  regionID: 10000001
  x: 4
  y: 8
- solarSystemID: 106
  solarSystemName: Seis
  regionID: 10000001
  x: 5
  y: 10
- solarSystemID: 107
  solarSystemName: Sete
  regionID: 10000001
  x: 6
  y: 12
- solarSystemID: 201
  solarSystemName: VinteUm
  regionID: 10000002
  x: 7
  y: 14
- solarSystemID: 202
  solarSystemName: VinteDois
  regionID: 10000002
  x: 8
  y: 16
- solarSystemID: 203
  solarSystemName: VinteTres
  regionID: 10000002
  x: 9
  y: 18
- solarSystemID: 300
  solarSystemName: Isolado
  regionID: 10000001
  x: 10
  y: 20
"""

# Cada sistema tem um stargate (id = system_id * 10) apontando para o stargate
# do vizinho; 300 não tem stargate; o stargate 9999 aponta para destino
# inexistente (robustness).
STARGATES_YAML = """\
- stargateID: 1010
  solarSystemID: 101
  typeID: 16
  destination: 1020
- stargateID: 1020
  solarSystemID: 102
  typeID: 16
  destination: 1010
- stargateID: 1020
  solarSystemID: 102
  typeID: 16
  destination: 1030
- stargateID: 1030
  solarSystemID: 103
  typeID: 16
  destination: 1020
- stargateID: 1030
  solarSystemID: 103
  typeID: 16
  destination: 1040
- stargateID: 1040
  solarSystemID: 104
  typeID: 16
  destination: 1030
- stargateID: 1040
  solarSystemID: 104
  typeID: 16
  destination: 1050
- stargateID: 1050
  solarSystemID: 105
  typeID: 16
  destination: 1040
- stargateID: 1050
  solarSystemID: 105
  typeID: 16
  destination: 1060
- stargateID: 1060
  solarSystemID: 106
  typeID: 16
  destination: 1050
- stargateID: 1060
  solarSystemID: 106
  typeID: 16
  destination: 1070
- stargateID: 1070
  solarSystemID: 107
  typeID: 16
  destination: 1060
- stargateID: 1070
  solarSystemID: 107
  typeID: 16
  destination: 2010
- stargateID: 2010
  solarSystemID: 201
  typeID: 16
  destination: 1070
- stargateID: 2010
  solarSystemID: 201
  typeID: 16
  destination: 2020
- stargateID: 2020
  solarSystemID: 202
  typeID: 16
  destination: 2010
- stargateID: 2020
  solarSystemID: 202
  typeID: 16
  destination: 2030
- stargateID: 2030
  solarSystemID: 203
  typeID: 16
  destination: 2020
- stargateID: 9999
  solarSystemID: 101
  typeID: 16
  destination: 8888
"""

SECURITY_YAML = """\
- solarSystemID: 101
  security: 0.9
- solarSystemID: 102
  security: 0.8
- solarSystemID: 106
  security: -0.1
- solarSystemID: 201
  security: 0.0
"""

SECURITY_CSV = """\
solarSystemID,security,roundsToZero
102,0.8,1
106,-0.1,1
201,0.0,1
"""

PHOBOS = json.dumps({"buildNumber": "test-build-42", "releaseDate": "2026-11-26"})


def sde_files(with_security_csv: bool = False) -> dict[str, str]:
    files = {
        "sde/map/mapRegions.yaml": REGIONS_YAML,
        "sde/map/mapSolarSystems.yaml": SYSTEMS_YAML,
        "sde/map/mapStargates.yaml": STARGATES_YAML,
    }
    if with_security_csv:
        files["sde/map/mapSolarSystemSecurity.csv"] = SECURITY_CSV
    else:
        files["sde/map/mapSolarSystemSecurity.yaml"] = SECURITY_YAML
    return files


def make_sde_dir(base: Path, with_security_csv: bool = False) -> Path:
    """SDE extraído (pasta com prefixo sde/map/)."""
    root = base / "sde-extraido-test-build-42"
    for member, content in sde_files(with_security_csv).items():
        target = root / member
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (root / "phobos").write_text(PHOBOS, encoding="utf-8")
    return root


def make_sde_zip(
    base: Path,
    name: str = "sde-test-build-42.zip",
    with_security_csv: bool = False,
) -> Path:
    """SDE empacotado (zip oficial-like)."""
    target = base / name
    with zipfile.ZipFile(target, "w") as archive:
        for member, content in sde_files(with_security_csv).items():
            archive.writestr(member, content)
        archive.writestr("phobos", PHOBOS)
    return target
