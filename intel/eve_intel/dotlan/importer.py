"""Associação ao SDE local e importação do RSS do DOTLAN.

Associação (especificação: "associá-lo a sistema ou região"; sem associação
confiável → manter o link e mostrar o estado):

1. exatamente **um** sistema citado (typeID 5) que existe no SDE local **com o
   mesmo nome** → associação `sistema` (região vem do SDE);
2. senão, exatamente **uma** região citada (typeID 3) que existe no SDE local
   com o mesmo nome → associação `regiao` (ex.: incursão numa constelação);
3. senão → `nenhuma` (IDs nulos; item guardado só como evidência).

ID presente mas nome divergente = não confiável (`nenhuma`), nunca "chuta".

`check_feed` interpreta sem gravar (a etapa "validar antes de habilitar");
`import_feed` grava. Nada aqui toca `chat_events`/`mentions`/`alerts`: o
DOTLAN é contexto, não presença — sem pulso, sem som, sem estado de sistema.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from ..db.repositories.dotlan import record_failure, record_feed
from .client import DotlanClient, DotlanHTTPError
from .models import (
    TYPE_CONSTELLATION,
    TYPE_REGION,
    TYPE_SYSTEM,
    DotlanItem,
    DotlanParseError,
    parse_feed,
)

KIND_SYSTEM = "sistema"
KIND_REGION = "regiao"
KIND_NONE = "nenhuma"


@dataclass(frozen=True)
class Association:
    kind: str                       # sistema | regiao | nenhuma
    system_id: int | None = None
    region_id: int | None = None
    constellation_id: int | None = None
    label: str = ""                 # nome legível do alvo (sistema/região)
    reason: str = ""                # por que não associou (quando `nenhuma`)

    @property
    def is_linked(self) -> bool:
        return self.kind != KIND_NONE


@dataclass
class FeedReport:
    feed_key: str
    source: str                     # URL consultada ou caminho do arquivo
    feed_title: str = ""
    title_matches: bool = True
    entries: list[tuple[DotlanItem, Association]] = field(default_factory=list)
    skipped: int = 0
    new: int = 0
    duplicates: int = 0
    promoted: int = 0
    error: str | None = None
    written: bool = False

    @property
    def linked(self) -> int:
        return sum(1 for _item, assoc in self.entries if assoc.is_linked)


# ---------------------------------------------------------------------- #


def _same_name(a: str, b: str) -> bool:
    def norm(value: str) -> str:
        return " ".join(value.replace("_", " ").split()).casefold()

    return norm(a) == norm(b)


def associate(conn: sqlite3.Connection, item: DotlanItem) -> Association:
    systems = item.refs_of(TYPE_SYSTEM)
    regions = item.refs_of(TYPE_REGION)
    constellations = item.refs_of(TYPE_CONSTELLATION)
    constellation_id = constellations[0].item_id if len(constellations) == 1 else None

    reason = ""
    if len(systems) == 1:
        ref = systems[0]
        row = conn.execute(
            "SELECT system_id, name, region_id FROM systems WHERE system_id = ?",
            (ref.item_id,),
        ).fetchone()
        if row is not None and _same_name(row["name"], ref.name):
            return Association(
                KIND_SYSTEM,
                system_id=int(row["system_id"]),
                region_id=int(row["region_id"]),
                constellation_id=constellation_id,
                label=row["name"],
            )
        if row is not None:
            return Association(
                KIND_NONE,
                constellation_id=constellation_id,
                reason=f"sistema {ref.item_id}: nome '{ref.name}' ≠ SDE '{row['name']}'",
            )
        reason = f"sistema {ref.item_id} ({ref.name}) fora do SDE local"
    elif len(systems) > 1:
        reason = f"{len(systems)} sistemas citados"

    if len(regions) == 1:
        ref = regions[0]
        row = conn.execute(
            "SELECT region_id, name FROM regions WHERE region_id = ?", (ref.item_id,)
        ).fetchone()
        if row is not None and _same_name(row["name"], ref.name):
            return Association(
                KIND_REGION,
                region_id=int(row["region_id"]),
                constellation_id=constellation_id,
                label=row["name"],
            )
        if row is not None:
            return Association(
                KIND_NONE,
                constellation_id=constellation_id,
                reason=f"região {ref.item_id}: nome '{ref.name}' ≠ SDE '{row['name']}'",
            )
        reason = (reason + "; " if reason else "") + (
            f"região {ref.item_id} ({ref.name}) fora do SDE local"
        )
    elif not reason:
        reason = "sem sistema/região identificável"

    return Association(KIND_NONE, constellation_id=constellation_id, reason=reason)


def _interpret(conn: sqlite3.Connection, report: FeedReport, body: bytes | str) -> None:
    feed = parse_feed(body)
    report.feed_title = feed.title
    report.title_matches = feed.title.rstrip().endswith(f"- {report.feed_key}")
    report.skipped = feed.skipped
    report.entries = [(item, associate(conn, item)) for item in feed.items]


def check_feed(
    conn: sqlite3.Connection,
    feed_key: str,
    *,
    client: DotlanClient | None = None,
    body: bytes | str | None = None,
    source: str | None = None,
) -> FeedReport:
    """Baixa (ou usa `body`), interpreta e associa — **sem gravar nada**."""
    client = client or DotlanClient()
    report = FeedReport(feed_key=feed_key, source=source or client.feed_url(feed_key))
    try:
        if body is None:
            body = client.fetch_feed(feed_key)
        _interpret(conn, report, body)
    except DotlanHTTPError as exc:
        report.error = f"RSS indisponível: {exc}"
    except DotlanParseError as exc:
        report.error = f"RSS ilegível: {exc}"
    return report


def import_feed(
    conn: sqlite3.Connection,
    feed_key: str,
    *,
    client: DotlanClient | None = None,
    body: bytes | str | None = None,
    source: str | None = None,
    received_at: str | None = None,
) -> FeedReport:
    """Como `check_feed`, mas grava itens + estado (ou só o estado da falha)."""
    report = check_feed(conn, feed_key, client=client, body=body, source=source)
    if report.error:
        record_failure(conn, feed_key, report.error, attempt_at=received_at)
        return report
    result = record_feed(conn, feed_key, report.entries, received_at=received_at)
    report.new = len(result.new_source_ids)
    report.duplicates = result.duplicates
    report.promoted = result.promoted
    report.written = True
    return report


__all__ = [
    "KIND_NONE",
    "KIND_REGION",
    "KIND_SYSTEM",
    "Association",
    "FeedReport",
    "associate",
    "check_feed",
    "import_feed",
]
