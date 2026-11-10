"""EVE Timer: services.alerts."""

import sys
import threading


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

