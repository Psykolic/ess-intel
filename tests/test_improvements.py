"""Melhorias da 8.1: retomada de ciclo, calibração de relógio e escrita atômica."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from evetimer.config import storage
from evetimer.core.confidence import _assess_sync_confidence
from evetimer.core.session import remaining_on_resume, valid_cycle
from evetimer.core.timer import TimerCycleMixin, format_remaining
from evetimer.services import clock
from evetimer.services.clock_sync import _parse_http_date, offset_from_server_time
from evetimer.services.session_state import (build_state, clear_state, decode_state,
                                              load_state, save_state)
from evetimer.services.synchronization import TimerSyncMixin

NOW = datetime(2026, 11, 10, 0, 22, 47)


class ResumeRules(unittest.TestCase):
    def test_future_deadline_keeps_remaining(self):
        left, cycle = remaining_on_resume(NOW + timedelta(seconds=90), NOW, 1200)
        self.assertAlmostEqual(left, 90)
        self.assertEqual(cycle, 1200)

    def test_elapsed_cycles_advance_by_20_minutes(self):
        left, cycle = remaining_on_resume(NOW - timedelta(seconds=1300), NOW, 1200)
        self.assertAlmostEqual(left, 1100)
        self.assertEqual(cycle, 1200)

    def test_irregular_cycle_finishes_then_returns_to_20(self):
        # O ciclo de 15 min venceu há 100 s; o próximo é de 20 min → 1100 s.
        left, cycle = remaining_on_resume(NOW - timedelta(seconds=100), NOW, 900)
        self.assertAlmostEqual(left, 1100)
        self.assertEqual(cycle, 1200)

    def test_stale_state_is_rejected(self):
        self.assertIsNone(remaining_on_resume(
            NOW - timedelta(days=3), NOW, 1200, saved_at=NOW - timedelta(days=3)))

    def test_bogus_future_deadline_is_rejected(self):
        self.assertIsNone(remaining_on_resume(NOW + timedelta(hours=2), NOW, 1200))

    def test_valid_cycle_normalizes(self):
        self.assertEqual(valid_cycle(900), 900)
        self.assertEqual(valid_cycle(900.0), 900)
        self.assertEqual(valid_cycle("x"), 1200)
        self.assertEqual(valid_cycle(42), 1200)


class DisplayFormat(unittest.TestCase):
    def test_whole_seconds(self):
        self.assertEqual(format_remaining(1200), "20:00")
        self.assertEqual(format_remaining(59.2), "01:00")
        self.assertEqual(format_remaining(0), "00:00")

    def test_tenths_round_up(self):
        self.assertEqual(format_remaining(9.41, tenths=True), "00:09.5")
        self.assertEqual(format_remaining(9.0, tenths=True), "00:09.0")
        self.assertEqual(format_remaining(0.01, tenths=True), "00:00.1")


class ConfidenceBadge(unittest.TestCase):
    def test_resume_badge(self):
        self.assertEqual(_assess_sync_confidence("resume", True, 0, True)[0], "RETOMADO")
        self.assertEqual(_assess_sync_confidence("resume", True, 0, False)[0], "SEM LOG")

    def test_resume_requires_anchor(self):
        self.assertEqual(_assess_sync_confidence("resume", False)[0], "AGUARDA")


class StateFile(unittest.TestCase):
    def test_roundtrip_and_decode(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "timer_state.json")
            state = build_state(saved_at=NOW, anchor=NOW - timedelta(minutes=5),
                                source="log-watch", cycle_seconds=1200,
                                running=True,
                                deadline_utc=NOW + timedelta(seconds=1153),
                                paused_left=None)
            self.assertTrue(save_state(state, path=path))
            loaded = load_state(path)
            self.assertEqual(loaded["cycle_seconds"], 1200)
            self.assertTrue(loaded["running"])
            self.assertEqual(loaded["deadline_utc"], NOW + timedelta(seconds=1153))
            clear_state(path)
            self.assertIsNone(load_state(path))

    def test_invalid_payloads(self):
        self.assertIsNone(decode_state({"version": 99}))
        self.assertIsNone(decode_state({"version": 1, "cycle_seconds": "x"}))
        self.assertIsNone(decode_state({"version": 1, "cycle_seconds": 1200,
                                        "paused_left": -1}))
        decoded = decode_state({"version": 1, "cycle_seconds": 1200,
                                "running": False, "paused_left": 12.5})
        self.assertEqual(decoded["paused_left"], 12.5)


class AtomicWrites(unittest.TestCase):
    def test_atomic_write_replaces_file_without_temp_leftover(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            Path(path).write_text('{"old": true}', encoding="utf-8")
            self.assertTrue(storage._atomic_write_json(path, {"new": 1}))
            self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8")),
                             {"new": 1})
            self.assertFalse([p for p in os.listdir(tmp) if p.endswith(".tmp")])

    def test_config_cache_invalidates_on_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_path = storage._CONFIG_PATH
            old_cache = dict(storage._config_cache)
            storage._CONFIG_PATH = os.path.join(tmp, "config.json")
            storage._config_cache.update(signature=None, data={})
            try:
                self.assertEqual(storage._load_config(), {})
                storage._save_config({"resume_cycle": False})
                self.assertFalse(storage._load_config()["resume_cycle"])
                storage._save_config({"resume_cycle": True})
                self.assertTrue(storage._load_config()["resume_cycle"])
            finally:
                storage._CONFIG_PATH = old_path
                storage._config_cache.update(old_cache)


class ClockCalibration(unittest.TestCase):
    def test_parse_http_date(self):
        parsed = _parse_http_date("Tue, 10 Nov 2026 00:22:47 GMT")
        self.assertEqual(parsed, datetime(2026, 11, 10, 0, 22, 47,
                                          tzinfo=timezone.utc))
        self.assertIsNone(_parse_http_date("not a date"))
        self.assertIsNone(_parse_http_date(None))

    def test_offset_uses_response_midpoint(self):
        server = datetime(2026, 11, 10, 0, 22, 49, tzinfo=timezone.utc)
        pc_mid = datetime(2026, 11, 10, 0, 22, 47)
        self.assertAlmostEqual(offset_from_server_time(server, pc_mid), 2.0)

    def test_offset_is_sanitized(self):
        with patch.object(clock, "_load_config", return_value={"clock_offset_s": 9999}):
            self.assertEqual(clock._clock_offset(), 300.0)
        with patch.object(clock, "_load_config", return_value={"clock_offset_s": "x"}):
            self.assertEqual(clock._clock_offset(), 0.0)


class RefreshTokenPersistence(unittest.TestCase):
    def test_bundle_is_saved_before_verification(self):
        from evetimer.services import esi_auth
        old = {"access_token": "old", "refresh_token": "r-old", "expires_at": 0}
        response = {"access_token": "new", "refresh_token": "r-new",
                    "expires_in": 1200}
        saved = {}
        with patch.object(esi_auth, "load_credentials", return_value=old), \
             patch.object(esi_auth, "_request_json", return_value=response), \
             patch.object(esi_auth, "save_credentials",
                          side_effect=lambda cid, bundle: saved.update(
                              cid=cid, bundle=bundle)), \
             patch.object(esi_auth, "verify_access_token",
                          side_effect=RuntimeError("clock skew")):
            with self.assertRaises(RuntimeError):
                esi_auth.refresh_access_token("client-id", 93250540)
        self.assertEqual(saved["cid"], 93250540)
        self.assertEqual(saved["bundle"]["refresh_token"], "r-new")

    def test_cached_access_token_avoids_network(self):
        from evetimer.services import esi_auth
        old = {"access_token": "cached", "refresh_token": "r", "expires_at": 1e12}
        with patch.object(esi_auth, "load_credentials", return_value=old), \
             patch.object(esi_auth, "_request_json") as request:
            self.assertEqual(esi_auth.refresh_access_token("client-id", 1),
                             "cached")
        request.assert_not_called()


class ResumeHarness(TimerSyncMixin, TimerCycleMixin):
    def __init__(self):
        self.sync_info = {'name': 'Test'}
        self.char_name = 'Test'
        self.log_path = 'gamelog.txt'
        self.running = False
        self.remaining = 1200
        self._cycle_seconds = 1200
        self.alert_done = False
        self._first_anchor = None
        self._latest_anchor_source = None
        self._deadline = self._paused_left = self._job = None
        self.start_btn = self.confidence_label = None
        self._watch_since_mono = 0
        self._last_bounty_mono = None
        self._log_observation_ok = True
        self._confidence_state = None
        self.status = []
    def _render(self): pass
    def _schedule(self): pass
    def _restyle(self, *args): pass
    def _update_status(self, text, color=None): self.status.append(text)


class ResumeIntegration(unittest.TestCase):
    def _restore(self, saved, config=None, monotonic=1000.0, char="Test"):
        decoded = decode_state(saved)
        if decoded is not None and char is not None:
            decoded["char"] = char
        harness = ResumeHarness()
        with patch("evetimer.services.synchronization._load_config",
                   return_value=config or {}), \
             patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("evetimer.services.synchronization.load_state",
                   return_value=decoded), \
             patch("time.monotonic", return_value=monotonic):
            restored = harness._restore_cycle()
        return restored, harness

    def test_restores_running_cycle(self):
        saved = build_state(saved_at=NOW - timedelta(seconds=10),
                            anchor=NOW - timedelta(minutes=5), source="log-watch",
                            cycle_seconds=1200, running=True,
                            deadline_utc=NOW + timedelta(seconds=90), paused_left=None)
        restored, harness = self._restore(saved)
        self.assertTrue(restored)
        self.assertTrue(harness.running)
        self.assertEqual(harness.remaining, 90)
        self.assertEqual(harness._deadline, 1090)
        self.assertEqual(harness._latest_anchor_source, "resume")
        self.assertEqual(harness._cycle_seconds, 1200)

    def test_restores_paused_timer_without_starting(self):
        saved = build_state(saved_at=NOW, anchor=None, source="payout-received",
                            cycle_seconds=1200, running=False,
                            deadline_utc=None, paused_left=123.25)
        restored, harness = self._restore(saved)
        self.assertTrue(restored)
        self.assertFalse(harness.running)
        self.assertEqual(harness._paused_left, 123.25)
        self.assertEqual(harness.remaining, 124)
        self.assertIsNone(harness._deadline)

    def test_stale_state_is_cleared(self):
        saved = build_state(saved_at=NOW - timedelta(days=3), anchor=None,
                            source="log-watch", cycle_seconds=1200, running=True,
                            deadline_utc=NOW - timedelta(days=3), paused_left=None)
        with patch("evetimer.services.synchronization.clear_state") as cleared:
            restored, harness = self._restore(saved)
        self.assertFalse(restored)
        self.assertFalse(harness.running)
        cleared.assert_called_once()

    def test_state_from_other_character_is_ignored(self):
        saved = build_state(saved_at=NOW, anchor=None, source="log-watch",
                            cycle_seconds=1200, running=True,
                            deadline_utc=NOW + timedelta(seconds=90),
                            paused_left=None, char="Other")
        restored, harness = self._restore(saved, char="Other")
        self.assertFalse(restored)
        self.assertFalse(harness.running)
        self.assertEqual(harness.remaining, 1200)

    def test_resume_can_be_disabled(self):
        saved = build_state(saved_at=NOW, anchor=None, source="log-watch",
                            cycle_seconds=1200, running=True,
                            deadline_utc=NOW + timedelta(seconds=90), paused_left=None)
        with patch("evetimer.services.synchronization.clear_state") as cleared:
            restored, _ = self._restore(saved, config={"resume_cycle": False})
        self.assertFalse(restored)
        cleared.assert_called_once()


if __name__ == '__main__':
    unittest.main()
