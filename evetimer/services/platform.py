"""EVE Timer: services.platform."""

import sys


if sys.platform.startswith("win"):
    try:
        import ctypes
        try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception: ctypes.windll.user32.SetProcessDPIAware()
    except Exception: pass


def apply_round_corners(root, radius=12):
    if not sys.platform.startswith("win"): return
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd: return
        try:
            pref = ctypes.c_int(2)
            r = ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
            if r == 0: return
        except Exception: pass
        w = root.winfo_width(); h = root.winfo_height()
        if w <= 1 or h <= 1: return
        rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius, radius)
        ctypes.windll.user32.SetWindowRgn(hwnd, rgn, True)
    except Exception: pass

