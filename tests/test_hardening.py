"""Endurecimento dos P3 da auditoria da 8.1.

Cobre os seis pontos tratados depois da revisão:

1. F6 seguido do mesmo payout na Wallet confirma o selo sem mover o relógio;
2. a consulta à Wallet tem cadência proporcional à proximidade da virada;
3. requisição sem resposta é abandonada (watchdog) em vez de travar;
4. o diagnóstico de relógio não sobrescreve a mensagem do ciclo;
5. ``update_config`` não perde escritas concorrentes;
6. a suíte não grava no ``~/.evetimer`` real (coberto por ``tests/__init__``).
"""

import json
import math
import os
import re
import tempfile
import threading
import time
import unittest
import io
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from evetimer.config import storage
from evetimer import log as app_log
from evetimer.core.cycle import ACTIVE, IDLE, WAIT_PAYOUT
from evetimer.core.timer import TimerCycleMixin
from evetimer.services.synchronization import (WALLET_POLL_ACTIVE_S,
                                               WALLET_POLL_FAIL_S,
                                               WALLET_POLL_IDLE_S,
                                               WALLET_POLL_NEAR_S,
                                               WALLET_REQUEST_TIMEOUT_S,
                                               TimerSyncMixin)

NOW = datetime(2026, 11, 10, 0, 22, 47)
BOUNTY_LINE = ("[ {ts} ] (bounty) <color=0xff00aa00>1.000 ISK "
               "added to next bounty payout")


class Harness(TimerSyncMixin, TimerCycleMixin):
    def __init__(self, char="Test", log_path="gamelog.txt"):
        self.sync_info = {'name': char}
        self.char_name = char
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
        self._wallet_started = None
        self._wallet_seq = 0
        self._wallet_failures = 0
        self._wallet_error = None
        self._wallet_pending = False
        self._pending_kill = None
        self._wallet_retry_started = None
        self.status = []
        self.errors = []
        self.requests = 0
        self.delays = []

    def _record_payout(self, ts, kind): pass
    def _request_wallet(self, force=False): self.requests += 1
    def _schedule_payout_retry(self): pass
    def _cancel_payout_retry(self): pass
    def _update_status(self, text, color=None): self.status.append(text)
    def _on_wallet_error(self, error): self.errors.append(error)
    def _render(self): pass
    def _schedule(self): pass
    def _restyle(self, *args): pass
    def _flash(self, *args): pass
    def _beep(self, count): pass
    def _persist_cycle_state(self): pass
    def _cancel_job(self): self._job = None
    def after(self, ms, fn=None): self.delays.append(ms); return 'job'
    def after_cancel(self, *args): pass
    def winfo_exists(self): return True


class DeclaredPayoutConfirmation(unittest.TestCase):
    """P3-1: F6 + Wallet do mesmo payout não move o cronômetro."""

    def _f6_cycle(self):
        harness = Harness()
        harness._set_phase(ACTIVE)
        harness.running = True
        harness._first_anchor = harness._anchor_utc = NOW
        harness._latest_anchor_source = "payout-received"
        harness._deadline = 1000.0 + 1200
        harness._wallet_last = NOW - timedelta(minutes=20)
        return harness

    def test_wallet_confirms_f6_within_tolerance(self):
        harness = self._f6_cycle()
        with patch("time.monotonic", return_value=1000.0), \
                patch.object(harness, "_wallet_value_matches",
                             return_value=(True, "valor confere")):
            harness._on_wallet_snapshot({
                "last": NOW + timedelta(seconds=40), "cycle_seconds": 1200})
        self.assertEqual(harness._cycle_phase, ACTIVE)
        self.assertEqual(harness._first_anchor, NOW)          # não reancorou
        self.assertEqual(harness._deadline, 2200.0)           # relógio intacto
        self.assertEqual(harness._latest_anchor_source, "wallet")

    def test_payout_long_after_f6_takes_the_normal_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            path.write_text(BOUNTY_LINE.format(ts="2026.11.10 00:22:00") + "\n",
                            encoding="utf-8")
            harness = self._f6_cycle()
            harness.log_path = str(path)
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0), \
                 patch.object(harness, "_wallet_value_matches",
                              return_value=(True, "valor confere")):
                harness._on_wallet_snapshot({
                    "last": NOW + timedelta(minutes=10), "cycle_seconds": 1200})
        # Sem kill após esse payout, o ciclo correto é aguardar a próxima kill.
        self.assertEqual(harness._cycle_phase, IDLE)
        self.assertIsNone(harness._first_anchor)


