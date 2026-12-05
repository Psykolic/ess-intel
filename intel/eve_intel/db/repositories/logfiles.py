"""Persistência de arquivos de log monitorados (`log_files`).

Regra central: o `offset` só guarda **byte completo confirmado** — a linha
parcial fica no buffer do tailer e é relida na próxima rodada (especificação,
seção 3, passo 1: "retomar os arquivos conhecidos pelo último byte completo").
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from ...logs.models import LogFileMeta


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def upsert_log_file(
    conn: sqlite3.Connection,
    meta: LogFileMeta,
    *,
    offset: int | None = None,
    active: bool = True,
) -> int:
    """Cria ou atualiza o registro do arquivo; devolve o `file_id`.

    Metadados de sessão são atualizados quando o arquivo é (re)descoberto;
    `offset` só é gravado quando informado (nunca regride sozinho).
    """
    now = _now()
    row = conn.execute(
        "SELECT file_id, offset FROM log_files WHERE path = ?", (str(meta.path),)
    ).fetchone()

    with conn:
        if row is None:
            cursor = conn.execute(
                "INSERT INTO log_files (path, session_id, channel, observer, "
                "encoding, offset, active, first_seen, last_check) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (
                    str(meta.path),
                    meta.session_id,
                    meta.channel,
                    meta.listener,
                    meta.encoding,
                    offset if offset is not None else 0,
                    now,
                    now,
                ),
            )
            return int(cursor.lastrowid)

        conn.execute(
            "UPDATE log_files SET session_id = ?, channel = ?, observer = ?, "
            "encoding = ?, active = ?, last_check = ?"
            + (", offset = ?" if offset is not None else "")
            + " WHERE file_id = ?",
            (
                meta.session_id,
                meta.channel,
                meta.listener,
                meta.encoding,
                1 if active else 0,
                now,
            )
            + ((offset,) if offset is not None else ())
            + (row["file_id"],),
        )
        return int(row["file_id"])


def confirmed_offset(conn: sqlite3.Connection, path) -> int | None:
    """Offset confirmado de um arquivo conhecido (None = desconhecido)."""
    row = conn.execute(
        "SELECT offset FROM log_files WHERE path = ?", (str(path),)
    ).fetchone()
    return int(row["offset"]) if row else None


def get_log_file(conn: sqlite3.Connection, path) -> sqlite3.Row | None:
    row = conn.execute(
        "SELECT * FROM log_files WHERE path = ?", (str(path),)
    ).fetchone()
    return row


def mark_offset(conn: sqlite3.Connection, path, offset: int) -> None:
    """Avança o offset confirmado de um arquivo."""
    with conn:
        conn.execute(
            "UPDATE log_files SET offset = ?, last_check = ? WHERE path = ?",
            (int(offset), _now(), str(path)),
        )


def set_active(conn: sqlite3.Connection, path, active: bool) -> None:
    with conn:
        conn.execute(
            "UPDATE log_files SET active = ?, last_check = ? WHERE path = ?",
            (1 if active else 0, _now(), str(path)),
        )


def list_active(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM log_files WHERE active = 1 ORDER BY path"
    ).fetchall()


def list_known_paths(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT path FROM log_files").fetchall()
    return {row["path"] for row in rows}


def channels_in_use(conn: sqlite3.Connection) -> dict[str, int]:
    """Canais conhecidos → arquivos ativos (para o seletor de canais)."""
    rows = conn.execute(
        "SELECT channel, COUNT(*) AS total FROM log_files "
        "WHERE active = 1 GROUP BY channel ORDER BY channel"
    ).fetchall()
    return {row["channel"]: int(row["total"]) for row in rows}


def deactivate_missing(conn: sqlite3.Connection, keep: set[str]) -> int:
    """Marca inativos os arquivos ativos que não estão mais na pasta."""
    keep = set(keep)
    with conn:
        deactivated = 0
        for row in conn.execute(
            "SELECT file_id, path FROM log_files WHERE active = 1"
        ).fetchall():
            if row["path"] not in keep:
                conn.execute(
                    "UPDATE log_files SET active = 0, last_check = ? WHERE file_id = ?",
                    (_now(), row["file_id"]),
                )
                deactivated += 1
    return deactivated
