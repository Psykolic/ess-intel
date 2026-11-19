"""Testes da máquina de estados do ciclo (Gamelog + Wallet)."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from evetimer.core.confidence import _assess_sync_confidence
from evetimer.core.cycle import (ACTIVE, IDLE, WAIT_PAYOUT, WAIT_GRACE_S,
                                 classify_interval, plan_from_kill,
                                 plan_from_payout, predict_cycle)
from evetimer.core.timer import TimerCycleMixin
from evetimer.services import esi_payouts
from evetimer.services.gamelogs import (bounty_gross_between, first_bounty_after,
                                        npc_combat_target)
from evetimer.services.synchronization import TimerSyncMixin

NOW = datetime(2026, 11, 10, 0, 22, 47)
BOUNTY_LINE = ("[ {ts} ] (bounty) <color=0xff00aa00>1.000 ISK "
               "added to next bounty payout")


class CycleRules(unittest.TestCase):
    def test_classify_and_predict(self):
        self.assertEqual(classify_interval(1200), 1200)
        self.assertEqual(classify_interval(900), 900)
        self.assertEqual(classify_interval(1500), None)
        self.assertEqual(predict_cycle([1200, 1200]), 1200)
        self.assertEqual(predict_cycle([1200, 900]), 1200)
        self.assertEqual(predict_cycle([900, 900]), 900)
        self.assertEqual(predict_cycle([]), 1200)

    def test_plan_from_kill_states(self):
        phase, deadline = plan_from_kill(NOW - timedelta(seconds=10), NOW, 1200)
        self.assertEqual(phase, ACTIVE)
        self.assertEqual(deadline, NOW + timedelta(seconds=1190))

        phase, deadline = plan_from_kill(NOW - timedelta(seconds=1205), NOW, 1200)
        self.assertEqual(phase, WAIT_PAYOUT)

        phase, deadline = plan_from_kill(
            NOW - timedelta(seconds=1200 + WAIT_GRACE_S + 1), NOW, 1200)
        self.assertEqual(phase, IDLE)
        self.assertIsNone(deadline)

    def test_plan_from_payout_uses_first_kill_after(self):
        kills = [NOW - timedelta(seconds=3000), NOW - timedelta(seconds=100)]
        phase, anchor, deadline = plan_from_payout(
            NOW - timedelta(seconds=200), kills, NOW, 1200)
        self.assertEqual(phase, ACTIVE)
        self.assertEqual(anchor, NOW - timedelta(seconds=100))
        self.assertEqual(deadline, NOW + timedelta(seconds=1100))

        phase, anchor, deadline = plan_from_payout(
            NOW - timedelta(seconds=200), [NOW - timedelta(seconds=3000)],
            NOW, 1200)
        self.assertEqual((phase, anchor, deadline), (IDLE, None, None))


class PayoutSummary(unittest.TestCase):
    def _rows(self, *dates):
        return [{"ref_type": "bounty_prizes", "date": d} for d in dates] + [
            {"ref_type": "ess_escrow_transfer", "date": "2026-11-10T00:10:00Z"}]

    def test_twenty_minute_cycles(self):
        rows = self._rows("2026-11-10T00:00:00Z", "2026-11-10T00:20:00Z")
        with patch.object(esi_payouts, "get_wallet_journal",
                          return_value={"rows": rows}):
            summary = esi_payouts.summarize("client", 1)
        self.assertEqual(summary["last"], datetime(2026, 11, 10, 0, 20))
        self.assertEqual(summary["interval_s"], 1200)
        self.assertEqual(summary["cycle_seconds"], 1200)
        self.assertEqual(summary["count"], 2)

    def test_two_fifteen_minute_cycles_predict_fifteen(self):
        rows = self._rows("2026-11-10T00:00:00Z", "2026-11-10T00:15:00Z",
                          "2026-11-10T00:30:00Z")
        with patch.object(esi_payouts, "get_wallet_journal",
                          return_value={"rows": rows}):
            summary = esi_payouts.summarize("client", 1)
        self.assertEqual(summary["cycle_seconds"], 900)

    def test_no_payouts(self):
        with patch.object(esi_payouts, "get_wallet_journal",
                          return_value={"rows": []}):
            summary = esi_payouts.summarize("client", 1)
        self.assertIsNone(summary["last"])
        self.assertEqual(summary["cycle_seconds"], 1200)

    def test_last_amount_and_previous_are_preserved_exactly(self):
        rows = [
            {"ref_type": "bounty_prizes", "date": "2026-11-10T00:00:00Z",
             "amount": "5400.00"},
            {"ref_type": "bounty_prizes", "date": "2026-11-10T00:20:00Z",
             "amount": "14693969.16"},
        ]
        with patch.object(esi_payouts, "get_wallet_journal",
                          return_value={"rows": rows}):
            summary = esi_payouts.summarize("client", 1)
        self.assertEqual(summary["previous"], datetime(2026, 11, 10, 0, 0))
        self.assertEqual(summary["last_amount"], Decimal("14693969.16"))


class FirstKillAfter(unittest.TestCase):
    def test_reads_first_bounty_after_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            path.write_text(
                BOUNTY_LINE.format(ts="2026.11.10 00:20:00") + "\n"
                + BOUNTY_LINE.format(ts="2026.11.10 00:21:00") + "\n"
                + BOUNTY_LINE.format(ts="2026.11.10 00:22:00") + "\n",
                encoding="utf-8")
            self.assertEqual(
                first_bounty_after(str(path), datetime(2026, 11, 10, 0, 20)),
                datetime(2026, 11, 10, 0, 21))
            self.assertIsNone(
                first_bounty_after(str(path), datetime(2026, 11, 10, 0, 22)))
            self.assertIsNone(first_bounty_after(str(path), None))


class BountyWindow(unittest.TestCase):
    def test_gross_uses_open_closed_bounds_and_eve_thousands(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            entries = [(NOW - timedelta(minutes=20), "1"),
                       (NOW - timedelta(minutes=19), "1.000"),
                       (NOW, "2.500"),
                       (NOW + timedelta(seconds=1), "999")]
            path.write_text("".join(
                BOUNTY_LINE.format(ts=ts.strftime("%Y.%m.%d %H:%M:%S")).replace(
                    "1.000 ISK", amount + " ISK") + "\n"
                for ts, amount in entries), encoding="utf-8")
            gross = bounty_gross_between(
                str(path), NOW - timedelta(minutes=20), NOW)
            self.assertEqual(gross, 3500)
            self.assertEqual(bounty_gross_between(
                str(path), NOW + timedelta(seconds=2), NOW + timedelta(minutes=20)), 0)
            self.assertIsNone(bounty_gross_between(
                str(Path(tmp) / "missing.txt"), NOW - timedelta(minutes=20), NOW))


class Harness(TimerSyncMixin, TimerCycleMixin):
    def __init__(self, log_path=None):
        self.sync_info = {'name': 'Test'}
        self.char_name = 'Test'
        self.log_path = log_path
        self._cycle_mode = "log_wallet"
        self._cycle_phase = IDLE
        self.running = False
        self.remaining = 1200
        self._cycle_seconds = 1200
        self.alert_done = False
        self._first_anchor = self._anchor_utc = None
        self._latest_anchor_source = None
        self._deadline = self._paused_left = self._job = None
        self.start_btn = self.confidence_label = None
        self._watch_since_mono = 0
        self._last_bounty_mono = None
        self._log_observation_ok = True
        self._confidence_state = None
        self._wallet_last = None
        self._wallet_cycle = 1200
        self._wallet_queue = None
        self._wallet_job = self._payout_job = None
        self._wallet_inflight = False
        self._wallet_seq = 0
        self._wallet_failures = 0
        self._wallet_error = None
        self._wallet_pending = False
        self._pending_kill = None
        self._wallet_retry_started = None
        self.payouts = []
        self.status = []
        self.wallet_requests = 0
    def _record_payout(self, ts, kind): self.payouts.append((ts, kind))
    def _request_wallet(self, force=False): self.wallet_requests += 1
    def _schedule_payout_retry(self): pass
    def _cancel_payout_retry(self): pass
    def _update_status(self, text, color=None): self.status.append(text)
    def _render(self): pass
    def _schedule(self): pass
    def _restyle(self, *args): pass
    def _flash(self, *args): pass
    def _beep(self, count): pass
    def _persist_cycle_state(self): pass
    def _cancel_job(self): self._job = None
    def after(self, *args): return 'job'
    def after_cancel(self, *args): pass
    def winfo_exists(self): return True


class StateMachine(unittest.TestCase):
    def test_kill_starts_active_cycle(self):
        harness = Harness()
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._start_cycle_from_kill(NOW - timedelta(seconds=60),
                                           source="wallet", now_eve=NOW)
        self.assertEqual(harness._cycle_phase, ACTIVE)
        self.assertEqual(harness.remaining, 1140)
        self.assertEqual(harness._deadline, 2140.0)
        self.assertEqual(harness._latest_anchor_source, "wallet")
        self.assertEqual(harness.payouts, [])

    def test_deadline_waits_for_wallet_instead_of_rolling_over(self):
        harness = Harness()
        harness._set_phase(ACTIVE)
        harness.running = True
        harness._deadline = 999.0
        with patch("time.monotonic", return_value=1000.0):
            harness._tick()
        self.assertEqual(harness._cycle_phase, WAIT_PAYOUT)
        self.assertFalse(harness.running)
        self.assertIsNone(harness._deadline)
        self.assertEqual(harness.wallet_requests, 1)
        self.assertEqual(harness.payouts, [])

    def test_payout_without_new_kill_goes_idle(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            path.write_text(BOUNTY_LINE.format(
                ts=(NOW - timedelta(seconds=120)).strftime("%Y.%m.%d %H:%M:%S")) + "\n",
                            encoding="utf-8")
            harness = Harness(str(path))
            harness._wallet_last = NOW - timedelta(seconds=1200)
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0):
                harness._on_wallet_snapshot({
                    "last": NOW, "previous": NOW - timedelta(seconds=1200),
                    "last_amount": "540", "cycle_seconds": 1200})
        self.assertEqual(harness._cycle_phase, IDLE)
        self.assertIsNone(harness._first_anchor)
        self.assertEqual(harness.payouts, [(NOW, "wallet")])
        self.assertTrue(any("payout confirmado" in s for s in harness.status))

    def test_payout_with_new_kill_starts_next_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            payout = NOW - timedelta(seconds=60)
            kill = NOW - timedelta(seconds=10)
            path.write_text(
                BOUNTY_LINE.format(ts=(payout - timedelta(seconds=60)).strftime(
                    "%Y.%m.%d %H:%M:%S")) + "\n"
                + BOUNTY_LINE.format(ts=kill.strftime("%Y.%m.%d %H:%M:%S")) + "\n",
                encoding="utf-8")
            harness = Harness(str(path))
            harness._wallet_last = payout - timedelta(seconds=1200)
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0):
                harness._on_wallet_snapshot({
                    "last": payout, "previous": payout - timedelta(seconds=1200),
                    "last_amount": "540", "cycle_seconds": 1200})
        self.assertEqual(harness._cycle_phase, ACTIVE)
        self.assertEqual(harness._first_anchor, kill)
        self.assertEqual(harness.remaining, 1190)
        self.assertEqual(harness._latest_anchor_source, "wallet")

    def test_same_payout_is_ignored(self):
        harness = Harness()
        harness._set_phase(ACTIVE)
        harness._anchor_utc = NOW
        harness._wallet_last = NOW
        harness.running = True
        before = (harness._cycle_phase, harness._deadline, harness.payouts)
        harness._on_wallet_snapshot({"last": NOW, "cycle_seconds": 1200})
        self.assertEqual(before, (harness._cycle_phase, harness._deadline,
                                  harness.payouts))

    def test_wait_payout_times_out_to_idle(self):
        harness = Harness()
        harness._set_phase(WAIT_PAYOUT)
        harness._first_anchor = harness._anchor_utc = NOW
        harness._wallet_retry_started = 0.0
        harness._wallet_error = None
        with patch("time.monotonic", return_value=WAIT_GRACE_S + 1.0):
            harness._payout_retry()
        self.assertEqual(harness._cycle_phase, IDLE)
        self.assertIsNone(harness._first_anchor)

    def test_f6_idle_waits_for_first_kill(self):
        harness = Harness()
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._new_cycle_payout()
        self.assertEqual(harness._cycle_phase, IDLE)
        self.assertEqual(harness.payouts, [(NOW, "payout-received")])
        self.assertIsNone(harness._first_anchor)

    def test_f6_with_recent_activity_starts_immediately(self):
        harness = Harness()
        harness._last_bounty_mono = 995.0
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._new_cycle_payout()
        self.assertEqual(harness._cycle_phase, ACTIVE)
        self.assertEqual(harness.remaining, 1200)
        self.assertEqual(harness._deadline, 2200.0)

    def test_reload_active_without_recent_activity_restarts_cycle(self):
        harness = Harness()
        harness._set_phase(ACTIVE)
        harness.running = True
        harness.remaining = 123
        harness._deadline = 1123.0
        harness._first_anchor = harness._anchor_utc = NOW - timedelta(seconds=1077)
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._reload_timer()
        self.assertEqual(harness._cycle_phase, ACTIVE)
        self.assertTrue(harness.running)
        self.assertEqual(harness.remaining, 1200)
        self.assertEqual(harness._deadline, 2200.0)
        self.assertEqual(harness._anchor_utc, NOW)
        self.assertEqual(harness.payouts, [(NOW, "payout-received")])

    def test_reload_idle_still_waits_for_first_kill(self):
        harness = Harness()
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._reload_timer()
        self.assertEqual(harness._cycle_phase, IDLE)
        self.assertFalse(harness.running)
        self.assertIsNone(harness._first_anchor)

    def test_wallet_badges(self):
        self.assertEqual(_assess_sync_confidence("wallet", True, 0, True)[0],
                         "WALLET")
        self.assertEqual(_assess_sync_confidence("wallet", True, 0, False)[0],
                         "WALLET")
        self.assertEqual(_assess_sync_confidence("wallet-wait", True, 0, True)[0],
                         "CONFIRMANDO")
        self.assertEqual(_assess_sync_confidence("wallet", False)[0], "AGUARDA")


class WalletValueConfirmation(unittest.TestCase):
    def _fixture(self, tmp, amount="5400", with_bounties=True):
        path = Path(tmp) / "log.txt"
        previous = NOW - timedelta(minutes=20)
        if with_bounties:
            path.write_text("".join(
                BOUNTY_LINE.format(
                    ts=(previous + timedelta(minutes=i)).strftime("%Y.%m.%d %H:%M:%S")
                ) + "\n" for i in range(1, 11)), encoding="utf-8")
        else:
            path.write_text("", encoding="utf-8")
        harness = Harness(str(path))
        snapshot = {"last": NOW, "previous": previous,
                    "last_amount": amount, "cycle_seconds": 1200}
        return harness, snapshot

    def _active_state(self, harness):
        harness._set_phase(ACTIVE)
        harness.running = True
        harness._deadline = 2200.0
        harness._first_anchor = harness._anchor_utc = NOW - timedelta(minutes=1)
        return (harness._cycle_phase, harness.running, harness._deadline,
                harness._anchor_utc, list(harness.payouts))

    def _state(self, harness):
        return (harness._cycle_phase, harness.running, harness._deadline,
                harness._anchor_utc, list(harness.payouts))

    def test_match_within_two_percent_confirms(self):
        for amount in ("5400", "5508"):
            with self.subTest(amount=amount), tempfile.TemporaryDirectory() as tmp:
                harness, snapshot = self._fixture(tmp, amount)
                with patch("evetimer.services.synchronization._sane_now_eve",
                           return_value=(NOW, 0, "pc")), \
                     patch("time.monotonic", return_value=1000.0):
                    harness._on_wallet_snapshot(snapshot)
                self.assertEqual(harness.payouts, [(NOW, "wallet")])
                self.assertEqual(harness._cycle_phase, IDLE)
                self.assertEqual(harness._wallet_last, NOW)

    def test_outside_tolerance_does_not_move_timer(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, snapshot = self._fixture(tmp, "5508.01")
            before = self._active_state(harness)
            harness._on_wallet_snapshot(snapshot)
            self.assertEqual(self._state(harness), before)
            self.assertEqual(harness._wallet_last, NOW)
            self.assertTrue(any("ciclo mantido" in text for text in harness.status))

    def test_rejected_older_payout_does_not_sync_phase(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, snapshot = self._fixture(tmp, "5508.01")
            self._active_state(harness)
            harness._first_anchor = harness._anchor_utc = NOW + timedelta(minutes=1)
            before = self._state(harness)
            with patch.object(harness, "_sync_phase_from_wallet") as sync:
                harness._on_wallet_snapshot(snapshot)
            sync.assert_not_called()
            self.assertEqual(self._state(harness), before)

    def test_missing_base_or_empty_window_does_not_confirm(self):
        cases = ({"last_amount": None}, {"previous": None}, {"last_amount": "5400"})
        for index, changes in enumerate(cases):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as tmp:
                harness, snapshot = self._fixture(tmp, with_bounties=index < 2)
                snapshot.update(changes)
                before = self._active_state(harness)
                harness._on_wallet_snapshot(snapshot)
                self.assertEqual(self._state(harness), before)

    def test_rejected_payout_is_not_reprocessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, snapshot = self._fixture(tmp)
            with patch.object(harness, "_wallet_value_matches",
                              return_value=(False, "valor divergente")) as compare:
                harness._on_wallet_snapshot(snapshot)
                harness._on_wallet_snapshot(snapshot)
            self.assertEqual(compare.call_count, 1)
            self.assertEqual(harness.payouts, [])


class SessionLoop(unittest.TestCase):
    """O ciclo continua sozinho enquanto a sessão de ratting está ativa."""

    def _log_file(self, tmp, *stamps):
        path = Path(tmp) / "log.txt"
        path.write_text("".join(
            BOUNTY_LINE.format(ts=f"{stamp:%Y.%m.%d %H:%M:%S}") + "\n"
            for stamp in stamps), encoding="utf-8")
        return str(path)

    def test_deadline_rolls_over_with_recent_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            kill = NOW - timedelta(seconds=3)
            harness = Harness(self._log_file(tmp, kill))
            harness._set_phase(ACTIVE)
            harness.running = True
            harness._first_anchor = harness._anchor_utc = NOW - timedelta(seconds=1205)
            harness._cycle_seconds = 1200
            harness._deadline = 999.0
            harness._last_bounty_mono = 995.0        # kill 5 s atrás
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0):
                harness._tick()
        self.assertEqual(harness._cycle_phase, ACTIVE)
        self.assertTrue(harness.running)
        self.assertEqual(harness._latest_anchor_source, "rollover")
        self.assertEqual(harness._first_anchor, kill)
        self.assertEqual(harness.remaining, 1197)

    def test_kill_during_confirmation_resumes_the_loop(self):
        harness = Harness()
        harness._set_phase(WAIT_PAYOUT)
        harness._first_anchor = harness._anchor_utc = NOW - timedelta(seconds=1205)
        harness._last_bounty_mono = 995.0
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._observe_bounty(NOW)
        self.assertEqual(harness._cycle_phase, ACTIVE)
        self.assertTrue(harness.running)
        self.assertEqual(harness._latest_anchor_source, "rollover")
        self.assertEqual(harness._first_anchor, NOW)
        self.assertEqual(harness.remaining, 1200)

    def test_wallet_fallback_keeps_loop_only_when_active(self):
        active = Harness()
        active._set_phase(WAIT_PAYOUT)
        active._last_bounty_mono = 995.0
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            active._wallet_fallback()
        self.assertEqual(active._cycle_phase, ACTIVE)
        self.assertEqual(active.remaining, 1200)

        idle = Harness()
        idle._set_phase(WAIT_PAYOUT)
        idle._first_anchor = idle._anchor_utc = NOW - timedelta(seconds=1300)
        idle._last_bounty_mono = None
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            idle._wallet_fallback()
        self.assertEqual(idle._cycle_phase, IDLE)
        self.assertFalse(idle.running)

    def test_rollover_badge(self):
        self.assertEqual(_assess_sync_confidence("rollover", True, 0, True)[0],
                         "CICLO")


class NpcCombatSignal(unittest.TestCase):
    """Combate com não-capsuleer: gatilho do log-off timer e sinal de sessão."""

    NPC = ("[ 2026.11.10 00:22:45 ] (combat) <color=0xff00ffff><b>125</b>"
           "<font size=10>to</font> <b><color=0xffffffff>Pith Usurper</b></font>"
           " - hits\n")
    PLAYER = ("[ 2026.11.10 00:22:46 ] (combat) <color=0xff00ffff><b>125</b>"
              "<font size=10>to</font> <b><color=0xffffffff>"
              "Alexa Rocker[-T0C-](Nestor)</b></font> - hits\n")
    TAKEN = ("[ 2026.11.10 00:22:47 ] (combat) <color=0xffcc0000><b>88</b>"
             "<font size=10>from</font> <b><color=0xffffffff>Pith Massacrer"
             "</b></font> - hits\n")

    def test_npc_combat_target(self):
        self.assertEqual(npc_combat_target(self.NPC), "Pith Usurper")
        self.assertEqual(npc_combat_target(self.TAKEN), "Pith Massacrer")
        self.assertIsNone(npc_combat_target(self.PLAYER))
        self.assertIsNone(npc_combat_target(
            "[ 2026.11.10 00:22:45 ] (bounty) <color=0xff00aa00>1.000 ISK "
            "added to next bounty payout"))

    def test_rollover_can_come_from_combat_only(self):
        harness = Harness()
        harness._set_phase(ACTIVE)
        harness.running = True
        harness._first_anchor = harness._anchor_utc = NOW - timedelta(seconds=1205)
        harness._cycle_seconds = 1200
        harness._deadline = 999.0
        harness._last_combat_mono = 995.0      # combate 5 s atrás
        harness._last_bounty_mono = None       # sem bounty novo
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._tick()
        self.assertEqual(harness._cycle_phase, ACTIVE)
        self.assertEqual(harness._latest_anchor_source, "rollover")

    def test_recent_activity_ignores_stale_signals(self):
        harness = Harness()
        with patch("time.monotonic", return_value=1000.0):
            harness._last_combat_mono = 1000.0 - 400
            harness._last_bounty_mono = 1000.0 - 500
            self.assertFalse(harness._recent_activity())
            harness._last_combat_mono = 1000.0 - 10
            self.assertTrue(harness._recent_activity())
            harness._last_combat_mono = None
            harness._last_bounty_mono = 1000.0 - 20
            self.assertTrue(harness._recent_activity())


if __name__ == '__main__':
    unittest.main()
