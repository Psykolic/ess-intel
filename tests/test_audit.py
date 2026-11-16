"""Auditoria da 8.1: regressões encontradas na revisão de código.

Cada teste aqui corresponde a um defeito real observado:

- retomada no modo ``legacy`` não pode restaurar uma confirmação de Wallet
  (o modo não consulta a Wallet e o cronômetro ficaria parado em 00:00);
- o estado do ciclo é por personagem, para que uma segunda instância (ou a
  troca de personagem) não apague o ciclo salvo de outro personagem;
- duas renovações de token simultâneas não podem usar o mesmo refresh token;
- o modo ultra compacto não tem pill de status: o texto precisa sobreviver e
  ser exposto pelo tooltip do cronômetro;
- o watcher lê o relógio uma vez por poll, não uma vez por linha de bounty.
"""

import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from evetimer.core.cycle import ACTIVE, IDLE, WAIT_PAYOUT
from evetimer.core.timer import TimerCycleMixin
from evetimer.services import esi_auth, session_state
from evetimer.services.session_state import (build_state, decode_state,
                                              load_state, save_state, state_path)
from evetimer.services.synchronization import TimerSyncMixin

NOW = datetime(2026, 11, 10, 0, 22, 47)
BOUNTY_LINE = ("[ {ts} ] (bounty) <color=0xff00aa00>1.000 ISK "
               "added to next bounty payout")


class Harness(TimerSyncMixin, TimerCycleMixin):
    """Timer sem Tk: só o que a máquina de estados consome."""

    def __init__(self, char="Test", mode="log_wallet", log_path="gamelog.txt"):
        self.sync_info = {'name': char}
        self.char_name = char
        self.log_path = log_path
        self._cycle_mode = mode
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
        self._wallet_queue = None
        self._wallet_job = self._payout_job = None
        self._wallet_inflight = False
        self._wallet_seq = 0
        self._wallet_failures = 0
        self._wallet_error = None
        self._wallet_pending = False
        self._pending_kill = None
        self._wallet_retry_started = None
        self._watch_job = None
        self._watch_offset = 0
        self._watch_buffer = b""
        self._watch_recent_bounties = []
        self._last_burst_ts = None
        self._watch_interval_ms = 3000
        self.status = []
        self.payouts = []
        self.wallet_requests = 0

    def _record_payout(self, ts, kind): self.payouts.append((ts, kind))
    def _request_wallet(self, force=False): self.wallet_requests += 1
    def _register_burst(self, *args): pass
    def _schedule_payout_retry(self): pass
    def _cancel_payout_retry(self): pass
    def _update_status(self, text, color=None): self.status.append(text)
    def _render(self): pass
    def _schedule(self): pass
    def _restyle(self, *args): pass
    def _flash(self, *args): pass
    def _beep(self, count): pass
    def _cancel_job(self): self._job = None
    def after(self, *args): return 'job'
    def after_cancel(self, *args): pass
    def winfo_exists(self): return True


class LegacyResume(unittest.TestCase):
    def _saved_wait_payout(self):
        decoded = decode_state(build_state(
            saved_at=NOW, anchor=NOW - timedelta(seconds=1250),
            source="wallet-wait", cycle_seconds=1200, running=False,
            deadline_utc=None, paused_left=None, phase=WAIT_PAYOUT))
        decoded["char"] = "Test"
        return decoded

    def test_legacy_does_not_restore_wait_payout(self):
        harness = Harness(mode="legacy")
        with patch("evetimer.services.synchronization._load_config",
                   return_value={}), \
             patch("evetimer.services.synchronization.load_state",
                   return_value=self._saved_wait_payout()), \
             patch("evetimer.services.synchronization.clear_state") as cleared, \
             patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            restored = harness._restore_cycle()
        self.assertFalse(restored)
        self.assertEqual(harness._cycle_phase, IDLE)
        self.assertFalse(harness.running)
        self.assertEqual(harness.remaining, 1200)
        self.assertGreaterEqual(cleared.call_count, 1)

    def test_wallet_mode_still_restores_wait_payout(self):
        harness = Harness(mode="log_wallet")
        harness._persist_cycle_state = lambda: None
        with patch("evetimer.services.synchronization._load_config",
                   return_value={}), \
             patch("evetimer.services.synchronization.load_state",
                   return_value=self._saved_wait_payout()), \
             patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            restored = harness._restore_cycle()
        self.assertTrue(restored)
        self.assertEqual(harness._cycle_phase, WAIT_PAYOUT)


