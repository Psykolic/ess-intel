"""Persistência do RSS do DOTLAN (`dotlan_events`, `dotlan_feeds`).

- **dedupe por `source_id`** (`INSERT OR IGNORE`): reimportar o mesmo feed não
  duplica; duplicatas são contadas, não sobrescritas;
- itens e estado do feed gravados **na mesma transação**;
- falha (rede/RSS ilegível) só atualiza o estado do feed — nada importado
  antes é apagado;
- `system_id`/`region_id` só chegam preenchidos quando a associação foi
  verificada contra o SDE local (ver `dotlan.importer.associate`).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ...dotlan.models import now_utc_iso

if TYPE_CHECKING:  # pragma: no cover
    from ...dotlan.importer import Association
    from ...dotlan.models import DotlanItem


@dataclass
class FeedWriteResult:
    new_source_ids: list[str] = field(default_factory=list)
    duplicates: int = 0
    linked: int = 0
    promoted: int = 0       # duplicatas que ganharam associação agora


def record_feed(
    conn: sqlite3.Connection,
    feed_key: str,
    entries: Sequence[tuple[DotlanItem, Association]],
    *,
    received_at: str | None = None,
) -> FeedWriteResult:
    """Grava os itens do feed + o estado do feed em **uma transação**."""
    received = received_at or now_utc_iso()
    result = FeedWriteResult()
    with conn:
        for item, assoc in entries:
            if assoc.is_linked:
                result.linked += 1
            cursor = conn.execute(
                "INSERT OR IGNORE INTO dotlan_events "
                "(source_id, system_id, region_id, title, link, published_at, "
                " received_at, raw_xml, category, constellation_id, association, feed_key) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item.source_id,
                    assoc.system_id,
                    assoc.region_id,
                    item.title,
                    item.link,
                    item.published_at,
                    received,
                    item.raw_xml,
                    item.category,
                    assoc.constellation_id,
                    assoc.kind,
                    feed_key,
                ),
            )
            if cursor.rowcount > 0:
                result.new_source_ids.append(item.source_id)
                continue
            result.duplicates += 1
            if assoc.is_linked:
                # item gravado antes sem associação (ex.: SDE ainda ausente):
                # promove; nunca rebaixa nem troca uma associação existente
                promoted = conn.execute(
                    "UPDATE dotlan_events SET system_id = ?, region_id = ?, "
                    "constellation_id = ?, association = ? "
                    "WHERE source_id = ? AND (association IS NULL OR association = 'nenhuma')",
                    (assoc.system_id, assoc.region_id, assoc.constellation_id,
                     assoc.kind, item.source_id),
                )
                result.promoted += promoted.rowcount
        conn.execute(
            "INSERT INTO dotlan_feeds (feed_key, last_attempt, last_success, last_error, "
            " items_seen, items_linked) VALUES (?, ?, ?, NULL, ?, ?) "
            "ON CONFLICT(feed_key) DO UPDATE SET last_attempt = excluded.last_attempt, "
            "last_success = excluded.last_success, last_error = NULL, "
            "items_seen = excluded.items_seen, items_linked = excluded.items_linked",
            (feed_key, received, received, len(entries), result.linked),
        )
    return result


def record_failure(
    conn: sqlite3.Connection,
    feed_key: str,
    error: str,
    *,
    attempt_at: str | None = None,
) -> None:
    """Registra "RSS indisponível/ilegível" sem tocar nos itens já gravados."""
    attempt = attempt_at or now_utc_iso()
    with conn:
        conn.execute(
            "INSERT INTO dotlan_feeds (feed_key, last_attempt, last_success, last_error) "
            "VALUES (?, ?, NULL, ?) "
            "ON CONFLICT(feed_key) DO UPDATE SET last_attempt = excluded.last_attempt, "
            "last_error = excluded.last_error",
            (feed_key, attempt, error),
        )


def feed_statuses(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT * FROM dotlan_feeds ORDER BY feed_key").fetchall())


def count_dotlan_events(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) FROM dotlan_events").fetchone()
    return int(row[0] or 0)


def list_dotlan_events(
    conn: sqlite3.Connection,
    *,
    system_id: int | None = None,
    region_id: int | None = None,
    limit: int = 20,
) -> list[sqlite3.Row]:
    """Itens por data de publicação (mais recente primeiro).

    Com `system_id` **e** `region_id`: itens do sistema mais os da região
    que não citam sistema (ex.: incursão na constelação) — o "contexto" do
    painel de detalhe.
    """
    base = (
        "SELECT d.*, s.name AS system_name, r.name AS region_name "
        "FROM dotlan_events d "
        "LEFT JOIN systems s ON s.system_id = d.system_id "
        "LEFT JOIN regions r ON r.region_id = d.region_id "
    )
    order = " ORDER BY d.published_at DESC, d.event_id DESC LIMIT ?"
    if system_id is not None and region_id is not None:
        rows = conn.execute(
            base + "WHERE d.system_id = ? OR (d.system_id IS NULL AND d.region_id = ?)" + order,
            (int(system_id), int(region_id), int(limit)),
        )
    elif system_id is not None:
        rows = conn.execute(base + "WHERE d.system_id = ?" + order, (int(system_id), int(limit)))
    elif region_id is not None:
        rows = conn.execute(base + "WHERE d.region_id = ?" + order, (int(region_id), int(limit)))
    else:
        rows = conn.execute(base + order, (int(limit),))
    return list(rows.fetchall())


__all__ = [
    "FeedWriteResult",
    "count_dotlan_events",
    "feed_statuses",
    "list_dotlan_events",
    "record_failure",
    "record_feed",
]