class WalletPollCadence(unittest.TestCase):
    """P3-2: cadência proporcional à proximidade da virada."""

    def _delay(self, phase, left=None, failures=0):
        harness = Harness()
        harness._set_phase(phase)
        if left is not None: harness._deadline = 1000.0 + left
        harness._wallet_failures = failures
        with patch("time.monotonic", return_value=1000.0):
            harness._wallet_poll()
        return harness.delays[-1], harness.requests

    def test_idle_polls_slowly_and_does_not_request(self):
        delay, requests = self._delay(IDLE)
        self.assertEqual(delay, WALLET_POLL_IDLE_S * 1000)
        self.assertEqual(requests, 0)

    def test_active_far_from_deadline_is_moderate(self):
        delay, requests = self._delay(ACTIVE, left=900)
        self.assertEqual(delay, WALLET_POLL_ACTIVE_S * 1000)
        self.assertEqual(requests, 1)

    def test_active_near_deadline_is_fast(self):
        delay, _ = self._delay(ACTIVE, left=60)
        self.assertEqual(delay, WALLET_POLL_NEAR_S * 1000)

    def test_wait_payout_is_fast(self):
        delay, requests = self._delay(WAIT_PAYOUT)
        self.assertEqual(delay, WALLET_POLL_NEAR_S * 1000)
        self.assertEqual(requests, 1)

    def test_many_failures_back_off(self):
        delay, _ = self._delay(WAIT_PAYOUT, failures=3)
        self.assertEqual(delay, WALLET_POLL_FAIL_S * 1000)


class WalletWatchdog(unittest.TestCase):
    """P3-3: requisição sem resposta é abandonada."""

    def test_poll_abandons_stale_request(self):
        harness = Harness()
        harness._wallet_inflight = True
        harness._wallet_started = 1000.0 - WALLET_REQUEST_TIMEOUT_S - 5
        with patch("time.monotonic", return_value=1000.0):
            harness._poll_wallet()
        self.assertFalse(harness._wallet_inflight)
        self.assertTrue(harness.errors, "o usuário deve saber que expirou")

    def test_poll_waits_within_timeout(self):
        harness = Harness()
        harness._wallet_inflight = True
        harness._wallet_started = 1000.0 - 1
        with patch("time.monotonic", return_value=1000.0):
            harness._poll_wallet()
        self.assertTrue(harness._wallet_inflight)
        self.assertEqual(harness.delays[-1], 100)

    def test_stale_request_does_not_block_a_new_one(self):
        harness = Harness()
        harness._wallet_inflight = True
        harness._wallet_started = 1000.0 - WALLET_REQUEST_TIMEOUT_S - 5
        with patch("time.monotonic", return_value=1000.0), \
             patch("evetimer.services.synchronization.character_id_for",
                   return_value=1), \
             patch("evetimer.services.synchronization._load_config",
                   return_value={"esi_client_id": "client"}), \
             patch("evetimer.services.synchronization.wallet_summary",
                   return_value={"last": None}), \
             patch("evetimer.services.synchronization.threading.Thread") as thread:
            thread.return_value.start.return_value = None
            TimerSyncMixin._request_wallet(harness, force=True)
        thread.assert_called_once()
        self.assertTrue(harness._wallet_inflight)
        self.assertFalse(harness._wallet_pending)

    def test_stale_result_does_not_stop_polling(self):
        harness = Harness()
        harness._wallet_seq = 2            # requisição atual
        harness._wallet_inflight = True
        harness._wallet_started = 1000.0
        harness._wallet_queue_ref().put((1, None, None))   # resultado antigo
        with patch("time.monotonic", return_value=1000.0):
            harness._poll_wallet()
        self.assertTrue(harness._wallet_inflight)
        self.assertEqual(harness.delays[-1], 100,
                         "a fila da requisição atual ficaria sem quem a lesse")


class DiagDoesNotClobberStatus(unittest.TestCase):
    """P3-4: o Δ log×PC não apaga a mensagem do ciclo."""

    def _widget(self):
        from evetimer.ui.timer import TimerFrame

        class Widget:
            status_label = None
            _update_status = TimerFrame._update_status
            _status_details = TimerFrame._status_details
            _paint_status = TimerFrame._paint_status
        return Widget()

    def test_new_status_has_priority_over_diag(self):
        widget = self._widget()
        widget._diag_pill = True
        widget._update_status("✓ payout confirmado")
        self.assertFalse(widget._diag_pill)
        self.assertEqual(widget._status_text, "✓ payout confirmado")

    def test_diag_is_always_in_the_tooltip(self):
        widget = self._widget()
        widget._update_status("confirmando payout")
        widget._clock_diag = "Δ +7s log vs PC"
        self.assertEqual(widget._status_details(),
                         "confirmando payout\nΔ +7s log vs PC")


