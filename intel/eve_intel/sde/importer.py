"""Importação do SDE para o banco: container → parsers → transação.

Uso típico (CLI):
    python -m eve_intel --import-sde C:\\Downloads\\sde-12345.zip

Após importar, quem chamou calcula as distâncias do home atual
(`recompute_distances_for_prefs`).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..db.repositories.sde import replace_topology
from ..utils.logging import get_logger
from .models import Gate, Region, SdeDataset, SdeVersion, System
from .parsers import (
    apply_security,
    parse_gates,
    parse_regions,
    parse_security,
    parse_systems,
)
from .reader import (
    SdeContainer,
    SdeReadError,
    open_container,
    read_member_text,
    security_member,
)

log = get_logger("sde.importer")


def parse_dataset(container: SdeContainer) -> SdeDataset:
    """Lê e interpreta todos os membros relevantes do container."""
    regions_text = read_member_text(container, "mapRegions.yaml")
    systems_text = read_member_text(container, "mapSolarSystems.yaml")
    gates_text = read_member_text(container, "mapStargates.yaml")

    regions: list[Region] = parse_regions(regions_text or "")
    systems: list[System] = parse_systems(systems_text or "")
    gates: list[Gate] = parse_gates(gates_text or "")

    security_member_name = security_member(container)
    if security_member_name is None:
        # formato atual traz `securityStatus` no próprio sistema; só avisa se
        # nem isso existir (versões muito antigas)
        if systems and all(s.security is None for s in systems):
            log.warning("SDE sem seguranca por sistema; sistemas ficam com security=None")
    else:
        raw = container.read_member(security_member_name).decode("utf-8", errors="replace")
        is_csv = security_member_name.lower().endswith(".csv")
        security = parse_security(raw, is_csv=is_csv)
        systems = apply_security(systems, security)

    build = container.build()
    source = container.describe()
    log.info(
        "SDE %s: %d regioes, %d sistemas, %d gates",
        build,
        len(regions),
        len(systems),
        len(gates),
    )
    return SdeDataset(
        build=build, source=source, regions=regions, systems=systems, gates=gates
    )


def import_sde(
    conn: sqlite3.Connection, path_or_url: Path | str, force: bool = False
) -> SdeVersion:
    """Importa um SDE local (zip/pasta) ou remoto (URL http/https).

    Downloads vão para o cache em `user_data_dir()/sde-cache`.
    """
    source = str(path_or_url)
    if source.startswith(("http://", "https://")):
        from ..utils.paths import user_data_dir
        from .reader import download_sde

        log.info("baixando SDE: %s", path_or_url)
        target = download_sde(path_or_url, user_data_dir(create=True) / "sde-cache")
        container = open_container(target)
    else:
        path = Path(source)
        if not path.exists():
            raise SdeReadError(f"SDE nao encontrado: {path}")
        container = open_container(path)

    dataset = parse_dataset(container)
    if not dataset.systems:
        raise SdeReadError("SDE sem sistemas: arquivo correto?")

    version = replace_topology(conn, dataset, force=force)
    log.info(
        "SDE aplicado: build=%s sistemas=%d regioes=%d gates=%d",
        version.build,
        version.systems,
        version.regions,
        version.gates,
    )
    return version
