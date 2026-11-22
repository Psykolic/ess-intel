"""Aviso persistente quando a fase do cronômetro diverge da Wallet (#82).

A Wallet **não** move o cronômetro quando a fase diverge acima de
``WALLET_SYNC_TOLERANCE_S`` (o ESI pode entregar o payout com mais de 1 h de
atraso; decisão da #81). O que muda aqui é só o aviso: ele fica guardado e
visível até Reload, parada, nova âncora pela Wallet ou fase de volta à tolerância.

Os testes chamam as funções reais de produção (``TimerSyncMixin`` e ``TimerFrame``).
"""

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

try:                                    # unittest discover -s tests
    from test_hardening import BOUNTY_LINE, NOW, Harness
except ImportError:                     # execução como pacote (python -m unittest tests...)
    from tests.test_hardening import BOUNTY_LINE, NOW, Harness

from evetimer.core.cycle import ACTIVE
from evetimer.ui.timer import TimerFrame

SANE = "evetimer.services.synchronization._sane_now_eve"


class _Label:
    """Rótulo mínimo: guarda o último texto pintado."""

    def __init__(self):
        self.text = None

    def config(self, text=None, fg=None):
        self.text = text


class _Painter:
    """Usa os métodos reais do ``TimerFrame`` sem criar janela Tk."""

    _paint_status = TimerFrame._paint_status
    _status_details = TimerFrame._status_details

    def __init__(self, divergence=None, payout_ts=None, status_text="ciclo"):
        self.status_label = _Label()
        self._wallet_phase_divergence_s = divergence
        self._wallet_payout_ts = payout_ts
        self._status_text = status_text
        self._clock_diag = None
        self.sync_info = None


def _harness(tmp, current_left):
    """Mesma montagem do ``WalletPhaseSync`` de ``test_hardening``."""
    payout = NOW - timedelta(seconds=1500)
    path = Path(tmp) / "log.txt"
    lines = []
    for offset in range(10, 1490, 30):
        moment = payout + timedelta(seconds=offset)
        lines.append(BOUNTY_LINE.format(ts=f"{moment:%Y.%m.%d %H:%M:%S}") + "\n")
    path.write_text("".join(lines), encoding="utf-8")
    harness = Harness(log_path=str(path))
    harness._set_phase(ACTIVE)
    harness.running = True
    harness._cycle_seconds = 1200
    harness._first_anchor = harness._anchor_utc = payout + timedelta(seconds=10)
    harness._deadline = 1000.0 + current_left
    return harness, payout


def _sync(harness, payout):
    with patch(SANE, return_value=(NOW, 0, "pc")), \
         patch("time.monotonic", return_value=1000.0):
        harness._sync_phase_from_wallet(payout)


class AvisoDeFaseDivergente(unittest.TestCase):
    def test_desvio_grande_ativa_o_aviso_sem_mover_o_relogio(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, payout = _harness(tmp, current_left=600)   # esperado 910 -> delta +310 s
            _sync(harness, payout)
        self.assertEqual(harness._deadline, 1600.0)             # relógio intocado
        self.assertAlmostEqual(harness._wallet_phase_divergence_s, 310.0, places=1)
        self.assertEqual(harness._wallet_payout_ts, payout)
        self.assertNotEqual(harness._latest_anchor_source, "wallet")
        texto = harness.status[-1]
        self.assertIn("diverge", texto)
        self.assertIn("use Reload logo após o próximo payout", texto)
        self.assertNotIn("Reload reancora", texto)

    def test_desvio_pequeno_nao_ativa_o_aviso_e_mantem_o_ajuste_fino(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, payout = _harness(tmp, current_left=905)  # delta +5 s
            _sync(harness, payout)
        self.assertIsNone(getattr(harness, "_wallet_phase_divergence_s", None))
        self.assertEqual(harness._deadline, 1000.0 + 910)       # ajuste fino de antes
        self.assertEqual(harness._latest_anchor_source, "wallet")

    def test_fase_de_volta_a_tolerancia_limpa_o_aviso(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness, payout = _harness(tmp, current_left=600)
            _sync(harness, payout)
            self.assertIsNotNone(harness._wallet_phase_divergence_s)
            harness._deadline = 1000.0 + 905                    # agora dentro da tolerância
            _sync(harness, payout)
        self.assertIsNone(harness._wallet_phase_divergence_s)
        self.assertIsNone(harness._wallet_payout_ts)

    def test_reload_limpa_o_aviso(self):
        harness = Harness()
        harness._wallet_phase_divergence_s = -298.4
        harness._wallet_payout_ts = NOW
        with patch(SANE, return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._new_cycle_payout()
        self.assertIsNone(harness._wallet_phase_divergence_s)
        self.assertIsNone(harness._wallet_payout_ts)

    def test_parar_o_cronometro_limpa_o_aviso(self):
        harness = Harness()
        harness._wallet_phase_divergence_s = 120.0
        harness._wallet_payout_ts = NOW
        harness._reset_idle("parado")
        self.assertIsNone(harness._wallet_phase_divergence_s)

    def test_nova_ancora_pela_wallet_limpa_o_aviso(self):
        harness = Harness()
        harness._wallet_phase_divergence_s = 120.0
        harness._wallet_payout_ts = NOW
        with patch(SANE, return_value=(NOW, 0, "pc")), \
             patch("time.monotonic", return_value=1000.0):
            harness._apply_wallet_payout(NOW - timedelta(seconds=30))
        self.assertIsNone(harness._wallet_phase_divergence_s)

    def test_limpar_sem_aviso_ativo_e_inofensivo(self):
        harness = Harness()
        harness._clear_wallet_phase_warning("teste")            # não levanta
        self.assertIsNone(getattr(harness, "_wallet_phase_divergence_s", None))


class AvisoNaTela(unittest.TestCase):
    def test_outra_mensagem_de_status_nao_apaga_a_marca(self):
        painter = _Painter(divergence=-298.4)
        painter._paint_status("✓ payout confirmado")
        self.assertEqual(painter.status_label.text,
                         "✓ payout confirmado · ⚠ fase deslocada -298s")
        painter._paint_status("CONFIRMANDO: prazo vencido")
        self.assertTrue(painter.status_label.text.endswith("· ⚠ fase deslocada -298s"))

    def test_sem_aviso_o_texto_nao_muda(self):
        painter = _Painter(divergence=None)
        painter._paint_status("ciclo")
        self.assertEqual(painter.status_label.text, "ciclo")

    def test_mensagem_do_proprio_aviso_nao_duplica_a_marca(self):
        painter = _Painter(divergence=310.0)
        msg = "⚠ Wallet diverge +310s (fase deslocada) · cronômetro mantido"
        painter._paint_status(msg)
        self.assertEqual(painter.status_label.text, msg)

    def test_tooltip_explica_o_desvio(self):
        painter = _Painter(divergence=-298.4, payout_ts=NOW)
        detalhes = painter._status_details()
        self.assertIn("fase deslocada -298s", detalhes)
        self.assertIn(f"{NOW:%H:%M:%S}", detalhes)
        self.assertIn("use Reload logo após o próximo payout", detalhes)

    def test_tooltip_sem_aviso_fica_como_antes(self):
        painter = _Painter(divergence=None, status_text="ciclo")
        self.assertEqual(painter._status_details(), "ciclo")


if __name__ == "__main__":
    unittest.main()
