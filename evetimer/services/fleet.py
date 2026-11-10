"""EVE Timer: services.fleet."""

import os
from evetimer.config.storage import _load_config, _save_config
from evetimer.services.gamelogs import find_latest_log, read_listener_name
from evetimer.services.esi_auth import list_characters


def _get_saved_fleet():
    cfg = _load_config()
    names = cfg.get('fleet_names', [])
    if not isinstance(names, list): return []
    return [n.strip() for n in names if isinstance(n, str) and n.strip()]


def _save_fleet_names(names):
    cfg = _load_config(); cfg['fleet_names'] = list(names); _save_config(cfg)


def _resolve_member(name, log_file=None):
    m = {'name': name, 'log_file': log_file, 'missing': False}
    if not log_file:
        try: log_file = find_latest_log(name, None)
        except Exception: log_file = None
    if not log_file or not os.path.isfile(log_file):
        m['missing'] = True; m['log_file'] = None
    else:
        m['log_file'] = log_file
    return m



def esi_fleet_members(connected=None, active_name=None, active_log=None):
    """Only authorized ESI Character IDs are Fleet members.

    Log attribution requires a matching Gamelog Listener header.
    """
    characters = list_characters() if connected is None else connected
    if not isinstance(characters, list):
        return []
    seen, members = set(), []
    for item in characters:
        if not isinstance(item, dict):
            continue
        cid, name = item.get("character_id"), item.get("name")
        if (isinstance(cid, bool) or not isinstance(cid, int) or cid <= 0
                or not isinstance(name, str) or not name.strip() or cid in seen):
            continue
        seen.add(cid)
        name = name.strip()
        path = None
        if (active_log and active_name and
                active_name.casefold() == name.casefold() and
                os.path.isfile(active_log)):
            try:
                if (read_listener_name(active_log) or "").strip().casefold() == name.casefold():
                    path = active_log
            except OSError:
                pass
        if path is None:
            try:
                candidate = find_latest_log(name)
                if candidate and os.path.isfile(candidate) and (
                        (read_listener_name(candidate) or "").strip().casefold()
                        == name.casefold()):
                    path = candidate
            except OSError:
                pass
        members.append({
            "character_id": cid, "name": name,
            "log_file": path, "missing": path is None,
            "log_status": "encontrado" if path else "sem Gamelog",
            "esi_status": "autorizado",
            "is_own": bool(active_name and name.casefold() == active_name.casefold()),
        })
    return sorted(members, key=lambda row: (row["name"].casefold(),
                                             row["character_id"]))
