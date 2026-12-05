"""F1b do ESS-Intel: estado, partida e parada do cronômetro sem toolkit."""

import time
import unittest
from unittest.mock import patch

from evetimer.config.constants import TOTAL_SECONDS
from evetimer.config.theme import TEMA
from evetimer.core.timer import TimerCycleMixin
from evetimer.services.cycle_host import FakeHost
from evetimer.services.synchronization import TimerSyncMixin
from evetimer.services.timer_engine import TimerEngineMixin, initial_status_role, timer_role
from evetimer.ui.theme import _timer_color


class Engine(FakeHost, TimerEngineMixin, TimerSyncMixin, TimerCycleMixin):
    """Cronômetro completo sobre o host falso (host antes dos mixins)."""

    def __init__(self, sync=None, cfg=None):
        FakeHost.__init__(self)
        self._init_engine_state(sync, cfg or {})
        self.persisted = 0

    def _restore_cycle(self):
        return False

    def _persist_cycle_state(self):
        self.persisted += 1


def _quiet_bridge():
    return patch("evetimer.services.timer_engine.read_bridge",
                 return_value=("off", [], None))


class Roles(unittest.TestCase):
    def test_timer_role_matches_tk_colors_for_every_second(self):
        for remaining in range(0, TOTAL_SECONDS + 1):
            with self.subTest(remaining=remaining):
                self.assertEqual(TEMA[timer_role(remaining)], _timer_color(remaining))

    def test_initial_status_role_by_anchor_source(self):
        engine = Engine(sync={"name": "A", "path": None})
        self.assertEqual(initial_status_role(engine), "fg_hint")
        engine._first_anchor = object()
        cases = {"wallet": "fg_live", "wallet-wait": "accent_alert",
                 "resume": "fg_sync", "rollover": "fg_sync",
                 "payout-burst": "accent_alert", "gamelog": "fg_live"}
        for source, role in cases.items():
            engine._latest_anchor_source = source
            self.assertEqual(initial_status_role(engine), role, source)
        idle = Engine()
        self.assertEqual(initial_status_role(idle), "fg_hint")
        idle.running = True
        self.assertEqual(initial_status_role(idle), "fg_live")


class StartAndStop(unittest.TestCase):
    def test_init_reads_visual_and_cycle_mode_with_fallback(self):
        engine = Engine(cfg={"visual_mode": "bogus", "cycle_mode": "x"})
        self.assertEqual((engine.visual_mode, engine._cycle_mode), ("full", "log_wallet"))
        engine = Engine(cfg={"visual_mode": "ultra", "cycle_mode": "legacy"})
        self.assertEqual((engine.visual_mode, engine._cycle_mode), ("ultra", "legacy"))

    def test_start_without_character_schedules_intel_and_state_only(self):
        engine = Engine()
        with _quiet_bridge():
            engine._start_engine()
        self.assertEqual(engine.statuses, [])
        self.assertIsNotNone(engine._intel_job)
        self.assertIsNotNone(engine._state_job)

    def test_stop_leaves_no_pending_job_and_persists(self):
        engine = Engine()
        with _quiet_bridge():
            engine._start_engine()
            engine.start()
            engine._stop_engine()
        self.assertEqual(engine.jobs, {})
        self.assertGreaterEqual(engine.persisted, 1)
        for name in ("_job", "_flash_job", "_diag_job", "_state_job",
                     "_cal_job", "_wallet_job", "_payout_job", "_intel_job"):
            self.assertIsNone(getattr(engine, name), name)

    def test_start_with_character_waits_for_first_kill(self):
        engine = Engine(sync={"name": "A", "path": None}, cfg={"cycle_mode": "legacy"})
        with _quiet_bridge(), patch.object(Engine, "_start_log_watch"):
            engine._start_engine()
        self.assertEqual(engine.statuses[0],
                         ("aguardando primeiro bounty novo · Reload reinicia", "fg_hint"))

    def test_intel_line_is_painted_after_bridge_read(self):
        engine = Engine()
        with _quiet_bridge():
            engine._start_engine()
            for _ in range(200):
                engine.run_due()
                if engine.intel_paints:
                    break
                time.sleep(0.01)  # a leitura da ponte roda numa thread
        self.assertGreaterEqual(engine.intel_paints, 1)

    def test_time_diag_needs_a_status_area(self):
        engine = Engine(sync={"name": "A", "path": "/nao/existe.txt"})
        engine.status_area = False
        engine._update_time_diag()
        self.assertIsNone(engine._diag_job)
