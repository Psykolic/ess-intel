"""Ciclo de vida da conexao SQLite.

Responsabilidades (fase 0):

- abrir o banco no caminho resolvido (ver `utils.paths`);
- aplicar pragmas (WAL, foreign_keys, busy_timeout) — WAL permite leitores
  concorrentes ao escritor serializado das fases seguintes;
- aplicar o schema versionado de forma idempotente;
- expor uma conexao unica por processo (threads usam `check_same_thread=False`
  e a serializacao de escrita sera feita pela fila do escritor).

Nao ha pool nem thread propria aqui: o escritor serializado (fase 2C) nasce como
uma camada acima desta.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_FILENAME = "schema.sql"


def load_schema_sql() -> str:
    """Le o DDL empacotado."""
    schema_file = Path(__file__).with_name(SCHEMA_FILENAME)
    return schema_file.read_text(encoding="utf-8")


class Database:
    """Fabrica e detentora da conexao unica do processo."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None

    # ------------------------------------------------------------------ #

    def connect(self) -> sqlite3.Connection:
        """Abre (ou reutiliza) a conexao do processo."""
        if self._conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self.path),
                timeout=30.0,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            self._apply_pragmas(conn)
            self._conn = conn
        return self._conn

    @staticmethod
    def _apply_pragmas(conn: sqlite3.Connection) -> None:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")

    # ------------------------------------------------------------------ #

    def init_schema(self, conn: sqlite3.Connection | None = None) -> list[str]:
        """Aplica o schema; retorna as tabelas existentes ao final."""
        from .migrations import apply_migrations

        connection = conn or self.connect()
        connection.executescript(load_schema_sql())  # executescript já faz COMMIT
        apply_migrations(connection)  # colunas novas em tabelas antigas
        connection.commit()
        return list_tables(connection)

    def is_initialized(self, conn: sqlite3.Connection | None = None) -> bool:
        """True se as tabelas nucleares ja existem."""
        connection = conn or self.connect()
        required = {"systems", "chat_events", "kills"}
        found = set(list_tables(connection))
        return required.issubset(found)

    # ------------------------------------------------------------------ #

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    def __enter__(self) -> Database:
        self.connect()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def list_tables(conn: sqlite3.Connection) -> list[str]:
    """Nomes das tabelas do usuario (sem as internas do SQLite)."""
    rows = conn.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name"
    ).fetchall()
    return [row[0] for row in rows]


def connect(path: Path | str, init_schema: bool = True) -> tuple[Database, sqlite3.Connection]:
    """Atalho: abre banco, aplica schema e devolve (Database, conexao)."""
    db = Database(path)
    conn = db.connect()
    if init_schema:
        db.init_schema(conn)
    return db, conn


def open_read_connection(path: Path | str) -> sqlite3.Connection:
    """Conexão de leitura para a GUI (WAL permite leitores concorrentes)."""
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn
