"""Testes de GUI: constroem as telas de verdade, sob Xvfb.

Nao substituem a validacao manual no EVE (ver ``TESTE.md``), mas pegam o que a
suite headless nao pega: widget que nao monta, modo visual que quebra, callback
agendado que sobrevive ao ``destroy()``.

Rodam so com ``ESS_GUI=1`` (o alvo ``make gui`` liga isso): sem o opt-in, a
descoberta normal da suite abriria janelas em quem tem display.
"""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import tkinter as tk

from evetimer.services.esi_finance import summarize_wallet
from evetimer.ui.dashboard import show_dashboard_dialog
from evetimer.ui.navigation import PickerFrame, StartFrame
from evetimer.ui.timer import RELOAD_ICON, TimerFrame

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

    def test_reload_replaces_isk_and_15m_controls(self):
        with patch.object(TimerFrame, "_restore_cycle", return_value=False), \
                patch.object(TimerFrame, "_start_log_watch"), \
                patch.object(TimerFrame, "_request_wallet"), \
                patch.object(TimerFrame, "_start_wallet_poll"), \
                patch.object(TimerFrame, "_start_time_diag"):
            frame = TimerFrame(self.root, FakeApp(),
                               {"name": "Test", "path": "fake.log"})
        try:
            for mode in ("full", "compact", "ultra"):
                frame._set_visual(mode)
                self.root.update_idletasks()
                labels = [str(w.cget("text")) for w in _descendants(frame)
                          if isinstance(w, tk.Button)]
                self.assertIn(RELOAD_ICON, labels)
                self.assertNotIn("Reload", labels)
                self.assertNotIn("ISK", labels)
                self.assertNotIn("15m", labels)
            self.assertFalse(self.root.bind("<F6>"))
            self.assertFalse(self.root.bind("<F12>"))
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
                    "_watch_job", "_diag_job", "_payout_job", "_intel_job"):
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


class _ImmediateThread:
    """Executa o worker do dashboard sem acessar rede nem criar threads."""
    def __init__(self, target=None, daemon=None, **_kwargs):
        self.target = target

    def start(self):
        self.target()


def _descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from _descendants(child)


@needs_display
class DashboardWalletReportSmoke(GuiTestCase):
    def _open_wallet_detail(self, wallet):
        member = {"character_id": 123, "name": "Alexa Rocker",
                  "log_file": "fake.log", "missing": False, "log_status": "sem log"}
        stats = {"character_id": 123, "name": "Alexa Rocker",
                 "error": "log não encontrado", "total_isk": 0}
        with patch("evetimer.ui.dashboard._load_config",
                   return_value={"dashboard_hours": 24, "esi_client_id": "test"}), \
                patch("evetimer.ui.dashboard.history.use_history", return_value=False), \
                patch("evetimer.ui.dashboard.esi_fleet_members", return_value=[member]), \
                patch("evetimer.ui.dashboard.build_dashboard", return_value=dict(stats)), \
                patch("evetimer.ui.dashboard.collect_fleet_wallet", return_value=wallet), \
                patch("evetimer.ui.dashboard.threading.Thread", _ImmediateThread):
            state, dlg = show_dashboard_dialog(self.root, "fake.log", "Alexa Rocker")
            deadline = time.monotonic() + 2
            while state["loading"] and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
        self.assertFalse(state["loading"], "dashboard nao concluiu a carga simulada")
        try:
            buttons = [w for w in _descendants(dlg)
                       if isinstance(w, tk.Button) and w.cget("text") == "Alexa Rocker"]
            self.assertEqual(len(buttons), 1, "seletor do personagem nao encontrado")
            buttons[0].invoke()
            self.root.update_idletasks()
        except Exception:
            dlg.destroy()
            raise
        return dlg

    def test_selected_character_displays_readonly_wallet_report(self):
        summary = summarize_wallet([{
            "id": 10, "date": "2026-11-10T04:29:17Z",
            "ref_type": "bounty_prizes", "amount": "14693969.16"}])
        dlg = self._open_wallet_detail({123: {
            "status": "disponível", "summary": summary, "pages_read": 2,
            "pages_total": 2, "expires": None}})
        try:
            reports = [w for w in _descendants(dlg) if isinstance(w, tk.Text)]
            self.assertEqual(len(reports), 1)
            content = reports[0].get("1.0", "end-1c")
            self.assertIn("CARTEIRA ESI — Alexa Rocker", content)
            self.assertIn("2 página(s)", content)
            self.assertIn("14,693,969.16 ISK", content)
            self.assertIn("10/11/2026 04:29:17", content)
            self.assertEqual(str(reports[0].cget("state")), "disabled")
        finally:
            dlg.destroy()

    def test_unavailable_wallet_does_not_fabricate_report(self):
        dlg = self._open_wallet_detail({123: {
            "status": "indisponível", "summary": None, "error": "ESI sem resposta"}})
        try:
            self.assertFalse([w for w in _descendants(dlg) if isinstance(w, tk.Text)])
            labels = [str(w.cget("text")) for w in _descendants(dlg)
                      if isinstance(w, tk.Label)]
            self.assertTrue(any("ESI sem resposta" in text for text in labels))
        finally:
            dlg.destroy()


if __name__ == "__main__":
    unittest.main()
