"""Processador do feed R2Z2: cursor, escopo local, lacunas e recuo.

Especificação, seção 2 (fonte zKillboard) e seção 5 (aceite 2A):

- **primeira execução**: começa na ponta (não varre histórico — mesma política
  dos chatlogs, seção 3 passo 1);
- **ordem**: pacotes do `cursor + 1` até a sequência atual; kills consultadas
  por **horário do combate** (repositório) — kill antiga continua posicionando
  pelo combate;
- **404 na ponta**: pacote ainda não publicado; o cursor fica no último pacote
  gravado e o cliente aplica o cooldown de 6 s;
- **404 no meio** (lacuna): sinaliza `gap_detected`, salta para a sequência
  disponível e **suprime sons de recuperação** (`stats.recovered_kills` para a
  camada de alerta);
- **falha de conexão**: recua sem avançar o cursor (limitação de taxa);
- **fora do escopo** (sistema fora do SDE local): item descartado, cursor
  avança mesmo assim (seção 4: "cursor salvo inclusive ao descartar itens fora
  do escopo").

Rede nunca é tocada aqui: o cliente é injetado (testes offline).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..db.repositories.kills import (
    get_cursor,
    list_kills,
    record_package,
    save_cursor,
)
from ..utils.logging import get_logger
from .client import ZKillClient, ZKillHTTPError
from .models import ZKillCursor, parse_package

log = get_logger("intel.zkill.proc")

DEFAULT_MAX_PACKAGES = 100
GAP_PROBE = 3  # quantos pacotes à frente sondar antes de saltar para a ponta


def local_scope(conn: sqlite3.Connection):
    """Escopo padrão: sistemas conhecidos no SDE importado."""

    def check(system_id: int | None) -> bool:
        if system_id is None:
            return False
        row = conn.execute(
            "SELECT 1 FROM systems WHERE system_id = ?", (int(system_id),)
        ).fetchone()
        return row is not None

    return check


@dataclass
class KillFeedStats:
    """Contadores de uma rodada do feed."""

    packages: int = 0
    kills_new: int = 0
    kills_duplicate: int = 0
    out_of_scope: int = 0
    http_errors: int = 0
    not_found_at_tip: int = 0
    gap_detected: bool = False
    recovered_kills: int = 0        # novas kills em modo recuperação (sem som)
    cursor_before: int | None = None
    cursor_after: int | None = None

    def as_dict(self) -> dict[str, object]:
        return dict(self.__dict__)


@dataclass(frozen=True)
class KillReport:
    """Resultado de um `poll_once`."""

    started_at_tip: bool = False     # primeira execução: cursor nasceu na ponta
    up_to_date: bool = False         # nada novo a buscar
    error: str | None = None         # falha de rede (cursor não avançou)
    stats: KillFeedStats = field(default_factory=KillFeedStats)
    cursor: ZKillCursor | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


class ZKillProcessor:
    """Roda o feed R2Z2 contra o banco local (uma rodada por chamada)."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        client: ZKillClient | None = None,
        scope=None,
        max_packages: int = DEFAULT_MAX_PACKAGES,
        now=None,
    ):
        self.conn = conn
        self.client = client or ZKillClient()
        self.scope = scope if scope is not None else local_scope(conn)
        self.max_packages = max_packages
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.stats = KillFeedStats()

    # ------------------------------------------------------------------ #

    def poll_once(self) -> KillReport:
        """Uma rodada: cursor → pacotes → kills (+ cursor) em transações."""
        self.stats = KillFeedStats()
        cursor = get_cursor(self.conn)
        self.stats.cursor_before = cursor.sequence if cursor else None

        try:
            sequence = self.client.fetch_sequence()
        except ZKillHTTPError as exc:
            self.stats.http_errors += 1
            log.warning("zkillboard: %s", exc)
            self.stats.cursor_after = self.stats.cursor_before
            return KillReport(error=str(exc), stats=self.stats, cursor=cursor)

        if cursor is None or cursor.sequence >= sequence:
            if cursor is None:
                # primeira execução: nasce na ponta (não varre histórico);
                # uma transação própria, senão o cursor some no encerramento
                with self.conn:
                    save_cursor(self.conn, sequence, last_attempt=self._stamp())
                fresh = get_cursor(self.conn)
                self.stats.cursor_after = sequence
                log.info("zkillboard: cursor iniciado na ponta %s", sequence)
                return KillReport(started_at_tip=True, stats=self.stats, cursor=fresh)
            if cursor.sequence > sequence:
                log.warning(
                    "zkillboard: sequencia %s voltou para %s; mantendo cursor",
                    cursor.sequence,
                    sequence,
                )
            self.stats.cursor_after = cursor.sequence
            return KillReport(up_to_date=True, stats=self.stats, cursor=cursor)

        recovering = cursor.gap_detected  # sons de recuperação suprimidos
        reached_tip = False
        gap_this_poll = False
        pending: tuple[int, list] | None = None  # pacote já buscado na sondagem
        last_limit = min(sequence, cursor.sequence + self.max_packages)
        next_sequence = cursor.sequence + 1

        while next_sequence <= last_limit:
            package_sequence = next_sequence
            try:
                if pending is not None:
                    package_sequence, package = pending
                    pending = None
                else:
                    package = self.client.fetch_package(package_sequence)
            except ZKillHTTPError as exc:
                self.stats.http_errors += 1
                log.warning("zkillboard: %s", exc)
                self.stats.cursor_after = get_cursor(self.conn).sequence
                return KillReport(error=str(exc), stats=self.stats, cursor=cursor)

            if package is None:
                if package_sequence == sequence:
                    # ponta ainda não publicada: cursor fica; cooldown no cliente
                    self.stats.not_found_at_tip += 1
                    break
                # lacuna: sinaliza, sonda à frente e retoma no disponível
                gap_this_poll = True
                self.stats.gap_detected = True
                probe = self._probe_gap(package_sequence, sequence)
                if probe is None:
                    log.warning(
                        "zkillboard: lacuna em %s sem pacote disponível nas %d "
                        "sequências seguintes; cursor mantido",
                        package_sequence,
                        GAP_PROBE,
                    )
                    save_cursor(
                        self.conn,
                        package_sequence - 1,
                        last_attempt=self._stamp(),
                        gap_detected=True,
                    )
                    break
                resume_sequence, resume_package = probe
                log.warning(
                    "zkillboard: lacuna em %s; retomando em %s",
                    package_sequence,
                    resume_sequence,
                )
                save_cursor(
                    self.conn,
                    resume_sequence - 1,
                    last_attempt=self._stamp(),
                    gap_detected=True,
                )
                pending = (resume_sequence, resume_package)
                next_sequence = resume_sequence
                continue

            kills = parse_package(package)
            result = record_package(
                self.conn,
                kills,
                cursor_sequence=package_sequence,
                scope=self.scope,
                received_at=self._stamp(),
                gap_detected=recovering or gap_this_poll,
            )
            self.stats.packages += 1
            self.stats.kills_new += len(result.new_killmail_ids)
            self.stats.kills_duplicate += result.duplicates
            self.stats.out_of_scope += result.out_of_scope
            if recovering:
                self.stats.recovered_kills += len(result.new_killmail_ids)
            if package_sequence == sequence:
                reached_tip = True
            next_sequence = package_sequence + 1

        if reached_tip and not gap_this_poll:
            # pegou tudo sem lacuna: modo recuperação encerra (transação própria)
            with self.conn:
                save_cursor(
                    self.conn, sequence, last_success=self._stamp(), gap_detected=False
                )

        final = get_cursor(self.conn)
        self.stats.cursor_after = final.sequence if final else self.stats.cursor_before
        if final is not None:
            self.stats.gap_detected = self.stats.gap_detected or final.gap_detected
        return KillReport(stats=self.stats, cursor=final)

    def _probe_gap(
        self, missing_sequence: int, tip: int
    ) -> tuple[int, list] | None:
        """Sonda até `GAP_PROBE` sequências à frente; devolve a primeira
        disponível (com o pacote já buscado) ou None."""
        bound = min(missing_sequence + GAP_PROBE, tip)
        for candidate in range(missing_sequence + 1, bound + 1):
            try:
                package = self.client.fetch_package(candidate)
            except ZKillHTTPError:
                return None  # recuo: nem a sondagem insiste
            if package is not None:
                return candidate, package
        return None

    # ------------------------------------------------------------------ #

    def recent_kills(self, *, system_id: int | None = None, limit: int = 20):
        """Kills recentes por horário do combate (para CLI/feed)."""
        return list_kills(self.conn, system_id=system_id, limit=limit)

    def _stamp(self) -> str:
        return self._now().isoformat()


__all__ = [
    "DEFAULT_MAX_PACKAGES",
    "KillFeedStats",
    "KillReport",
    "ZKillProcessor",
    "local_scope",
]