class ConfigConcurrency(unittest.TestCase):
    """P3-5: lê-modifica-grava não perde chaves."""

    def test_two_updates_keep_both_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            Path(path).write_text("{}", encoding="utf-8")
            old_path = storage._CONFIG_PATH
            old_cache = dict(storage._config_cache)
            storage._CONFIG_PATH = path
            storage._config_cache.update(signature=None, data={})
            try:
                real_load = storage._load_config
                def slow_load():
                    cfg = real_load()
                    time.sleep(0.01)
                    return cfg
                with patch.object(storage, "_load_config", side_effect=slow_load):
                    threads = [
                        threading.Thread(target=lambda: storage.update_config(visual_mode="ultra")),
                        threading.Thread(target=lambda: storage.update_config(clock_offset_s=1.5)),
                    ]
                    [t.start() for t in threads]
                    [t.join(5) for t in threads]
                saved = json.loads(Path(path).read_text(encoding="utf-8"))
                self.assertEqual(saved.get("visual_mode"), "ultra")
                self.assertEqual(saved.get("clock_offset_s"), 1.5)
            finally:
                storage._CONFIG_PATH = old_path
                storage._config_cache.update(old_cache)


class WalletPhaseSync(unittest.TestCase):
    """P3 do modo automático: conferir a fase pela Wallet durante a sessão."""

    def _harness(self, tmp, current_left, running=True):
        payout = NOW - timedelta(seconds=1500)
        path = Path(tmp) / "log.txt"
        # âncora = primeira kill após o payout (NOW-1490); kills a cada 30 s.
        lines = []
        for offset in range(10, 1490, 30):
            moment = payout + timedelta(seconds=offset)
            lines.append(BOUNTY_LINE.format(ts=f"{moment:%Y.%m.%d %H:%M:%S}") + "\n")
        path.write_text("".join(lines), encoding="utf-8")
        harness = Harness(log_path=str(path))
        harness._set_phase(ACTIVE)
        harness.running = running
        harness._cycle_seconds = 1200
        harness._first_anchor = harness._anchor_utc = payout + timedelta(seconds=10)
        harness._deadline = 1000.0 + current_left
        return harness, payout

    def test_small_deviation_is_applied(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, payout = self._harness(tmp, current_left=905)
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0):
                harness._sync_phase_from_wallet(payout)
        self.assertEqual(harness._deadline, 1000.0 + 910)   # 1200 - 1490 % 1200
        self.assertTrue(any("ajuste" in s for s in harness.status))
        self.assertEqual(harness._latest_anchor_source, "wallet")
        self.assertEqual(harness._confidence_state[0], "WALLET")

    def test_aligned_phase_sets_wallet_badge_without_moving_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, payout = self._harness(tmp, current_left=910)
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0):
                harness._sync_phase_from_wallet(payout)
        self.assertEqual(harness._deadline, 1910.0)
        self.assertEqual(harness._latest_anchor_source, "wallet")
        self.assertEqual(harness._confidence_state[0], "WALLET")

    def test_large_deviation_keeps_the_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, payout = self._harness(tmp, current_left=600)
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0):
                harness._sync_phase_from_wallet(payout)
        self.assertEqual(harness._deadline, 1600.0)
        self.assertTrue(any("diverge" in s for s in harness.status))
        self.assertNotEqual(harness._latest_anchor_source, "wallet")

    def test_paused_timer_is_not_moved(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, payout = self._harness(tmp, current_left=905, running=False)
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0):
                harness._sync_phase_from_wallet(payout)
        self.assertEqual(harness._deadline, 1905.0)
        self.assertNotEqual(harness._latest_anchor_source, "wallet")

    def test_snapshot_with_older_payout_tries_the_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, payout = self._harness(tmp, current_left=905)
            harness._wallet_last = payout - timedelta(seconds=1200)
            with patch("evetimer.services.synchronization._sane_now_eve",
                       return_value=(NOW, 0, "pc")), \
                 patch("time.monotonic", return_value=1000.0), \
                 patch.object(harness, "_wallet_value_matches",
                              return_value=(True, "valor confere")):
                harness._on_wallet_snapshot({"last": payout, "cycle_seconds": 1200})
        self.assertEqual(harness._deadline, 1000.0 + 910)
        self.assertEqual(harness._wallet_last, payout)


class LogWriter(unittest.TestCase):
    """O ``_log`` não pode duplicar a linha quando o stdout é o próprio arquivo."""

    PATTERN = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] ")

    def test_file_writer_does_not_duplicate_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.log")
            writer = app_log._FileWriter(path)
            with patch.object(app_log, "_LOG_PATH", path), \
                 patch.object(app_log.sys, "stdout", writer):
                app_log._log("linha única")
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("linha única", lines[0])

    def test_file_writer_prefixes_the_timestamp_once(self):
        """Regressão: o ``print`` manda ``msg`` e ``\\n`` separados.

        Prefixar cada pedaço gravava ``[hora] msg[hora] `` na mesma linha.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.log")
            writer = app_log._FileWriter(path)
            with patch.object(app_log, "_LOG_PATH", path), \
                 patch.object(app_log.sys, "stdout", writer):
                app_log._log("mensagem qualquer")
            line = Path(path).read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(line.count("[" + datetime.now().strftime("%Y-%m-%d")), 1, line)
        self.assertRegex(line, self.PATTERN)
        self.assertTrue(line.endswith("mensagem qualquer"), line)

    def test_file_writer_buffers_partial_writes(self):
        """Escrita sem ``\\n`` não deve virar linha até fechar."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.log")
            writer = app_log._FileWriter(path)
            writer.write("parcial")
            pending = Path(path).read_text(encoding="utf-8") if os.path.exists(path) else ""
            self.assertEqual(pending, "")
            writer.write(" completa\n")
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith("parcial completa"), lines[0])
        self.assertRegex(lines[0], self.PATTERN)

    def test_file_writer_splits_multiple_lines_each_with_one_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.log")
            writer = app_log._FileWriter(path)
            writer.write("um\ndois\ntres\n")
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)
        for line, text in zip(lines, ("um", "dois", "tres")):
            self.assertRegex(line, self.PATTERN)
            self.assertTrue(line.endswith(text), line)

    def test_console_writer_uses_the_same_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.log")
            console = io.StringIO()
            with patch.object(app_log, "_LOG_PATH", path), \
                 patch.object(app_log.sys, "stdout", console):
                app_log._log("no console")
            line = Path(path).read_text(encoding="utf-8").splitlines()[0]
        self.assertRegex(line, self.PATTERN)
        self.assertTrue(line.endswith("no console"), line)

    def test_console_still_gets_the_file_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.log")
            console = io.StringIO()
            with patch.object(app_log, "_LOG_PATH", path), \
                 patch.object(app_log.sys, "stdout", console):
                app_log._log("no console")
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("no console", console.getvalue())


class WalletDataAge(unittest.TestCase):
    """O tooltip mostra a idade do dado da Wallet (o ESI declara no header)."""

    def test_line_carries_generation_time_age_and_next_update(self):
        from evetimer.core.metrics import wallet_age_line
        data_at = 1794718467.0
        line = wallet_age_line(data_at, data_at + 3600, now=data_at + 120)
        self.assertIn("Wallet: dados de", line)
        self.assertIn("UTC", line)
        self.assertIn("2 min atrás", line)
        self.assertIn("ESI atualiza ~", line)

    def test_no_line_without_timestamp(self):
        from evetimer.core.metrics import wallet_age_line
        self.assertIsNone(wallet_age_line(None, None))

    def test_expired_cache_does_not_promise_an_update(self):
        from evetimer.core.metrics import wallet_age_line
        data_at = 1794718467.0
        line = wallet_age_line(data_at, data_at + 60, now=data_at + 600)
        self.assertNotIn("atualiza", line)

    def test_last_modified_header_is_parsed(self):
        from evetimer.services.esi_wallet import _last_modified
        stamp = _last_modified({"Last-Modified": "Sun, 15 Nov 2026 04:34:38 GMT"})
        self.assertIsNotNone(stamp)
        self.assertEqual(int(stamp) % 60, 38)

    def test_missing_last_modified_is_none(self):
        from evetimer.services.esi_wallet import _last_modified
        self.assertIsNone(_last_modified({}))
        self.assertIsNone(_last_modified({"Last-Modified": "nao e uma data"}))


class TestIsolation(unittest.TestCase):
    """P3-6: a suíte roda fora do diretório real do usuário."""

    def test_paths_are_redirected(self):
        home = os.path.expanduser("~")
        real = os.path.join(home, ".evetimer")
        for module, attr in ((app_log, "_LOG_PATH"), (storage, "_CONFIG_PATH"),
                     (storage, "_PAYOUTS_PATH"), (storage, "_STATE_PATH")):
            value = getattr(module, attr)
            if value is None:      # log desligado durante a suíte: nada a poluir
                continue
            self.assertFalse(os.path.dirname(value).lower().startswith(real.lower()),
                             f"{attr} aponta para o diretório real: {value}")

    def test_suite_does_not_write_the_user_log(self):
        self.assertIsNone(app_log._LOG_PATH)


if __name__ == '__main__':
    unittest.main()
