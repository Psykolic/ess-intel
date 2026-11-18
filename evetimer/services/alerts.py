"""EVE Timer: services.alerts."""

import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

from evetimer.config.storage import _load_config


def _play_sound(times):
    if sys.platform.startswith("win"):
        try:
            import winsound
            for _ in range(times):
                winsound.Beep(1200, 180); winsound.Beep(900, 180)
            return
        except Exception: pass
    try:
        for _ in range(times):
            sys.stdout.write("\a"); sys.stdout.flush()
    except (AttributeError, OSError): pass


def beep(times=3):
    try: count = max(1, min(int(times), 10))
    except (TypeError, ValueError): count = 3
    threading.Thread(target=_play_sound, args=(count,), daemon=True).start()


def notify_telegram(text, token=None, chat_id=None):
    """Envia uma mensagem por Telegram; devolve True/False. Nunca levanta excecao."""

    # mensagem vazia -> False sem chamada
    if not text:
        return False

    # token/chat_id explicitos vencem; caso contrario, carrega do config
    if token is None or chat_id is None:
        cfg = _load_config()
        if token is None:
            token = cfg.get("telegram_token")
        if chat_id is None:
            chat_id = cfg.get("telegram_chat_id")

    # sem token ou chat configurado -> False sem fazer requisicao
    if not token or not chat_id:
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode("utf-8")

    try:
        req = urllib.request.Request(url, data=data, method="POST")
        urllib.request.urlopen(req, timeout=10)
        return True
    except Exception:
        # qualquer erro de rede/HTTP -> False (sem traceback)
        return False

