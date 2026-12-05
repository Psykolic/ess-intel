"""Acesso a dados: schema SQLite e ciclo de vida da conexao."""

from .connection import (
    Database,
    connect,
    list_tables,
    load_schema_sql,
    open_read_connection,
)

__all__ = [
    "Database",
    "connect",
    "list_tables",
    "load_schema_sql",
    "open_read_connection",
]
