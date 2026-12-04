"""Links externos (DOTLAN, zKillboard)."""

from __future__ import annotations

from urllib.parse import quote

DOTLAN_SYSTEM_URL = "https://evemaps.dotlan.net/system/{system}"
DOTLAN_FEED_URL = "https://evemaps.dotlan.net/feed/{system}"
ZKILL_KILL_URL = "https://zkillboard.com/kill/{killmail_id}/"


def dotlan_system_url(system_name: str) -> str:
    return DOTLAN_SYSTEM_URL.format(system=quote(system_name or ""))


def dotlan_feed_url(system_name: str) -> str:
    return DOTLAN_FEED_URL.format(system=quote(system_name or ""))


def zkill_kill_url(killmail_id: int | str) -> str:
    return ZKILL_KILL_URL.format(killmail_id=int(killmail_id))