class PerCharacterState(unittest.TestCase):
    def test_state_path_is_per_character(self):
        with patch.object(session_state, "_STATE_PATH",
                          os.path.join("C:", "tmp", "timer_state.json")):
            self.assertNotEqual(state_path("Alexa Rocker"),
                                state_path("Dari Ordadre"))
            self.assertTrue(state_path("Alexa Rocker").endswith(
                "timer_state-alexa-rocker.json"))
            # Sem personagem (modo manual) continua no arquivo global.
            self.assertTrue(state_path(None).endswith("timer_state.json"))

    def test_idle_instance_does_not_delete_other_character_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "timer_state.json")
            with patch.object(session_state, "_STATE_PATH", path):
                running = Harness(char="Alexa Rocker")
                running._set_phase(ACTIVE)
                running.running = True
                running._deadline = 1900.0
                running._first_anchor = running._anchor_utc = NOW - timedelta(seconds=300)
                with patch("evetimer.services.synchronization._sane_now_eve",
                           return_value=(NOW, 0, "pc")), \
                     patch("time.monotonic", return_value=1000.0):
                    running._persist_cycle_state()
                saved_path = state_path("Alexa Rocker")
                self.assertTrue(os.path.isfile(saved_path))
                self.assertEqual(load_state(saved_path)["char"], "Alexa Rocker")

                idle = Harness(char="Dari Ordadre")
                with patch("evetimer.services.synchronization._sane_now_eve",
                           return_value=(NOW, 0, "pc")), \
                     patch("time.monotonic", return_value=1000.0):
                    idle._persist_cycle_state()
                self.assertTrue(os.path.isfile(saved_path),
                                "o ciclo do outro personagem foi apagado")
                self.assertFalse(os.path.isfile(state_path("Dari Ordadre")))

    def test_global_state_from_previous_version_is_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            global_path = os.path.join(tmp, "timer_state.json")
            with patch.object(session_state, "_STATE_PATH", global_path):
                save_state(build_state(
                    saved_at=NOW, anchor=NOW - timedelta(seconds=300),
                    source="wallet", cycle_seconds=1200, running=True,
                    deadline_utc=NOW + timedelta(seconds=900),
                    paused_left=None, phase=ACTIVE, char="Test"), global_path)
                harness = Harness(char="Test")
                with patch("evetimer.services.synchronization._load_config",
                           return_value={}), \
                     patch("evetimer.services.synchronization._sane_now_eve",
                           return_value=(NOW, 0, "pc")), \
                     patch("time.monotonic", return_value=1000.0):
                    restored = harness._restore_cycle()
                self.assertTrue(restored)
                self.assertEqual(harness.remaining, 900)
                self.assertFalse(os.path.isfile(global_path),
                                 "o arquivo global deveria ser consumido")
                self.assertTrue(os.path.isfile(state_path("Test")))


