"""Testes de GUI: constroem as telas de verdade, sob Xvfb.

Nao substituem a validacao manual no EVE (ver ``TESTE.md``), mas pegam o que a
suite headless nao pega: widget que nao monta, modo visual que quebra, callback
agendado que sobrevive ao ``destroy()``.

Rodam so com ``ESS_GUI=1`` (o alvo ``make gui`` liga isso): sem o opt-in, a
descoberta normal da suite abriria janelas em quem tem display.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tkinter as tk

from evetimer.ui.navigation import PickerFrame, StartFrame
from evetimer.ui.timer import TimerFrame

_DISPLAY_ERROR = None


def display_available():
    """``True`` quando existe um display utilizavel (Xvfb conta)."""
    global _DISPLAY_ERROR
    if _DISPLAY_ERROR is not None:
        return False
    try:
        root = tk.Tk()
        root.destroy()
        return True
    except Exception as exc:          # noqa: BLE001 - qualquer falha = sem display
        _DISPLAY_ERROR = exc
        return False


def gui_enabled():
    return os.environ.get("ESS_GUI") == "1" and display_available()


needs_display = unittest.skipUnless(
    gui_enabled(), "GUI desligada: use 'make gui' (ESS_GUI=1 + xvfb-run)")


class FakeApp:
    """Substitui o ``App`` real: registra a navegacao em vez de trocar telas."""

    def __init__(self):
        self.calls = []

    def show_timer(self, sync=None):
        self.calls.append(("timer", sync))

    def show_picker(self):
        self.calls.append(("picker",))

    def show_start(self):
        self.calls.append(("start",))


class GuiTestCase(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass


@needs_display
class TimerFrameSmoke(GuiTestCase):
    def test_builds_in_the_three_visual_modes(self):
        frame = TimerFrame(self.root, FakeApp(), None)
        try:
            for mode in ("full", "compact", "ultra"):
                frame._set_visual(mode)
                self.root.update_idletasks()
                self.assertEqual(frame.visual_mode, mode)
                self.assertIsNotNone(frame.label, f"label ausente no modo {mode}")
        finally:
            frame.destroy()

    def test_toggle_starts_and_pauses(self):
        frame = TimerFrame(self.root, FakeApp(), None)
        try:
            frame.toggle()
            self.root.update_idletasks()
            self.assertTrue(frame.running)
            frame.toggle()
            self.root.update_idletasks()
            self.assertFalse(frame.running)
        finally:
            frame.destroy()

    def test_render_and_status_do_not_raise(self):
        frame = TimerFrame(self.root, FakeApp(), None)
        try:
            frame._render()
            frame._update_status("teste", "#ffffff")
            frame._update_confidence_indicator()
            self.root.update_idletasks()
        finally:
            frame.destroy()

    def test_destroy_cancels_scheduled_jobs(self):
        frame = TimerFrame(self.root, FakeApp(), None)
        frame.destroy()
        for job in ("_job", "_state_job", "_wallet_job", "_wallet_poll_job",
                    "_watch_job", "_diag_job", "_payout_job"):
            self.assertIsNone(getattr(frame, job, None), f"{job} nao foi cancelado")


@needs_display
class NavigationSmoke(GuiTestCase):
    def test_start_frame_builds(self):
        frame = StartFrame(self.root, FakeApp())
        try:
            self.root.update_idletasks()
            self.assertTrue(frame.winfo_exists())
        finally:
            frame.destroy()

    def test_picker_frame_builds_with_gamelog_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "20261115_120000_alexa.txt"
            log.write_text(
                "------------------------------------------------------------\n"
                "  Gamelog\n"
                "  Listener: Alexa Rocker\n"
                "  Session started: 2026.11.15 12:00:00\n"
                "------------------------------------------------------------\n",
                encoding="utf-8")
            with patch.dict(os.environ, {"EVE_GAMELOG_DIR": tmp}):
                frame = PickerFrame(self.root, FakeApp())
                try:
                    self.root.update()
                    self.assertTrue(frame.winfo_exists())
                finally:
                    frame.destroy()


if __name__ == "__main__":
    unittest.main()
