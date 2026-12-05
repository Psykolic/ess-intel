"""Ponte local de alertas para o ESS EVE Timer (`ess-bridge.json`).

O painel grava, no diretório de dados, um JSON compacto (schema 1) com os
alertas ativos. O ESS lê o arquivo; não há servidor, socket nem rede — é uma
mão única de disco para disco.

Um alerta está **ativo** quando o sistema da linha de `alerts` continua ativo
em `intel.state.system_states_from_db` (avistamento não expirado e não limpo)
**e** o próprio alerta está dentro da janela de expiração: a ocorrência da
menção não é mais velha que `expiry_minutes` e é posterior ao último clear do
sistema, quando houver. Sem isso, um avistamento novo no sistema faria
reaparecer alertas antigos daquele sistema só porque ele voltou a ficar ativo.
Cada item traz o evento, o sistema, a distância, a classe da menção
(avistamento/direção), o texto original do relato e o horário EVE da
ocorrência em ISO com `Z`.

Qt-free de propósito: `build_bridge` e `write_bridge` são testáveis sem
PySide6 e sem janela.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import Preferences
from .intel.models import DIRECTION, SIGHTING
from .intel.state import system_states_from_db
from .logs.discover import eve_clock_now
from .utils.paths import user_data_dir

BRIDGE_FILENAME = "ess-bridge.json"
BRIDGE_SCHEMA = 1

_MENTIONS_SQL = """
SELECT a.event_id, a.system_id, s.name AS system, a.distance AS jumps,
       e.original_text AS text, m.class AS mention_class,
       m.occurrence_at AS occurred_at
FROM alerts a
JOIN systems s ON s.system_id = a.system_id
JOIN chat_events e ON e.event_id = a.event_id
JOIN mentions m ON m.mention_id = (
    SELECT m2.mention_id FROM mentions m2
    WHERE m2.event_id = a.event_id AND m2.system_id = a.system_id
      AND m2.class IN (?, ?)
    ORDER BY CASE m2.class WHEN ? THEN 0 ELSE 1 END, m2.mention_id
    LIMIT 1
)
WHERE a.emitted_at >= ?
ORDER BY m.occurrence_at DESC, a.event_id DESC, a.system_id
"""


def bridge_path() -> Path:
    """`ess-bridge.json` no diretório de dados resolvido por `utils.paths`."""
    return user_data_dir() / BRIDGE_FILENAME


def build_bridge(
    conn: sqlite3.Connection,
    prefs: Preferences,
    now: datetime | None = None,
) -> dict:
    """Monta o schema 1 com os alertas ainda vigentes (sistema e alerta)."""
    reference = now or eve_clock_now()
    reference_naive = _as_naive(reference) or reference
    cutoff = reference_naive - timedelta(minutes=prefs.expiry_minutes)
    states = system_states_from_db(
        conn, expiry_minutes=prefs.expiry_minutes, now=reference,
    )

    # Pré-filtro pelo índice idx_alerts_time: sem ele a consulta varria o
    # histórico inteiro a cada 10 s. Só a data (um dia antes do corte) para
    # valer com qualquer formato ISO gravado e com relógio local != EVE; o
    # corte exato continua no laço abaixo.
    since_day = (cutoff - timedelta(days=1)).strftime("%Y-%m-%d")
    rows = conn.execute(
        _MENTIONS_SQL, (SIGHTING, DIRECTION, SIGHTING, since_day),
    ).fetchall()

    alerts: list[dict] = []
    seen: set[tuple[int, int]] = set()
    for row in rows:
        key = (int(row["event_id"]), int(row["system_id"]))
        if key in seen:
            continue
        seen.add(key)
        state = states.get(key[1])
        if state is None or not state.active:
            continue
        occurred = _as_naive(row["occurred_at"])
        if occurred is None or occurred < cutoff:
            continue  # alerta antigo: sistema reativado não o ressuscita
        cleared = _as_naive(state.cleared_at)
        if cleared is not None and occurred <= cleared:
            continue  # avistamento anterior ao clear do sistema
        alerts.append({
            "event_id": key[0],
            "system": str(row["system"]),
            "jumps": int(row["jumps"]),
            "class": str(row["mention_class"]),
            "text": str(row["text"] or ""),
            "occurred_at": _iso_z(row["occurred_at"]),
        })

    return {
        "schema": BRIDGE_SCHEMA,
        "written_at": _iso_z(reference),
        "home": prefs.home_system,
        "alerts": alerts,
    }


def write_bridge(path: Path | str, data: dict) -> Path:
    """Grava o JSON compacto de forma atômica (`.tmp` na mesma pasta + replace)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f"{target.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp_name)
        raise
    return target


def _as_naive(value: object) -> datetime | None:
    """Datetime ou ISO do banco → datetime em UTC ingênuo (None se ilegível)."""
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


def _iso_z(value: object) -> str:
    """Datetime ou ISO do banco → ISO em UTC com sufixo `Z` (EVE é UTC ingênuo)."""
    moment = _as_naive(value)
    if moment is None:
        raise ValueError(f"horário inválido: {value!r}")
    return moment.isoformat(timespec="seconds") + "Z"


__all__ = [
    "BRIDGE_FILENAME",
    "BRIDGE_SCHEMA",
    "bridge_path",
    "build_bridge",
    "write_bridge",
]
