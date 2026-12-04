"""Ponte local de alertas para o ESS EVE Timer (`ess-bridge.json`).

O painel grava, no diretório de dados, um JSON compacto (schema 1) com os
alertas ativos. O ESS lê o arquivo; não há servidor, socket nem rede — é uma
mão única de disco para disco.

Um alerta está **ativo** quando o sistema da linha de `alerts` continua ativo
em `intel.state.system_states_from_db` (avistamento não expirado e não limpo).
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
from datetime import datetime, timezone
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
    """Monta o dicionário do schema 1 com os alertas cujo sistema está ativo."""
    reference = now or eve_clock_now()
    states = system_states_from_db(
        conn, expiry_minutes=prefs.expiry_minutes, now=reference,
    )
    active = {system_id for system_id, state in states.items() if state.active}

    rows = conn.execute(
        _MENTIONS_SQL, (SIGHTING, DIRECTION, SIGHTING),
    ).fetchall()

    alerts: list[dict] = []
    seen: set[tuple[int, int]] = set()
    for row in rows:
        key = (int(row["event_id"]), int(row["system_id"]))
        if key in seen or key[1] not in active:
            continue
        seen.add(key)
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


def _iso_z(value: object) -> str:
    """Datetime ou ISO do banco → ISO em UTC com sufixo `Z` (EVE é UTC ingênuo)."""
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment.isoformat(timespec="seconds") + "Z"


__all__ = [
    "BRIDGE_FILENAME",
    "BRIDGE_SCHEMA",
    "bridge_path",
    "build_bridge",
    "write_bridge",
]
