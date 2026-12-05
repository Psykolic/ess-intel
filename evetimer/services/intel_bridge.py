"""EVE Timer: services.intel_bridge.

Leitor da ponte de alertas que o EVE Intel grava em ``ess-bridge.json``
(schema 1). So stdlib e sem rede: o ESS apenas observa o arquivo, nunca o
altera e nunca levanta excecao para a UI.
"""

import json
import os
import sys
from datetime import datetime, timezone

from evetimer.config.storage import _load_config


BRIDGE_FILENAME = "ess-bridge.json"
BRIDGE_SCHEMA = 1
STALE_AFTER_S = 60
KNOWN_CLASSES = ("sighting", "direction")
_ALERT_FIELDS = ("event_id", "system", "jumps", "class", "text", "occurred_at")


def default_bridge_path():
    """Caminho padrao do arquivo, conforme o ambiente e o SO."""
    intel_home = os.environ.get("EVE_INTEL_HOME", "").strip()
    if intel_home:
        return os.path.join(intel_home, BRIDGE_FILENAME)
    if sys.platform.startswith("win"):
        appdata = (os.environ.get("APPDATA", "").strip()
                   or os.path.expanduser("~"))
        return os.path.join(appdata, "EVE-Intel", BRIDGE_FILENAME)
    base = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "eve-intel", BRIDGE_FILENAME)


def bridge_path():
    """Caminho configurado em ``intel_bridge_path`` ou o padrao."""
    try:
        config = _load_config()
    except Exception:
        config = {}
    if not isinstance(config, dict):
        config = {}
    configured = config.get("intel_bridge_path")
    if isinstance(configured, str) and configured.strip():
        return configured.strip()
    return default_bridge_path()


def _as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_utc(value):
    """ISO 8601 -> datetime UTC; ``None`` se nao der para interpretar."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return _as_utc(parsed)


def _clean_alert(item):
    """Normaliza um alerta valido; ``None`` para item malformado."""
    if not isinstance(item, dict):
        return None
    event_id = item.get("event_id")
    if isinstance(event_id, bool) or not isinstance(event_id, int):
        return None
    jumps = item.get("jumps")
    if isinstance(jumps, bool) or not isinstance(jumps, int) or jumps < 0:
        return None
    for field in ("system", "class", "occurred_at"):
        value = item.get(field)
        if not isinstance(value, str) or not value.strip():
            return None
    if item["class"] not in KNOWN_CLASSES:
        return None
    if not isinstance(item.get("text"), str):
        return None
    return {field: item[field] for field in _ALERT_FIELDS}


def _parse_alerts(raw):
    if not isinstance(raw, list):
        return []
    alerts = []
    for item in raw:
        alert = _clean_alert(item)
        if alert is not None:
            alerts.append(alert)
    return alerts


def read_bridge(path=None, now=None):
    """Le a ponte e devolve ``(estado, alertas, home)``.

    ``estado`` e ``"off"`` (arquivo ausente, JSON invalido ou schema != 1),
    ``"stale"`` (sem ``written_at`` legivel ou com mais de 60 s) ou ``"ok"``.
    Os alertas mantem a ordem do arquivo; os malformados sao ignorados. Em
    ``off`` a lista e vazia. Nunca levanta excecao.
    """
    try:
        target = bridge_path() if path is None else path
        with open(target, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            return "off", [], None
        schema = payload.get("schema")
        if (isinstance(schema, bool) or not isinstance(schema, int)
                or schema != BRIDGE_SCHEMA):
            return "off", [], None

        alerts = _parse_alerts(payload.get("alerts"))
        home = payload.get("home")
        written_at = _parse_utc(payload.get("written_at"))
        current = now if now is not None else datetime.now(timezone.utc)
        if (written_at is None
                or (_as_utc(current) - written_at).total_seconds() > STALE_AFTER_S):
            return "stale", alerts, home
        return "ok", alerts, home
    except Exception:
        return "off", [], None


def nearest_alert(alertas):
    """Alerta com o menor ``jumps``; empate fica com o primeiro."""
    nearest = None
    for alert in alertas or []:
        if not isinstance(alert, dict):
            continue
        jumps = alert.get("jumps")
        if isinstance(jumps, bool) or not isinstance(jumps, int) or jumps < 0:
            continue
        if nearest is None or jumps < nearest["jumps"]:
            nearest = alert
    return nearest
