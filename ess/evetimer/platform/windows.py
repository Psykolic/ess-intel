"""Implementacao Windows: pastas do usuario, DPI e cantos arredondados."""

import os

NAME = "windows"


def _prepare_process_impl():
    """DPI awareness — precisa ser chamado antes de criar a janela do Tk."""
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _gamelog_dirs_impl():
    """``Documents`` real (pode estar no OneDrive) + os caminhos usuais."""
    candidates = []
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            candidates.append(os.path.join(buf.value, "EVE", "logs", "Gamelogs"))
    except Exception:
        pass
    profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    candidates.extend([
        os.path.join(profile, "Documents", "EVE", "logs", "Gamelogs"),
        os.path.join(profile, "OneDrive", "Documents", "EVE", "logs", "Gamelogs"),
        os.path.expanduser("~/Documents/EVE/logs/Gamelogs"),
        os.path.expanduser("~/OneDrive/Documents/EVE/logs/Gamelogs"),
    ])
    return candidates


def _apply_round_corners_impl(root, radius=12):
    """Barra de titulo escura (DWM 33) e, se indisponivel, regiao arredondada."""
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd:
            return
        try:
            pref = ctypes.c_int(2)
            status = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 33, ctypes.byref(pref), 4)
            if status == 0:
                return
        except Exception:
            pass
        width = root.winfo_width()
        height = root.winfo_height()
        if width <= 1 or height <= 1:
            return
        region = ctypes.windll.gdi32.CreateRoundRectRgn(
            0, 0, width + 1, height + 1, radius, radius)
        ctypes.windll.user32.SetWindowRgn(hwnd, region, True)
    except Exception:
        pass