class RefreshTokenRace(unittest.TestCase):
    def test_two_threads_make_a_single_sso_request(self):
        calls = []

        def fake_request(url, form=None, headers=None):
            calls.append(form["refresh_token"])
            time.sleep(0.15)
            return {"access_token": "new", "refresh_token": "rotated",
                    "expires_in": 1200}

        store = {"bundle": {"access_token": "old", "refresh_token": "r-1",
                            "expires_at": 0}}
        results, errors = [], []

        def worker():
            try:
                results.append(esi_auth.refresh_access_token("client", 7))
            except Exception as exc:  # pragma: no cover - diagnóstico
                errors.append(repr(exc))

        with patch.object(esi_auth, "load_credentials",
                          side_effect=lambda cid: dict(store["bundle"])), \
             patch.object(esi_auth, "save_credentials",
                          side_effect=lambda cid, b: store.update(bundle=dict(b))), \
             patch.object(esi_auth, "_request_json", side_effect=fake_request), \
             patch.object(esi_auth, "verify_access_token",
                          return_value={"character_id": 7}):
            threads = [threading.Thread(target=worker) for _ in range(2)]
            [t.start() for t in threads]
            [t.join(5) for t in threads]

        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 1,
                         f"o mesmo refresh token foi usado {len(calls)} vezes")
        self.assertEqual(results, ["new", "new"])
        self.assertEqual(store["bundle"]["refresh_token"], "rotated")


class UltraStatus(unittest.TestCase):
    def test_status_survives_without_pill(self):
        from evetimer.ui.timer import TimerFrame

        class WithoutPill:
            status_label = None
            _update_status = TimerFrame._update_status
            _status_details = TimerFrame._status_details
            _paint_status = TimerFrame._paint_status

        widget = WithoutPill()
        widget._update_status("✓ payout confirmado · EVE 00:22:47")
        self.assertEqual(widget._status_details(),
                         "✓ payout confirmado · EVE 00:22:47")


class WatcherClockReads(unittest.TestCase):
    def test_one_clock_read_per_poll(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            lines = [BOUNTY_LINE.format(
                ts=(NOW - timedelta(seconds=10 - i)).strftime("%Y.%m.%d %H:%M:%S"))
                for i in range(5)]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            harness = Harness(log_path=str(path))
            harness._set_phase(ACTIVE)
            harness._first_anchor = harness._anchor_utc = NOW - timedelta(minutes=1)
            harness._watch_offset = 0
            reads = []

            def clock(log_path=None):
                reads.append(log_path)
                return NOW, 0.0, "pc"

            with patch("evetimer.services.synchronization._sane_now_eve",
                       side_effect=clock), \
                 patch("evetimer.services.synchronization.find_latest_log",
                       return_value=None), \
                 patch("time.monotonic", return_value=1000.0):
                harness._poll_log_watch()

            self.assertEqual(len(reads), 1,
                             f"leitura do relógio {len(reads)}x para 5 kills")
            self.assertEqual(len(harness._watch_recent_bounties), 5)

    def _watch(self, harness, text):
        with patch("evetimer.services.synchronization._sane_now_eve",
                   return_value=(NOW, 0, "pc")), \
             patch("evetimer.services.synchronization.find_latest_log",
                   return_value=None), \
             patch("time.monotonic", return_value=1000.0):
            harness._watch_offset = 0
            Path(harness.log_path).write_text(text, encoding="utf-8")
            harness._poll_log_watch()

    def test_npc_combat_marks_the_session_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            harness = Harness(log_path=str(path))
            harness._set_phase(ACTIVE)
            harness._first_anchor = harness._anchor_utc = NOW - timedelta(minutes=1)
            npc = ("[ 2026.11.10 00:22:45 ] (combat) <color=0xff00ffff><b>125</b>"
                   "<font size=10>to</font> <b><color=0xffffffff>Pith Usurper"
                   "</b></font> - hits\n")
            self._watch(harness, npc)
            self.assertAlmostEqual(harness._last_combat_mono, 998.0)

    def test_capsuleer_combat_does_not_mark_the_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            harness = Harness(log_path=str(path))
            harness._set_phase(ACTIVE)
            harness._first_anchor = harness._anchor_utc = NOW - timedelta(minutes=1)
            player = ("[ 2026.11.10 00:22:45 ] (combat) <color=0xff00ffff><b>125</b>"
                      "<font size=10>to</font> <b><color=0xffffffff>"
                      "Alexa Rocker[-T0C-](Nestor)</b></font> - hits\n")
            self._watch(harness, player)
            self.assertIsNone(harness._last_combat_mono)


if __name__ == '__main__':
    unittest.main()
