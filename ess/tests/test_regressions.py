"""Headless behavioral regressions: no live EVE client or Tk root required."""
import importlib
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from evetimer.core.confidence import _assess_sync_confidence
from evetimer.core.timekeeping import _remaining_from_payout
from evetimer.core.timer import TimerCycleMixin
from evetimer.services.synchronization import TimerSyncMixin
from evetimer.services.analytics import build_dashboard
from evetimer.core.metrics import _aggregate_fleet

NOW = datetime(2026, 11, 10, 0, 22)
SYNC = 'evetimer.services.synchronization'


class Harness(TimerSyncMixin, TimerCycleMixin):
    def __init__(self):
        self.sync_info = {'name': 'Test'}
        self.char_name = 'Test'
        self.log_path = None
        self.running = False
        self.remaining = 1200
        self._cycle_seconds = 1200
        self.alert_done = False
        self._first_anchor = self._latest_anchor_source = None
        self._deadline = self._paused_left = self._job = None
        self.start_btn = self.confidence_label = None
        self._watch_since_mono = 1000
        self._last_bounty_mono = None
        self._log_observation_ok = True
        self._confidence_state = None
        self._watch_job = None
        self._watch_interval_ms = 3000
        self._watch_buffer = b''
        self._watch_offset = 0
        self._watch_recent_bounties = []
        self._last_burst_ts = None
        self.payouts = []
        self.sounds = []
    def _record_payout(self, ts, kind): self.payouts.append((ts, kind))
    def _refresh_log_path(self): pass
    def _persist_cycle_state(self): pass
    def _update_status(self, *args): pass
    def _render(self): pass
    def _cancel_job(self): self._job = None
    def _schedule(self): pass
    def _restyle(self, *args): pass
    def _flash(self): pass
    def _beep(self, count): self.sounds.append(count)
    def _set_running_style(self, running): pass
    def after(self, *args): return 'scheduled'
    def after_cancel(self, *args): pass
    def winfo_exists(self): return True


