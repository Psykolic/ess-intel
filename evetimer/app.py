"""EVE Timer: app."""

import tkinter as tk
import sys
import traceback
from evetimer.services import platform as _platform_setup
from evetimer.config.theme import TEMA
from evetimer.ui.navigation import PickerFrame, StartFrame
from evetimer.ui.timer import TimerFrame


class App:
    def __init__(self, root):
        self.root = root; self.root.title("EVE Timer")
        self.root.configure(bg=TEMA["bg"]); self.frame = None
    def _show(self, factory):
        if self.frame is not None:
            old, self.frame = self.frame, None; old.destroy()
        self.frame = factory()
    def show_start(self): self._show(lambda: StartFrame(self.root, self))
    def show_picker(self): self._show(lambda: PickerFrame(self.root, self))
    def show_timer(self, sync=None): self._show(lambda: TimerFrame(self.root, self, sync))


def main():
    root = tk.Tk()
    app = App(root)
    app.show_start()
    root.mainloop()



def run():
    try: main()
    except Exception:
        tb = traceback.format_exc()
        try: sys.stderr.write(tb)
        except Exception: pass
        try:
            import tkinter.messagebox as mb
            mb.showerror("EVE Timer — erro", f"Erro inesperado:\n\n{tb[-500:]}")
        except Exception: pass
