"""Persistência de alertas sonoros (`alerts`).

Especificação, seção 3, passo 4: "criar um registro de som único por evento".
A unicidade `UNIQUE (event_id, system_id)` protege a gravação; a política de
**um som por evento** (mesmo citando vários sistemas) vive em
`intel/alerts.py:choose_sound` — quem chama grava no máximo uma linha.

`sound_pending` permite à retomada distinguir o que já soou: na prática o som
toca logo após o commit, e um alerta sem execução conhecida nunca é repetido
(a regra é evitar alarme repetido, não garantir entrega).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from ...intel.alerts import AlertPlan, AlertRecord


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_alert(
    conn: sqlite3.Connection, event_id: int, plan: AlertPlan, *, emitted_at: datetime | None = None
) -> int | None:
    """Grava o alerta; devolve o `alert_id` ou None se já existia.

    `INSERT OR IGNORE` na chave (evento, sistema): um evento com vários sistemas
    citados nunca duplica linha — e o som, um por evento, é escolhido antes.
    """
    when = emitted_at or datetime.now(timezone.utc)
    with conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO alerts "
            "(event_id, system_id, distance, reason, emitted_at) VALUES (?, ?, ?, ?, ?)",
            (int(event_id), plan.system_id, plan.distance, plan.reason, when.isoformat()),
        )
        if cursor.rowcount and cursor.lastrowid:
            return int(cursor.lastrowid)
        return None


def record_alert_record(conn: sqlite3.Connection, record: AlertRecord) -> int | None:
    """Grava a partir de um `AlertRecord` já montado."""
    plan = AlertPlan(
        system_id=record.system_id,
        system_name="",
        distance=record.distance,
        mention_class="",
        reason=record.reason,
    )
    return record_alert(conn, record.event_id, plan, emitted_at=record.emitted_at)


def alert_exists(conn: sqlite3.Connection, event_id: int, system_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM alerts WHERE event_id = ? AND system_id = ?",
        (int(event_id), int(system_id)),
    ).fetchone()
    return row is not None


def count_alerts(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS total FROM alerts").fetchone()
    return int(row["total"])


def list_alerts(conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
    """Alertas recentes com sistema, evento e distância (para feed/status)."""
    return conn.execute(
        "SELECT a.*, s.name AS system_name, e.author, e.original_text, e.channel "
        "FROM alerts a "
        "JOIN systems s ON s.system_id = a.system_id "
        "JOIN chat_events e ON e.event_id = a.event_id "
        "ORDER BY a.alert_id DESC LIMIT ?",
        (int(limit),),
    ).fetchall()


def alerts_for_event(conn: sqlite3.Connection, event_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT a.*, s.name AS system_name FROM alerts a "
        "JOIN systems s ON s.system_id = a.system_id WHERE a.event_id = ? "
        "ORDER BY a.alert_id",
        (int(event_id),),
    ).fetchall()


__all__ = [
    "alert_exists",
    "alerts_for_event",
    "count_alerts",
    "list_alerts",
    "record_alert",
    "record_alert_record",
]
