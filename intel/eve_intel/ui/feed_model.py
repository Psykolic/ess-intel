"""Modelo do feed de eventos (Qt-free).

Separa a **regra** da **tela**: estas funções leem o banco e devolvem linhas
prontas para exibir (`FeedRow`), a seleção a sincronizar com o mapa
(`primary_system_id`/`system_ids`), os eventos novos a pulsar e o estado das
fontes da barra de status. Nada de Qt aqui — a janela (`ui/feed_widget.py`) só
desenha o que este módulo decide (testável sem PySide6).

Especificação, seção 1: "A lista de eventos é cronológica e mostra hora EVE em
UTC"; seção 3, passo 5: reconstruir a tela pelo banco e manter silenciosos os
eventos já registrados (o pulso vem de eventos com `id` maior que o último
visto — nunca de releitura).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from ..intel.models import DIRECTION, SIGHTING
from ..logs.discover import eve_clock_now

# classes que representam presença reportada (destacam o nó no mapa)
PULSE_CLASSES = (SIGHTING, DIRECTION)


@dataclass(frozen=True)
class FeedRow:
    """Uma linha do feed (um evento de chat)."""

    event_id: int
    channel: str
    author: str
    eve_time: str                 # como veio no cliente
    received_at: str
    original_text: str
    systems: str                  # "JZV-F4 | I60-9Q" (nomes resolvidos)
    classes: str                  # "sighting, clear"
    observations: int             # quantas contas viram o mesmo report
    sound: bool                   # tem alerta sonoro registrado
    ambiguous: bool               # alguma menção ambígua
    primary_system_id: int | None # primeiro sistema resolvido (seleção no mapa)
    system_ids: tuple[int, ...]   # todos os sistemas resolvidos
    age_minutes: float | None     # idade pela hora EVE (None = sem relógio)
    is_recent: bool               # dentro da expiração configurada


def feed_rows(
    conn: sqlite3.Connection,
    *,
    limit: int = 200,
    now: datetime | None = None,
    expiry_minutes: int = 30,
) -> list[FeedRow]:
    """Linhas do feed, da mais recente para a mais antiga."""
    rows = _feed_event_rows(conn, limit)
    reference = _naive(now or eve_clock_now())

    feed: list[FeedRow] = []
    for row in rows:
        system_ids = _system_ids(row["system_ids_csv"])
        age = _age_minutes(row["eve_time"], reference)
        feed.append(
            FeedRow(
                event_id=row["event_id"],
                channel=row["channel"] or "",
                author=row["author"] or "",
                eve_time=row["eve_time"] or "",
                received_at=row["received_at"] or "",
                original_text=row["original_text"] or "",
                systems=_join_names(row["systems"]),
                classes=row["classes"] or "",
                observations=int(row["observations"] or 0),
                sound=int(row["alerts"] or 0) > 0,
                ambiguous=int(row["any_ambiguous"] or 0) > 0,
                primary_system_id=system_ids[0] if system_ids else None,
                system_ids=tuple(system_ids),
                age_minutes=age,
                is_recent=_is_recent(age, expiry_minutes),
            )
        )
    return feed


def last_event_id(conn: sqlite3.Connection) -> int:
    """Maior `event_id` no banco (0 = vazio) — base do pulso incremental."""
    row = conn.execute("SELECT MAX(event_id) AS last FROM chat_events").fetchone()
    return int(row["last"] or 0) if row is not None else 0


def events_since(
    conn: sqlite3.Connection, since_event_id: int
) -> list[int]:
    """Ids de eventos novos depois de `since_event_id` (ordem cronológica)."""
    rows = conn.execute(
        "SELECT event_id FROM chat_events WHERE event_id > ? ORDER BY event_id",
        (int(since_event_id),),
    ).fetchall()
    return [int(row["event_id"]) for row in rows]


def systems_to_pulse(
    conn: sqlite3.Connection, since_event_id: int
) -> dict[int, list[int]]:
    """evento novo → sistemas citados (avistamento/direção) para pulsar.

    Só sistemas resolvidos; perguntas e clears não destacam nós.
    """
    rows = conn.execute(
        "SELECT m.event_id AS event_id, m.system_id AS system_id "
        "FROM mentions m WHERE m.event_id > ? AND m.system_id IS NOT NULL "
        "AND m.class IN (?, ?) ORDER BY m.event_id, m.mention_id",
        (int(since_event_id), SIGHTING, DIRECTION),
    ).fetchall()

    pulses: dict[int, list[int]] = {}
    for row in rows:
        systems = pulses.setdefault(int(row["event_id"]), [])
        system_id = int(row["system_id"])
        if system_id not in systems:
            systems.append(system_id)
    return pulses


def format_age(minutes: float | None) -> str:
    """Idade legível para a lista ("agora", "12 min", "2 h 05", "3 d")."""
    if minutes is None:
        return "—"
    if minutes < 1:
        return "agora"
    if minutes < 60:
        return f"{int(minutes)} min"
    if minutes < 60 * 24:
        hours, rest = divmod(int(minutes), 60)
        return f"{hours} h {rest:02d}"
    days = int(minutes // (60 * 24))
    return f"{days} d"


# ---------------------------------------------------------------------- #
# Estado das fontes (barra de status)                                     #
# ---------------------------------------------------------------------- #


@dataclass(frozen=True)
class SourceStatus:
    """Estado de uma fonte exibido na barra de status."""

    name: str                # "SDE", "Chatlogs", "Eventos", ...
    state: str               # "ok" | "atencao" | "erro" | "ausente"
    detail: str
    last_ok: str | None = None


def source_statuses(
    conn: sqlite3.Connection,
    *,
    unresolved_tokens: list[str] | None = None,
    read_errors: int = 0,
    dotlan_auto_import: bool = False,
) -> list[SourceStatus]:
    """Estado de cada fonte a partir do banco (+ contadores de runtime).

    `unresolved_tokens` e `read_errors` vêm do processador/watcher em
    execução (não persistem); o resto é lido do banco.
    """
    from ..db.repositories.events import count_events, mentions_by_class
    from ..db.repositories.sde import current_version

    statuses: list[SourceStatus] = []

    version = current_version(conn)
    if version:
        statuses.append(
            SourceStatus(
                name="SDE",
                state="ok",
                detail=f"{version.get('build', '?')} · {version.get('systems', '?')} sistemas",
            )
        )
    else:
        statuses.append(
            SourceStatus(name="SDE", state="ausente", detail="não importado")
        )

    log_row = conn.execute(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN active = 1 THEN 1 ELSE 0 END) AS ativos "
        "FROM log_files"
    ).fetchone()
    active = int(log_row["ativos"] or 0)
    total = int(log_row["total"] or 0)
    log_state = "ok"
    detail = f"{active} ativo(s) de {total}"
    if active == 0:
        log_state = "ausente"
        detail = "nenhum arquivo ativo"
    elif read_errors:
        log_state = "erro"
        detail = f"{active} ativo(s), {read_errors} erro(s) de leitura"
    statuses.append(SourceStatus(name="Chatlogs", state=log_state, detail=detail))

    events = count_events(conn)
    if events:
        last = conn.execute(
            "SELECT eve_time FROM chat_events ORDER BY event_id DESC LIMIT 1"
        ).fetchone()
        classes = mentions_by_class(conn)
        detail = ", ".join(f"{name} {count}" for name, count in sorted(classes.items()))
        statuses.append(
            SourceStatus(
                name="Eventos",
                state="ok",
                detail=f"{events} evento(s) · {detail}",
                last_ok=last["eve_time"] if last else None,
            )
        )
    else:
        statuses.append(
            SourceStatus(name="Eventos", state="ausente", detail="nenhum evento")
        )

    alert_row = conn.execute("SELECT COUNT(*) AS total FROM alerts").fetchone()
    alerts = int(alert_row["total"] or 0)
    statuses.append(
        SourceStatus(
            name="Alertas", state="ok" if alerts else "ausente",
            detail=f"{alerts} som(ns) registrado(s)",
        )
    )

    statuses.append(dotlan_status(conn, auto_import=dotlan_auto_import))

    tokens = list(unresolved_tokens or [])
    if tokens:
        statuses.append(
            SourceStatus(
                name="Vocabulário",
                state="atencao",
                detail=f"{len(tokens)} token(s) não resolvido(s): "
                + ", ".join(tokens[:5]),
            )
        )
    else:
        statuses.append(
            SourceStatus(name="Vocabulário", state="ok", detail="sem pendências")
        )
    return statuses


@dataclass(frozen=True)
class DotlanContextRow:
    """Um item DOTLAN para o painel de detalhe (contexto, nunca presença)."""

    published: str      # "2026-04-24 12:28 UTC"
    kind: str           # soberania | incursão | outro
    title: str
    link: str
    scope: str          # "sistema" ou "região <nome>"


def dotlan_context(
    conn: sqlite3.Connection, system_id: int, region_id: int, *, limit: int = 5
) -> list[DotlanContextRow]:
    """Itens do sistema + itens só da região (ex.: incursão), mais recentes antes."""
    from ..db.repositories.dotlan import list_dotlan_events
    from ..dotlan.models import kind_of

    rows = list_dotlan_events(conn, system_id=system_id, region_id=region_id, limit=limit)
    result = []
    for row in rows:
        scope = "sistema" if row["system_id"] is not None else (
            f"região {row['region_name'] or row['region_id']}"
        )
        published = (row["published_at"] or "")[:16].replace("T", " ") + " UTC"
        result.append(
            DotlanContextRow(
                published=published,
                kind=kind_of(row["category"] or ""),
                title=row["title"],
                link=row["link"],
                scope=scope,
            )
        )
    return result


@dataclass(frozen=True)
class ReportRow:
    """Relato recente que cita o sistema (painel de detalhe)."""

    eve_time: str       # "20:41" (hora do EVE)
    author: str
    text: str
    mention_class: str


def system_reports(conn: sqlite3.Connection, system_id: int, *, limit: int = 5) -> list[ReportRow]:
    """Últimos relatos que citam o sistema (um por evento, mais novo antes)."""
    rows = conn.execute(
        "SELECT e.eve_time, e.author, e.original_text, MIN(m.class) AS class "
        "FROM mentions m JOIN chat_events e ON e.event_id = m.event_id "
        "WHERE m.system_id = ? GROUP BY e.event_id "
        "ORDER BY e.eve_time DESC, e.event_id DESC LIMIT ?",
        (int(system_id), int(limit)),
    ).fetchall()
    return [
        ReportRow(
            eve_time=_short_time(row["eve_time"]),
            author=row["author"] or "",
            text=row["original_text"] or "",
            mention_class=row["class"] or "",
        )
        for row in rows
    ]


@dataclass(frozen=True)
class KillRow:
    """Kill recente no sistema (painel de detalhe)."""

    combat_at: str      # "2026-12-04 20:41 UTC"
    attackers: int
    link: str


def system_kills(conn: sqlite3.Connection, system_id: int, *, limit: int = 5) -> list[KillRow]:
    import json

    from ..db.repositories.kills import list_kills

    result = []
    for row in list_kills(conn, system_id=system_id, limit=limit):
        try:
            attackers = len(json.loads(row["attackers_json"] or "[]"))
        except (TypeError, ValueError):
            attackers = 0
        link = row["zkill_url"] or f"https://zkillboard.com/kill/{row['killmail_id']}/"
        result.append(KillRow(
            combat_at=(row["combat_at"] or "")[:16].replace("T", " ") + " UTC",
            attackers=attackers,
            link=link,
        ))
    return result


def _short_time(raw: str | None) -> str:
    value = (raw or "").replace("T", " ")
    return value[11:16] if len(value) >= 16 else value


def dotlan_status(conn: sqlite3.Connection, *, auto_import: bool = False) -> SourceStatus:
    """Estado do RSS do DOTLAN, distinguindo os quatro casos da especificação.

    - desabilitado/nunca consultado (`ausente`);
    - RSS indisponível ou ilegível na última tentativa (`erro`);
    - respondeu, mas nenhum item com associação confiável (`atencao`);
    - ok, com a última consulta bem-sucedida.
    """
    from ..db.repositories.dotlan import count_dotlan_events, feed_statuses

    feeds = feed_statuses(conn)
    if not feeds:
        detail = (
            "importação automática ligada; nenhuma consulta ainda"
            if auto_import
            else "desabilitado (valide com --dotlan-check)"
        )
        return SourceStatus(name="DOTLAN", state="ausente", detail=detail)

    successes = [row["last_success"] for row in feeds if row["last_success"]]
    last_ok = max(successes) if successes else None
    failing = [row for row in feeds if row["last_error"]]
    if failing:
        row = failing[0]
        return SourceStatus(
            name="DOTLAN", state="erro",
            detail=f"{row['feed_key']}: {row['last_error']}", last_ok=last_ok,
        )
    unlinked = [row for row in feeds if row["items_seen"] and not row["items_linked"]]
    if unlinked:
        names = ", ".join(row["feed_key"] for row in unlinked)
        return SourceStatus(
            name="DOTLAN", state="atencao",
            detail=f"sem associação confiável ({names})", last_ok=last_ok,
        )
    total = count_dotlan_events(conn)
    names = ", ".join(row["feed_key"] for row in feeds)
    return SourceStatus(
        name="DOTLAN", state="ok",
        detail=f"{total} item(ns) · feed {names}", last_ok=last_ok,
    )


# ---------------------------------------------------------------------- #
# Utilidades                                                             #
# ---------------------------------------------------------------------- #


def _feed_event_rows(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    """Uma query para o feed inteiro (sem consulta por linha)."""
    return conn.execute(
        "SELECT e.event_id, e.channel, e.author, e.eve_time, e.received_at, "
        " e.original_text, e.interpretation, "
        " (SELECT COUNT(*) FROM observations o WHERE o.event_id = e.event_id) "
        "   AS observations, "
        " (SELECT group_concat(DISTINCT COALESCE(s.name, m.snippet)) "
        "    FROM mentions m LEFT JOIN systems s ON s.system_id = m.system_id "
        "    WHERE m.event_id = e.event_id) AS systems, "
        " (SELECT group_concat(DISTINCT m.class) FROM mentions m "
        "    WHERE m.event_id = e.event_id) AS classes, "
        " (SELECT COUNT(*) FROM alerts a WHERE a.event_id = e.event_id) AS alerts, "
        " (SELECT MAX(m.ambiguous) FROM mentions m WHERE m.event_id = e.event_id) "
        "   AS any_ambiguous, "
        " (SELECT group_concat(DISTINCT m.system_id) FROM mentions m "
        "    WHERE m.event_id = e.event_id AND m.system_id IS NOT NULL) "
        "   AS system_ids_csv "
        "FROM chat_events e ORDER BY e.event_id DESC LIMIT ?",
        (int(limit),),
    ).fetchall()


def _system_ids(system_ids_csv: str | None) -> list[int]:
    """Ids do CSV do banco → lista numérica determinística (ordenada, única)."""
    if not system_ids_csv:
        return []
    ids = {int(part) for part in str(system_ids_csv).split(",") if part.strip()}
    return sorted(ids)


def _join_names(systems_csv: str | None) -> str:
    """group_concat (vírgula) → " | " na ordem em que foram citados."""
    if not systems_csv:
        return ""
    return " | ".join(part.strip() for part in str(systems_csv).split(",") if part.strip())


def _naive(moment: datetime) -> datetime:
    return moment.replace(tzinfo=None) if moment is not None else moment


def _age_minutes(eve_time_iso: str | None, reference: datetime) -> float | None:
    """Idade em minutos pela hora EVE (ISO ingênua do evento)."""
    if not eve_time_iso:
        return None
    try:
        occurred = datetime.fromisoformat(eve_time_iso).replace(tzinfo=None)
    except ValueError:
        return None
    delta = reference - occurred
    return delta.total_seconds() / 60.0


def _is_recent(age_minutes: float | None, expiry_minutes: int) -> bool:
    if age_minutes is None:
        return True
    if age_minutes < 0:
        return True  # relógio adiantado: vale como recente
    return age_minutes <= expiry_minutes


__all__ = [
    "PULSE_CLASSES",
    "FeedRow",
    "SourceStatus",
    "events_since",
    "feed_rows",
    "format_age",
    "last_event_id",
    "source_statuses",
    "systems_to_pulse",
]
