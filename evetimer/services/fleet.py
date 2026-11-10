"""EVE Timer: services.fleet."""

import os
from evetimer.config.storage import _load_config, _save_config
from evetimer.services.gamelogs import find_latest_log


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

