"""Read-only ESI Wallet Journal with Expires/ETag-aware memory cache."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import threading
import time
import urllib.error
import urllib.request

from evetimer.services.esi_auth import refresh_access_token

BASE = "https://esi.evetech.net/latest"
_CACHE = {}
_LOCK = threading.RLock()


def _expiry(headers, now):
    # Respect ESI's Expires header; otherwise conservatively throttle for 1h.
    raw = headers.get("Expires")
    if raw:
        try:
            dt = parsedate_to_datetime(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return max(now + 1, dt.timestamp())
        except (ValueError, TypeError):
            pass
    return now + 3600


def _last_modified(headers):
    """Quando o ESI gerou o dado (epoch), ou ``None`` se o header faltar."""
    raw = headers.get("Last-Modified")
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, TypeError):
        return None


def get_wallet_journal(client_id, character_id, page=1, force=False):
    """Returns cached page with metadata.

    Without ``force`` the cached page is served until ``Expires``. With
    ``force`` the request is revalidated with ``If-None-Match`` (the ESI
    answers 304 and nothing is re-sent), so the caller still honours the
    cache while getting fresh data as soon as it expires.
    """
    cid = int(character_id)
    page = int(page)
    if cid <= 0 or page <= 0:
        raise ValueError("Character ID ou página inválida.")
    key = (cid, page)
    now = time.time()
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and now < cached["expires"] and not force:
            return {**cached, "source": "cache"}
    token = refresh_access_token(client_id, cid)
    headers = {"Authorization": "Bearer " + token,
               "Accept": "application/json",
               "User-Agent": "EssSoftware-EVETimer/1.0"}
    if cached and cached.get("etag"):
        headers["If-None-Match"] = cached["etag"]
    url = f"{BASE}/characters/{cid}/wallet/journal/?page={page}"
    req = urllib.request.Request(url, headers=headers)
    try:
        response = urllib.request.urlopen(req, timeout=20)
    except urllib.error.HTTPError as err:
        if err.code == 304 and cached:
            with _LOCK:
                updated = {**cached, "expires": _expiry(err.headers, time.time()),
                           "fetched": time.time(),
                           "last_modified": (_last_modified(err.headers)
                                             or cached.get("last_modified"))}
                _CACHE[key] = updated
            return {**updated, "source": "not-modified"}
        if err.code in (401, 403):
            raise PermissionError("ESI negou acesso à Wallet. Reconecte o personagem.") from None
        if err.code == 420 or err.code == 429:
            raise RuntimeError("Limite de requisições ESI. Aguarde a janela de recuperação.") from None
        raise
    with response:
        rows = json.load(response)
        if not isinstance(rows, list):
            raise ValueError("Resposta inesperada da Wallet.")
        saved = {"rows": rows, "etag": response.headers.get("ETag"),
                 "expires": _expiry(response.headers, time.time()),
                 "fetched": time.time(),
                 "last_modified": _last_modified(response.headers),
                 "pages": int(response.headers.get("X-Pages", "1"))}
    with _LOCK:
        _CACHE[key] = saved
    return {**saved, "source": "esi"}


def wallet_bounty_entries(rows):
    """Separate actual wallet lines from log-derived estimates."""
    selected = []
    for row in rows:
        if isinstance(row, dict) and row.get("ref_type") in (
                "bounty_prizes", "bounty_prize_corporation_tax",
                "ess_escrow_transfer"):
            selected.append({k: row.get(k) for k in
                             ("id", "date", "ref_type", "amount", "description")})
    return selected


def forget_cached_character(character_id):
    with _LOCK:
        for key in list(_CACHE):
            if key[0] == int(character_id):
                _CACHE.pop(key, None)
