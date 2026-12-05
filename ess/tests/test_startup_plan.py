"""Abertura do app: retomada recente, estimativa pelo Gamelog ou parado."""

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from evetimer.core.cycle import ACTIVE, IDLE
from evetimer.core.session import startup_plan
from evetimer.core.timer import TimerCycleMixin
from evetimer.services.session_state import build_state, decode_state
from evetimer.services.synchronization import TimerSyncMixin

NOW = datetime(2026, 12, 5, 12, 0, 0)


def _state(saved_at, anchor=None, running=True, deadline_utc=None,
           paused_left=None, cycle_seconds=1200, phase=ACTIVE, char="Test"):
    return decode_state(build_state(
        saved_at=saved_at, anchor=anchor, source="log-watch",
        cycle_seconds=cycle_seconds, running=running,
        deadline_utc=deadline_utc, paused_left=paused_left, phase=phase,
        char=char))


class StartupPlanRules(unittest.TestCase):
    def test_saved_five_minutes_ago_resumes(self):
        state = _state(saved_at=NOW - timedelta(minutes=5),
                       anchor=NOW - timedelta(minutes=6),
                       deadline_utc=NOW + timedelta(seconds=90))
        origin, phase, deadline, anchor = startup_plan(state, NOW, [])
        self.assertEqual(origin, "retomado")
        self.assertEqual(phase, ACTIVE)
        self.assertEqual(deadline, NOW + timedelta(seconds=90))
        self.assertEqual(anchor, NOW - timedelta(minutes=6))

    def test_saved_three_hours_ago_without_bounty_is_idle(self):
        state = _state(saved_at=NOW - timedelta(hours=3),
                       anchor=NOW - timedelta(hours=3),
                       deadline_utc=NOW - timedelta(hours=3) + timedelta(minutes=20))
        self.assertEqual(startup_plan(state, NOW, []),
                         ("parado", IDLE, None, None))

    def test_stale_state_with_recent_bounty_estimates_from_gamelog(self):
        state = _state(saved_at=NOW - timedelta(hours=3),
                       anchor=None,
                       deadline_utc=NOW - timedelta(hours=3) + timedelta(minutes=20))
        first = NOW - timedelta(minutes=1)
        origin, phase, deadline, anchor = startup_plan(state, NOW, [first])
        self.assertEqual(origin, "gamelog")
        self.assertEqual(phase, ACTIVE)
        self.assertEqual(deadline, first + timedelta(seconds=1200))
        self.assertEqual(anchor, first)

    def test_gamelog_deadline_advances_in_twenty_minute_steps(self):
        # Kill no limite de STALE_SESSION_SECONDS: primeira kill + 20 min já
        # venceu, então o prazo avança para o próximo ciclo.
        first = NOW - timedelta(seconds=1260)
        origin, phase, deadline, anchor = startup_plan(None, NOW, [first])
        self.assertEqual(origin, "gamelog")
        self.assertEqual(phase, ACTIVE)
        self.assertEqual(deadline, NOW + timedelta(seconds=1140))
        self.assertEqual(anchor, first)

    def test_payout_after_run_start_becomes_anchor(self):
        first = NOW - timedelta(minutes=10)
        second = NOW - timedelta(minutes=5)
        payout = NOW - timedelta(minutes=8)
        origin, phase, deadline, anchor = startup_plan(
            None, NOW, [first, second], payout)
        self.assertEqual(origin, "gamelog")
        self.assertEqual(phase, ACTIVE)
        self.assertEqual(anchor, second)
        self.assertEqual(deadline, second + timedelta(seconds=1200))

    def test_payout_after_last_kill_waits_for_next_kill(self):
        first = NOW - timedelta(minutes=21)
        last = NOW - timedelta(minutes=2)
        payout = NOW - timedelta(minutes=1)
        origin, phase, deadline, anchor = startup_plan(
            None, NOW, [first, last], payout)
        self.assertEqual((origin, phase, deadline, anchor),
                         ("parado", IDLE, None, None))

    def test_payout_before_run_start_keeps_first_kill_anchor(self):
        first = NOW - timedelta(minutes=10)
        payout = NOW - timedelta(minutes=30)
        origin, phase, deadline, anchor = startup_plan(
            None, NOW, [first], payout)
        self.assertEqual(origin, "gamelog")
        self.assertEqual(anchor, first)
        self.assertEqual(deadline, first + timedelta(seconds=1200))

    def test_recent_state_with_expired_deadline_advances_cycle(self):
        state = _state(saved_at=NOW - timedelta(minutes=5),
                       anchor=NOW - timedelta(minutes=30),
                       deadline_utc=NOW - timedelta(seconds=100),
                       cycle_seconds=900)
        origin, phase, deadline, anchor = startup_plan(state, NOW, [])
        self.assertEqual(origin, "retomado")
        self.assertEqual(phase, ACTIVE)
        self.assertEqual(deadline, NOW + timedelta(seconds=1100))

    def test_recent_paused_state_keeps_paused_left(self):
        state = _state(saved_at=NOW - timedelta(minutes=2),
                       anchor=NOW - timedelta(minutes=4),
                       running=False, deadline_utc=None, paused_left=123.25)
        origin, phase, deadline, anchor = startup_plan(state, NOW, [])
        self.assertEqual(origin, "retomado")
        self.assertEqual(phase, ACTIVE)
        self.assertEqual(deadline, NOW + timedelta(seconds=123.25))
        self.assertEqual(anchor, NOW - timedelta(minutes=4))

    def test_without_state_or_recent_kill_is_idle(self):
        self.assertEqual(startup_plan(None, NOW, []),
                         ("parado", IDLE, None, None))


