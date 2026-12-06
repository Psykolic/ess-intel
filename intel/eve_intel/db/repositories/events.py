"""Persistência de eventos de chat, observações e menções.

Especificação, seção 3, passo 4: **na mesma transação**, gravar o evento lógico
(ou localizar a cópia existente pela chave de deduplicação), associar a
observação do arquivo, registrar a interpretação (menções) e avançar o offset
confirmado. Assim o reprocessamento de uma linha — falha entre transações ou
releitura após restart — nunca duplica evento nem observação.

- sete contas veem a mesma linha → um evento, sete observações, um conjunto de
  menções e (fase 2C) no máximo um som;
- `INSERT OR IGNORE` nas observações (unicidade por arquivo e posição).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from ...intel.models import IntelEvent


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_event(
    conn: sqlite3.Connection,
    event: IntelEvent,
    *,
    file_id: int | None = None,
    line_pos: int | None = None,
    advance_offset_to: int | None = None,
) -> tuple[int, bool, bool]:
    """Grava evento + observação + menções (+ offset) em uma transação.

    Devolve `(event_id, evento_novo, observação_gravada)`.
    """
    with conn:
        row = conn.execute(
            "SELECT event_id FROM chat_events WHERE dedup_key = ?",
            (event.dedup_key,),
        ).fetchone()

        if row is None:
            cursor = conn.execute(
                "INSERT INTO chat_events "
                "(dedup_key, channel, author, eve_time, original_text, received_at, "
                " interpretation) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    event.dedup_key,
                    event.channel,
                    event.author,
                    _eve_time_string(event),
                    event.original_text,
                    event.received_at.isoformat(),
                    _interpretation_json(event.mentions),
                ),
            )
            event_id = int(cursor.lastrowid)
            new_event = True
            for mention in event.mentions:
                conn.execute(
                    "INSERT OR IGNORE INTO mentions "
                    "(event_id, snippet, system_id, ambiguous, class, quantity, "
                    " direction_from, direction_to, occurrence_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        event_id,
                        mention.snippet,
                        mention.system_id,
                        1 if mention.ambiguous else 0,
                        mention.mention_class,
                        mention.quantity,
                        mention.direction_from_id,
                        mention.direction_to_id,
                        mention.occurrence_at,
                    ),
                )
        else:
            event_id = int(row["event_id"])
            new_event = False

        observation_recorded = False
        if file_id is not None and line_pos is not None:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO observations (event_id, file_id, line_pos) "
                "VALUES (?, ?, ?)",
                (event_id, file_id, line_pos),
            )
            observation_recorded = cursor.rowcount > 0

        if advance_offset_to is not None and file_id is not None:
            # nunca regride: o watcher pode já ter avançado além desta linha
            conn.execute(
                "UPDATE log_files SET offset = MAX(offset, ?), last_check = ? "
                "WHERE file_id = ?",
                (int(advance_offset_to), _now(), file_id),
            )

    return event_id, new_event, observation_recorded


def _eve_time_string(event: IntelEvent) -> str:
    """Horário EVE em texto (ISO ingênuo; o cliente não informa fuso)."""
    return event.eve_time_iso or event.eve_time_raw


def _interpretation_json(mentions) -> str | None:
    """Resumo compacto da interpretação (contagem por classe + sinalizações)."""
    if not mentions:
        return None
    counts: dict[str, int] = {}
    for mention in mentions:
        counts[mention.mention_class] = counts.get(mention.mention_class, 0) + 1
    summary: dict[str, object] = {"classes": counts}
    if any(m.ambiguous for m in mentions):
        summary["ambiguous"] = True
    if any(m.unresolved for m in mentions):
        summary["unresolved"] = True
    return json.dumps(summary, ensure_ascii=False, sort_keys=True)


# ---------------------------------------------------------------------- #
# Leituras (CLI, testes e futura GUI)                                     #
# ---------------------------------------------------------------------- #


def event_by_key(conn: sqlite3.Connection, dedup_key: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM chat_events WHERE dedup_key = ?", (dedup_key,)
    ).fetchone()


def get_event(conn: sqlite3.Connection, event_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM chat_events WHERE event_id = ?", (event_id,)
    ).fetchone()


def mentions_of(conn: sqlite3.Connection, event_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT m.*, s.name AS system_name FROM mentions m "
        "LEFT JOIN systems s ON s.system_id = m.system_id "
        "WHERE m.event_id = ? ORDER BY m.mention_id",
        (event_id,),
    ).fetchall()


def observations_of(conn: sqlite3.Connection, event_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT o.*, f.path, f.channel, f.observer FROM observations o "
        "JOIN log_files f ON f.file_id = o.file_id "
        "WHERE o.event_id = ? ORDER BY o.obs_id",
        (event_id,),
    ).fetchall()


def observations_count(conn: sqlite3.Connection, event_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS total FROM observations WHERE event_id = ?", (event_id,)
    ).fetchone()
    return int(row["total"])


def list_events(conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
    """Eventos recentes com sistemas citados e nº de observações (para o feed)."""
    return conn.execute(
        "SELECT e.*, "
        " (SELECT COUNT(*) FROM observations o WHERE o.event_id = e.event_id) "
        "   AS observations, "
        " (SELECT group_concat(DISTINCT COALESCE(s.name, m.snippet)) "
        "    FROM mentions m LEFT JOIN systems s ON s.system_id = m.system_id "
        "    WHERE m.event_id = e.event_id) AS systems "
        "FROM chat_events e ORDER BY e.event_id DESC LIMIT ?",
        (int(limit),),
    ).fetchall()


def count_events(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS total FROM chat_events").fetchone()
    return int(row["total"])


def mentions_by_class(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT class, COUNT(*) AS total FROM mentions GROUP BY class ORDER BY class"
    ).fetchall()
    return {row["class"]: int(row["total"]) for row in rows}


__all__ = [
    "event_by_key",
    "get_event",
    "list_events",
    "mentions_by_class",
    "mentions_of",
    "observations_count",
    "observations_of",
    "record_event",
]
