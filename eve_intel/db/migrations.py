"""Migrações incrementais do schema (aplicadas depois do `schema.sql`).

`CREATE TABLE IF NOT EXISTS` cria tabelas novas mas não acrescenta colunas a
tabelas que já existem — cada passo aqui é idempotente e guardado por
`PRAGMA table_info`. A versão fica em `schema_meta.schema_version`.

- 2 → 3 (fase 3B): `dotlan_events` ganha `category`, `constellation_id`,
  `association`, `feed_key`; a tabela `dotlan_feeds` vem do próprio
  `schema.sql`.
"""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 3

_DOTLAN_COLUMNS = (
    ("category", "TEXT"),
    ("constellation_id", "INTEGER"),
    ("association", "TEXT"),
    ("feed_key", "TEXT"),
)


def columns_of(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'schema_version'"
    ).fetchone()
    try:
        return int(row[0]) if row else 0
    except (TypeError, ValueError):
        return 0


def apply_migrations(conn: sqlite3.Connection) -> int:
    """Leva o banco à versão atual; devolve a versão final."""
    existing = columns_of(conn, "dotlan_events")
    for name, sql_type in _DOTLAN_COLUMNS:
        if name not in existing:
            conn.execute(f"ALTER TABLE dotlan_events ADD COLUMN {name} {sql_type}")
    if schema_version(conn) < SCHEMA_VERSION:
        conn.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(SCHEMA_VERSION),),
        )
    return schema_version(conn)


__all__ = ["SCHEMA_VERSION", "apply_migrations", "columns_of", "schema_version"]