class RestoreHarness(TimerSyncMixin, TimerCycleMixin):
    """Timer sem Tk: só o que ``_restore_cycle`` consome."""

    def __init__(self):
        self.sync_info = {'name': 'Test'}
        self.char_name = 'Test'
        self.log_path = 'gamelog.txt'
        self._cycle_mode = 'log_wallet'
        self._cycle_phase = IDLE
        self.running = False
        self.remaining = 1200
        self._cycle_seconds = 1200
        self.alert_done = False
        self._first_anchor = self._anchor_utc = None
        self._latest_anchor_source = None
        self._deadline = self._paused_left = self._job = None
        self.start_btn = self.confidence_label = None
        self._watch_since_mono = 0.0
        self._last_bounty_mono = None
        self._last_combat_mono = None
        self._log_observation_ok = True
        self._confidence_state = None
        self._wallet_last = None
        self._wallet_cycle = 1200
        self.status = []

    def _render(self): pass
    def _schedule(self): pass
    def _restyle(self, *args): pass
    def _persist_cycle_state(self): pass
    def _update_status(self, text, color=None): self.status.append(text)


class RestoreFromGamelog(unittest.TestCase):
    def _restore(self, state, run, config=None):
        harness = RestoreHarness()
        with patch("evetimer.services.synchronization._load_config",
                   return_value=config or {}), \
             patch("evetimer.services.synchronization.load_state",
                   return_value=state), \
             patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("evetimer.services.synchronization.read_recent_bounty_run",
                   return_value=run), \
             patch("time.monotonic", return_value=1000.0):
            restored = harness._restore_cycle()
        return restored, harness

    def test_stale_state_with_recent_bounty_estimates(self):
        state = _state(saved_at=NOW - timedelta(hours=3),
                       anchor=NOW - timedelta(hours=3),
                       deadline_utc=NOW - timedelta(hours=3) + timedelta(minutes=20))
        first = NOW - timedelta(minutes=1)
        restored, harness = self._restore(state, [first])
        self.assertTrue(restored)
        self.assertTrue(harness.running)
        self.assertEqual(harness._latest_anchor_source, "gamelog-estimate")
        self.assertEqual(harness._anchor_utc, first)
        self.assertEqual(harness._cycle_seconds, 1200)
        self.assertEqual(harness.remaining, 1140)
        self.assertEqual(harness._deadline, 1000.0 + 1140)
        self.assertIn("ciclo estimado pelo gamelog", harness.status[-1])

    def test_stale_state_without_recent_bounty_stays_idle(self):
        state = _state(saved_at=NOW - timedelta(hours=3),
                       anchor=NOW - timedelta(hours=3),
                       deadline_utc=NOW - timedelta(hours=3) + timedelta(minutes=20))
        with patch("evetimer.services.synchronization.clear_state") as cleared:
            restored, harness = self._restore(state, [])
        self.assertFalse(restored)
        self.assertFalse(harness.running)
        self.assertEqual(harness._cycle_phase, IDLE)
        self.assertEqual(harness.remaining, 1200)
        cleared.assert_called_once()

    def test_resume_cycle_false_disables_estimate(self):
        restored, harness = self._restore(
            None, [NOW - timedelta(minutes=1)], config={"resume_cycle": False})
        self.assertFalse(restored)
        self.assertFalse(harness.running)
        self.assertEqual(harness._cycle_phase, IDLE)


if __name__ == '__main__':
    unittest.main()