class TimerRegressions(unittest.TestCase):
    def setUp(self):
        self.clock = patch(SYNC + '._sane_now_eve', return_value=(NOW, 0, 'pc'))
        self.clock.start()
        self.mono = patch('time.monotonic', return_value=1000.)
        self.mono.start()
        self.addCleanup(self.clock.stop)
        self.addCleanup(self.mono.stop)
        self.timer = Harness()

    def test_f6_records_and_starts_full_cycle(self):
        self.timer._new_cycle_payout()
        self.assertEqual(self.timer.payouts, [(NOW, 'payout-received')])
        self.assertEqual(self.timer.remaining, 1200)
        self.assertEqual(self.timer._deadline, 2200)
        self.assertTrue(self.timer.running)

    def test_f7_f11_discontinued_f8_f9_remain(self):
        from evetimer.ui.timer import TimerFrame
        import inspect
        self.assertFalse(hasattr(TimerFrame, "_open_time_dialog"))
        self.assertFalse(hasattr(TimerFrame, "_on_time_input"))
        source = inspect.getsource(TimerFrame)
        self.assertNotIn('"<F11>"', source)
        self.assertNotIn('self._open_time_dialog', source)
        self.assertTrue(callable(TimerFrame._new_cycle_payout))
        self.assertFalse(hasattr(TimerFrame, "_open_payout_dialog"))
        self.assertFalse(hasattr(TimerFrame, "_on_register_payout"))
        self.assertTrue(callable(TimerFrame.start))
        self.assertTrue(callable(TimerFrame.toggle))
        self.assertNotIn('"<F7>"', source)
        self.assertIn('"<F8>"', source)
        self.assertIn('"<F9>"', source)

    def test_first_bounty_start_and_subsequent_ignored(self):
        self.timer._start_from_first_bounty(NOW - timedelta(seconds=2))
        self.assertEqual(self.timer.remaining, 1198)
        deadline = self.timer._deadline
        self.timer._start_from_first_bounty(NOW)
        self.assertEqual(self.timer._deadline, deadline)
        self.timer.running = False
        self.timer._start_from_first_bounty(NOW)
        self.assertEqual(self.timer._deadline, deadline)

    def test_stale_or_far_future_bounty_rejected(self):
        for seconds in (121, -6):
            self.timer._start_from_first_bounty(NOW - timedelta(seconds=seconds))
            self.assertFalse(self.timer.running)
            self.assertIsNone(self.timer._first_anchor)

    def test_small_future_bounty_clamped(self):
        self.timer._start_from_first_bounty(NOW + timedelta(seconds=4))
        self.assertEqual(self.timer.remaining, 1200)

    def test_f6_cannot_be_overridden_by_bounty(self):
        self.timer._new_cycle_payout()
        deadline = self.timer._deadline
        self.timer._start_from_first_bounty(NOW)
        self.assertEqual(self.timer._deadline, deadline)

    def test_f12_is_15_minutes_then_returns_to_20(self):
        self.timer._register_irregular_payout()
        self.assertEqual(self.timer._cycle_seconds, 900)
        self.assertEqual(self.timer.remaining, 900)
        self.assertEqual(self.timer._deadline, 1900)
        self.assertEqual(self.timer.payouts, [(NOW, "irregular")])
        with patch("time.monotonic", return_value=1900.01):
            self.timer._tick()
        self.assertEqual(self.timer._cycle_seconds, 1200)
        self.assertEqual(self.timer._deadline, 3100)
        self.assertEqual(self.timer.remaining, 1200)
        self.assertEqual(self.timer.payouts, [(NOW, "irregular")])

    def test_f12_pause_resume_and_f6_reset_normal(self):
        self.timer._register_irregular_payout()
        with patch("time.monotonic", return_value=1100.25):
            self.timer.pause()
            self.assertEqual(self.timer._paused_left, 799.75)
            self.timer.start()
        self.assertEqual(self.timer._cycle_seconds, 900)
        self.assertEqual(self.timer._deadline, 1900)
        self.timer._new_cycle_payout()
        self.assertEqual(self.timer._cycle_seconds, 1200)
        self.assertEqual(self.timer._deadline, 2200)

    def test_late_callback_retains_original_cycle_phase_without_payout(self):
        self.timer.running = True
        self.timer._deadline = 900
        self.timer._tick()
        self.assertEqual(self.timer._deadline, 2100)
        self.assertEqual(self.timer.remaining, 1100)
        self.assertEqual(self.timer.payouts, [])
        self.assertEqual(self.timer.sounds, [4])
        self.timer._deadline = -1600
        self.timer._tick()
        self.assertEqual(self.timer._deadline, 2000)

    def test_pause_resume_preserves_fractional_remaining(self):
        self.timer.running = True
        self.timer._deadline = 1123.25
        self.timer.pause()
        self.assertEqual(self.timer._paused_left, 123.25)
        self.timer.start()
        self.assertEqual(self.timer._deadline, 1123.25)

    def test_inactivity_only_changes_confidence(self):
        self.timer._new_cycle_payout()
        deadline = self.timer._deadline
        self.timer._watch_since_mono = -200
        self.timer._update_confidence_indicator()
        self.assertEqual(self.timer._confidence_state[0], 'INCERTO')
        self.assertEqual(self.timer._deadline, deadline)
        self.assertTrue(self.timer.running)

    def test_watcher_ignores_existing_log_and_handles_partial_new_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'gamelog.txt'
            line = '[ 2026.11.10 00:22:00 ] (bounty) added to your next bounty payout'
            path.write_text(line + '\n')
            self.timer.log_path = str(path)
            self.timer._start_log_watch()
            self.timer._poll_log_watch()
            self.assertFalse(self.timer.running)
            with path.open('a') as f: f.write(line)
            self.timer._poll_log_watch()
            self.assertFalse(self.timer.running)
            with path.open('a') as f: f.write('\n')
            self.timer._poll_log_watch()
            self.assertTrue(self.timer.running)
            self.assertEqual(self.timer._latest_anchor_source, 'log-watch')
            deadline = self.timer._deadline
            with path.open('a') as f: f.write(line + '\n')
            self.timer._poll_log_watch()
            self.assertEqual(self.timer._deadline, deadline)

    def test_confidence_boundaries(self):
        cases = [(None, False, 0, True, 'AGUARDA'),
                 ('payout-received', True, 0, True, 'RELOAD'),
                 ('log-watch', True, 0, True, 'ESTIMADO'),
                 ('log-watch', True, 1200, True, 'INCERTO'),
                 ('resume', True, 0, True, 'RETOMADO'),
                 ('resume', True, 0, False, 'SEM LOG'),
                 ('payout-received', True, 0, False, 'SEM LOG')]
        for source, anchor, idle, available, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(_assess_sync_confidence(source, anchor, idle, available)[0], expected)

    def test_reference_validation(self):
        now = datetime(2026, 11, 10, 0, 5)
        with self.assertRaises(ValueError): _remaining_from_payout(now + timedelta(seconds=1), now)
        self.assertEqual(_remaining_from_payout(now, now), 1200)
        self.assertEqual(_remaining_from_payout(now - timedelta(seconds=47), now), 1153)

    def test_metrics_and_fleet_denominator(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'session.txt'
            p.write_text('[ 2026.11.10 00:00:00 ] (bounty) <color=0xff00aa00>1.000 ISK added to your next bounty payout\n'
                         '[ 2026.11.10 00:20:00 ] (notify) end\n')
            s = build_dashboard(str(p), payouts=[])
            self.assertEqual(s['total_isk'], 1000)
            self.assertEqual(s['isk_per_hour'], 3000)
            self.assertEqual(len(s['bounty_events']), 1)
        agg = _aggregate_fleet([{'total_isk': 1000, 'duration_s': 1200},
                                {'total_isk': 500, 'duration_s': 600}])
        self.assertEqual(agg['isk_per_hour'], 4500)
        self.assertEqual(_aggregate_fleet([{'duration_s': 0}])['isk_per_hour'], 0)

    def test_modules_import_without_creating_tk_root(self):
        with patch('tkinter.Tk', side_effect=AssertionError('unexpected Tk root')):
            for name in ('app', 'ui.timer', 'ui.widgets', 'ui.dashboard', 'ui.navigation'):
                importlib.import_module('evetimer.' + name)



class DashboardV2Regressions(unittest.TestCase):
    def test_minute_aggregation_and_period_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "timeline.txt"
            log.write_text(
                "[ 2026.11.10 00:01:02 ] (bounty) <color=0xff00aa00>1.000 ISK added to your next bounty payout\n"
                "[ 2026.11.10 00:01:40 ] (bounty) <color=0xff00aa00>2.000 ISK added to your next bounty payout\n"
                "[ 2026.11.10 00:06:00 ] (bounty) <color=0xff00aa00>5.000 ISK added to your next bounty payout\n"
            )
            stats = build_dashboard(str(log), payouts=[])
            buckets = stats["bounty_isk_per_minute"]
            self.assertEqual(buckets[datetime(2026, 11, 10, 0, 1)], 3000)
            self.assertEqual(buckets[datetime(2026, 11, 10, 0, 6)], 5000)
            self.assertEqual(sum(buckets.values()), stats["total_isk"])
            filtered = build_dashboard(str(log), payouts=[],
                                       since=datetime(2026, 11, 10, 0, 2))
            self.assertEqual(sum(filtered["bounty_isk_per_minute"].values()), 5000)
            self.assertEqual(filtered["total_isk"], 5000)

    def test_missing_gamelog_has_empty_timeline(self):
        stats = build_dashboard("nonexistent-eve-log.txt", payouts=[])
        self.assertEqual(stats["bounty_isk_per_minute"], {})
        self.assertTrue(stats["error"])

    def test_graphic_data_without_tk_root(self):
        from evetimer.ui.widgets import _TimelineChart
        self.assertTrue(callable(_TimelineChart.set_data))
        self.assertTrue(callable(_TimelineChart._redraw))

class BindDragTests(unittest.TestCase):
    """_bind_drag sem Tk: widget e raiz falsos capturam os handlers."""

    class _Widget:
        def __init__(self):
            self.handlers = {}

        def bind(self, seq, fn):
            self.handlers[seq] = fn

    class _Root:
        def __init__(self):
            self.geometry_calls = []

        def winfo_x(self):
            return 100

        def winfo_y(self):
            return 50

        def geometry(self, spec):
            self.geometry_calls.append(spec)

    class _Event:
        def __init__(self, x, y):
            self.x, self.y = x, y

    def _make(self):
        from evetimer.ui.widgets import _bind_drag
        widget, root = self._Widget(), self._Root()
        _bind_drag(widget, root)
        return widget, root

    def test_move_without_start_is_ignored(self):
        # <B1-Motion> chega sem <Button-1> quando o arrasto comeca em outro widget
        widget, root = self._make()
        widget.handlers["<B1-Motion>"](self._Event(7, 9))
        self.assertEqual(root.geometry_calls, [])

    def test_drag_after_start_moves_window(self):
        widget, root = self._make()
        widget.handlers["<Button-1>"](self._Event(10, 20))
        widget.handlers["<B1-Motion>"](self._Event(15, 28))
        self.assertEqual(root.geometry_calls, ["+105+58"])


class EconomyDashboardTests(unittest.TestCase):
    def test_ess_financial_breakdown(self):
        from evetimer.services.economy import calculate_ess_economy
        e = calculate_ess_economy(100_000_000)
        self.assertEqual((e["payout_gross"], e["payout_tax"], e["payout_net"]),
                         (60_000_000, 6_000_000, 54_000_000))
        self.assertEqual((e["ess_accrued"], e["ess_withdrawal"], e["ess_not_withdrawn"]),
                         (40_000_000, 28_000_000, 12_000_000))

    def test_ess_stays_out_of_received_total(self):
        """O total recebido é o payout líquido; o ESS não entra nele."""
        from decimal import Decimal
        from evetimer.services.economy import (PAYOUT_NET_RATE, calculate_ess_economy,
                                               payout_net_of)
        from evetimer.ui.dashboard import _net
        e = calculate_ess_economy(100_000_000)
        self.assertEqual(PAYOUT_NET_RATE, Decimal("0.54"))
        self.assertEqual(payout_net_of(100_000_000), 54_000_000)
        self.assertAlmostEqual(_net(1_000), 540.0)
        # O recebido não contém o ESS: 54% + 40% + 6% de desconto = 100%.
        self.assertEqual(e["payout_net"] + e["ess_accrued"] + e["payout_tax"],
                         e["bounty_gross"])
        self.assertLessEqual(e["payout_net"], e["bounty_gross"] - e["ess_accrued"])

    def test_ess_aggregation_individual_and_fleet(self):
        from evetimer.services.economy import calculate_ess_economy
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rating.txt"
            path.write_text(
                "[ 2026.11.10 00:00:00 ] (bounty) <color=0xff00aa00>1.000 ISK added to your next bounty payout\n"
                "[ 2026.11.10 00:03:00 ] (bounty) <color=0xff00aa00>9.000 ISK added to your next bounty payout\n"
            )
            st = build_dashboard(str(path), payouts=[])
            self.assertEqual(st["economy"]["ess_accrued"], 4000)
            self.assertEqual(st["economy"]["ess_withdrawal"], 2800)
            self.assertEqual(calculate_ess_economy(st["total_isk"] * 2)["ess_accrued"], 8000)

    def test_custom_ess_withdrawal_simulation(self):
        from evetimer.services.economy import calculate_ess_economy
        original = calculate_ess_economy(100_000_000)
        changed = calculate_ess_economy(100_000_000, 0.80)
        self.assertEqual(original["ess_withdrawal"], 28_000_000)
        self.assertEqual(changed["ess_withdrawal"], 32_000_000)
        self.assertEqual(changed["ess_not_withdrawn"], 8_000_000)
        self.assertEqual(changed["payout_net"], original["payout_net"])
        for invalid in (-0.01, 1.01, "NaN", "Infinity"):
            with self.assertRaises(ValueError):
                calculate_ess_economy(100, invalid)

    def test_invalid_financial_base(self):
        from evetimer.services.economy import calculate_ess_economy
        for value in (-1, "NaN", "Infinity"):
            with self.assertRaises(ValueError):
                calculate_ess_economy(value)


if __name__ == '__main__':
    unittest.main()
