"""Testes de taxa fixa ESS — regra do jogo 70%."""

import unittest
from decimal import Decimal

import pathlib

from evetimer.services.economy import ESS_WITHDRAWAL_RATE, calculate_ess_economy


class TestESSRate(unittest.TestCase):
    def test_ess_withdrawal_rate_is_0_70(self):
        self.assertEqual(ESS_WITHDRAWAL_RATE, Decimal("0.70"))

    def test_calculate_ess_economy(self):
        result = calculate_ess_economy(1_000_000)
        self.assertEqual(result["ess_accrued"], 400000)
        self.assertEqual(result["ess_withdrawal"], 280000)


class TestDashboardFonte(unittest.TestCase):
    """Garante que o campo editavel nao volte ao dashboard."""

    def test_sem_campo_editavel(self):
        fonte = (pathlib.Path(__file__).resolve().parent.parent
                 / "evetimer/ui/dashboard.py").read_text(encoding="utf-8")
        for proibido in ("withdrawal_entry", "apply_withdrawal_simulation",
                         "ess_withdrawal_simulation_rate", "Simulação saque ESS"):
            self.assertNotIn(proibido, fonte)
