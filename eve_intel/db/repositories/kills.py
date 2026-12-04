"""Persistência de kills e cursor do R2Z2 (`kills`, `zkill_cursor`).

Regras da especificação:

- **cursor e resultado na mesma transação** — `record_package` grava as kills
  do pacote e o cursor juntos (nada de banco pela metade);
- **cursor salvo inclusive ao descartar itens fora do escopo** (seção 4) —
  `record_package` avança o cursor mesmo quando toda a lista é descartada;
- **killmail_id único**: reprocessar o mesmo pacote não duplica linha
  (`INSERT OR IGNORE`); duplicatas são contadas, não sobrescritas;
- **ordem temporal** consultas ordenam por `combat_at` (hora do combate),
  não pelo recebimento — "kill publicada após um clear" posiciona pelo
  horário do combate (seção 3).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ...zkill.models import Killmail, ZKillCursor, cursor_from_row

ScopeCheck = Callable[[int | None], bool]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class PackageResult:
    """O que um pacote deixou no banco."""

    new_killmail_ids: list[int] = field(default_factory=list)
    duplicates: int = 0
    out_of_scope: int = 0
    cursor_sequence: int | None = None


def get_cursor(conn: sqlite3.Connection) -> ZKillCursor | None:
    row = conn.execute("SELECT * FROM zkill_cursor WHERE id = 1").fetchone()
    return cursor_from_row(row)


def save_cursor(
    conn: sqlite3.Connection,
    sequence: int,
    *,
    last_success: str | None = None,
    last_attempt: str | None = None,
    gap_detected: bool = False,
) -> None:
    """Grava (ou atualiza) o cursor único. Use dentro de transação do chamador.

    `last_success` NÃO admite nulo no schema: na criação do cursor (primeira
    execução) ele vale o instante da tentativa — ver a sequência já é sucesso.
    """
    if last_success is None:
        last_success = last_attempt or _now()
    if last_attempt is None:
        last_attempt = last_success
    conn.execute(
        "INSERT INTO zkill_cursor (id, sequence, last_success, last_attempt, gap_detected) "
        "VALUES (1, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET sequence = excluded.sequence, "
        "last_success = excluded.last_success, "
        "last_attempt = excluded.last_attempt, "
        "gap_detected = excluded.gap_detected",
        (int(sequence), last_success, last_attempt, 1 if gap_detected else 0),
    )


def record_package(
    conn: sqlite3.Connection,
    kills: Sequence[Killmail],
    *,
    cursor_sequence: int,
    scope: ScopeCheck | None = None,
    received_at: str | None = None,
    gap_detected: bool = False,
) -> PackageResult:
    """Grava kills + cursor em **uma transação**.

    Kills fora do escopo (sistema fora do SDE local) são descartadas mas
    contadas — o cursor avança igual (seção 4).
    """
    result = PackageResult(cursor_sequence=int(cursor_sequence))
    received = received_at or _now()

    with conn:
        for kill in kills:
            scope_ok = scope(kill.solar_system_id) if scope is not None else kill.is_located
            if not scope_ok:
                result.out_of_scope += 1
                continue
            inserted = _insert_kill(conn, kill, received)
            if inserted:
                result.new_killmail_ids.append(kill.killmail_id)
            else:
                result.duplicates += 1
        save_cursor(
            conn,
            cursor_sequence,
            last_success=received,
            last_attempt=received,
            gap_detected=gap_detected,
        )
    return result


def _insert_kill(conn: sqlite3.Connection, kill: Killmail, received_at: str) -> bool:
    cursor = conn.execute(
        "INSERT OR IGNORE INTO kills "
        "(killmail_id, system_id, ship_type_id, victim_char_id, victim_corp_id, "
        " victim_alli_id, attackers_json, combat_at, published_at, received_at, "
        " source, zkill_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'zkill_r2z2', ?)",
        (
            int(kill.killmail_id),
            int(kill.solar_system_id) if kill.solar_system_id is not None else None,
            kill.victim.ship_type_id,
            kill.victim.character_id,
            kill.victim.corporation_id,
            kill.victim.alliance_id,
            _attackers_json(kill.attackers),
            kill.combat_at,
            kill.published_at,
            received_at,
            kill.zkill_url,
        ),
    )
    return cursor.rowcount > 0


def _attackers_json(attackers: Iterable) -> str:
    rows = []
    from dataclasses import asdict

    for attacker in attackers:
        rows.append(asdict(attacker))
    return json.dumps(rows, ensure_ascii=False)


def kill_exists(conn: sqlite3.Connection, killmail_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM kills WHERE killmail_id = ?", (int(killmail_id),)
    ).fetchone()
    return row is not None


def count_kills(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS total FROM kills").fetchone()
    return int(row["total"] or 0)


def list_kills(
    conn: sqlite3.Connection,
    *,
    system_id: int | None = None,
    limit: int = 50,
) -> list[sqlite3.Row]:
    """Kills recentes por **horário do combate** (opcionalmente por sistema)."""
    if system_id is None:
        rows = conn.execute(
            "SELECT k.*, s.name AS system_name FROM kills k "
            "JOIN systems s ON s.system_id = k.system_id "
            "ORDER BY k.combat_at DESC, k.killmail_id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT k.*, s.name AS system_name FROM kills k "
            "JOIN systems s ON s.system_id = k.system_id "
            "WHERE k.system_id = ? "
            "ORDER BY k.combat_at DESC, k.killmail_id DESC LIMIT ?",
            (int(system_id), int(limit)),
        ).fetchall()
    return list(rows)


def get_kill(conn: sqlite3.Connection, killmail_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT k.*, s.name AS system_name FROM kills k "
        "JOIN systems s ON s.system_id = k.system_id WHERE k.killmail_id = ?",
        (int(killmail_id),),
    ).fetchone()


def clear_gap_flag(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("UPDATE zkill_cursor SET gap_detected = 0 WHERE id = 1")


__all__ = [
    "PackageResult",
    "clear_gap_flag",
    "count_kills",
    "get_cursor",
    "get_kill",
    "kill_exists",
    "list_kills",
    "record_package",
    "save_cursor",
]
