"""Read-only, character-ID-keyed ESI Fleet wallet consolidation.

Independent of Gamelog estimates and of the 20-minute timer. All network calls
run outside the Tk thread. Per-character errors never block the other members.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from decimal import Decimal

from evetimer.services.esi_finance import summarize_wallet
from evetimer.services.esi_wallet import get_wallet_journal

ZERO = Decimal("0")
MAX_PAGES = 3
MAX_WORKERS = 4


def _in_window(row, since):
    if since is None:
        return True
    if not isinstance(row, dict):
        return False
    try:
        ts = datetime.fromisoformat(row["date"].replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        cutoff = since.replace(tzinfo=timezone.utc) if since.tzinfo is None else since
        return ts.astimezone(timezone.utc) >= cutoff.astimezone(timezone.utc)
    except (KeyError, ValueError, AttributeError, TypeError):
        return False


def fetch_member_wallet(client_id, character_id, since=None, max_pages=MAX_PAGES):
    """Fetch up to max_pages, report partial data and cache information.

    Failed first page => unavailable with no financial value. Failed subsequent
    page => partial with explanatory error; never imply complete totals.
    """
    cid = int(character_id)
    if cid <= 0 or not client_id:
        raise ValueError("Character ID/Client ID inválido para ESI.")
    if not isinstance(max_pages, int) or max_pages < 1 or max_pages > MAX_PAGES:
        raise ValueError("max_pages deve estar entre 1 e 3.")
    rows, sources, expires, generated = [], [], [], []
    total_pages, error = 1, None
    for page in range(1, max_pages + 1):
        if page > total_pages:
            break
        try:
            response = get_wallet_journal(client_id, cid, page=page)
            total_pages = max(page, int(response.get("pages", 1)))
            rows.extend(response["rows"])
            sources.append(response.get("source", "esi"))
            expires.append(response.get("expires"))
            generated.append(response.get("last_modified"))
        except Exception as exc:
            error = str(exc) or type(exc).__name__
            break
    if not sources:
        return {"character_id": cid, "status": "indisponível",
                "error": error or "ESI sem resposta", "summary": None,
                "pages_read": 0, "pages_total": None, "data_at": None,
                "refresh_at": None}
    selected = [row for row in rows if _in_window(row, since)]
    summary = summarize_wallet(selected)
    partial = error is not None or len(sources) < total_pages
    return {"character_id": cid,
            "status": "parcial" if partial else "disponível",
            "error": error,
            "summary": summary, "pages_read": len(sources),
            "pages_total": total_pages, "sources": sources,
            "expires": min((x for x in expires if x is not None), default=None),
            "data_at": max((x for x in generated if x is not None), default=None),
            "refresh_at": min((x for x in expires if x is not None), default=None)}


def collect_fleet_wallet(client_id, members, since=None, fetcher=fetch_member_wallet):
    """Fetch in parallel, preserve each member's ID, isolate failures."""
    ids = list(dict.fromkeys(m["character_id"] for m in members
                            if isinstance(m.get("character_id"), int)
                            and not isinstance(m["character_id"], bool)
                            and m["character_id"] > 0))
    if not ids:
        return {}
    if not client_id:
        return {cid: {"character_id": cid, "status": "indisponível",
                      "error": "Client ID ESI não configurado", "summary": None}
                for cid in ids}
    result = {}
    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(ids))) as pool:
        futures = {pool.submit(fetcher, client_id, cid, since): cid for cid in ids}
        for future in as_completed(futures):
            cid = futures[future]
            try:
                result[cid] = future.result()
            except Exception as exc:
                result[cid] = {
                    "character_id": cid, "status": "indisponível",
                    "error": str(exc) or type(exc).__name__, "summary": None}
    return result


def summarize_fleet_wallet(members, results):
    """Observed wallet credits only; NEVER combine with Gamelog estimates."""
    ids = {m["character_id"] for m in members if "character_id" in m}
    observed = ZERO
    counted, partial, unavailable, payouts = 0, 0, 0, 0
    stamps, refreshes = [], []
    for cid in ids:
        info = results.get(cid, {})
        if info.get("status") == "indisponível" or not info.get("summary"):
            unavailable += 1
            continue
        summary = info["summary"]
        observed += summary["wallet_credit"]
        counted += 1
        payouts += summary["payout_count"]
        if info.get("data_at"):
            stamps.append(info["data_at"])
        if info.get("refresh_at"):
            refreshes.append(info["refresh_at"])
        if info.get("status") == "parcial":
            partial += 1
    return {"wallet_credit": observed, "members": len(ids), "available": counted,
            "partial": partial, "unavailable": unavailable, "payouts": payouts,
            "complete": unavailable == 0 and partial == 0 and len(ids) == counted,
            # Dado mais antigo da frota: nao promete frescor que parte dela nao tem.
            "data_at": min(stamps) if stamps else None,
            "refresh_at": min(refreshes) if refreshes else None}
