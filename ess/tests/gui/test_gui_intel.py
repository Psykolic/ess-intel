"""Layout do aviso do Intel no timer: a linha so ocupa espaco quando tem texto."""

import unittest
from unittest.mock import patch

from evetimer.config.constants import (WIN_TIMER_COMPACT_H, WIN_TIMER_COMPACT_W,
                                       WIN_TIMER_H, WIN_TIMER_W)
from evetimer.ui.timer import TimerFrame
from tests.gui.test_gui_smoke import FakeApp, GuiTestCase, needs_display


def _alert(event_id, system="X-ABC1", jumps=2):
    return {
        "event_id": event_id,
        "system": system,
        "jumps": jumps,
        "class": "sighting",
        "text": "",
        "occurred_at": "2026-12-04T18:59:41Z",
    }


@needs_display
class TimerIntelLayoutSmoke(GuiTestCase):
    def _open(self, mode):
        with patch.object(TimerFrame, "_restore_cycle", return_value=False), \
                patch.object(TimerFrame, "_start_log_watch"), \
                patch.object(TimerFrame, "_request_wallet"), \
                patch.object(TimerFrame, "_start_wallet_poll"), \
                patch.object(TimerFrame, "_start_time_diag"), \
                patch.object(TimerFrame, "_start_intel_watch"):
            frame = TimerFrame(self.root, FakeApp(),
                               {"name": "Test", "path": "fake.log"})
        frame._set_visual(mode)
        self.root.deiconify()
        self.root.update()
        return frame

    def _assert_layout(self, mode, width, base_height):
        frame = self._open(mode)
        try:
            self.assertIsNotNone(frame.status_label, "pilula de status ausente")
            frame._intel_text = ""
            frame._intel_level = "nada"
            frame._apply_intel_layout(force=True)
            self.root.update()
            original = frame.master.geometry()
            self.assertFalse(frame._intel_label.winfo_manager())
            self.assertLessEqual(frame.winfo_reqheight(),
                                 frame.master.winfo_height())
            self.assertEqual(frame.master.winfo_width(), width)

            frame._intel_text = "Intel: hostil a 2 jumps - X-ABC1 (ha 1 min)"
            frame._intel_level = "alerta"
            frame._apply_intel_layout()
            self.root.update()
            self.assertTrue(frame._intel_label.winfo_manager())
            self.assertGreater(frame.master.winfo_height(), base_height)
            self.assertLessEqual(frame.winfo_reqheight(),
                                 frame.master.winfo_height())

            frame._intel_text = ""
            frame._intel_level = "nada"
            frame._apply_intel_layout()
            self.root.update()
            self.assertEqual(frame.master.geometry(), original)
        finally:
            frame.destroy()

    def test_full_window_hidden_line_keeps_original_geometry(self):
        self._assert_layout("full", WIN_TIMER_W, WIN_TIMER_H)

    def test_compact_window_hidden_line_keeps_original_geometry(self):
        self._assert_layout("compact", WIN_TIMER_COMPACT_W,
                            WIN_TIMER_COMPACT_H)

    def test_ultra_never_builds_the_line(self):
        frame = self._open("ultra")
        try:
            self.assertIsNone(frame._intel_label)
        finally:
            frame.destroy()

    def test_several_new_event_ids_beep_only_once(self):
        frame = self._open("full")
        try:
            frame._intel_beep = True
            frame._intel_monitor.primed = True
            frame._intel_queue.put(("ok", [_alert(1), _alert(2)], "X-ABC1"))
            with patch("evetimer.services.timer_engine.beep") as beep:
                frame._intel_apply()
            beep.assert_called_once_with(2)
        finally:
            frame.destroy()


if __name__ == "__main__":
    unittest.main()
