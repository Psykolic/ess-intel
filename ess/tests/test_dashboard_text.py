"""Textos dos cartões do dashboard (#85 parte 2): sem Tk, só funções puras.

Regra central: o cartão "Payout confirmado (ESI)" só lê a Wallet; o bounty
bruto do Gamelog nunca aparece nele.
"""

import unittest

from evetimer.ui.dashboard_text import (ess_tooltip, peak_per_minute, rate_tooltip,
                                        received_tooltip, wallet_card)


def _fmt(value):
    return f"{value:.1f}"


def _observed(**kw):
    base = {"wallet_credit": 96.3, "members": 4, "available": 3, "partial": 0,
            "unavailable": 1, "complete": False}
    base.update(kw)
    return base


class WalletCardTest(unittest.TestCase):
    def test_value_is_wallet_credit_not_gamelog(self):
        value, sub = wallet_card(_observed(), _fmt)
        self.assertEqual(value, "96.3")
        self.assertIn("bounty pago, não é saldo", sub)
        self.assertIn("3 de 4 com ESI", sub)

    def test_partial_is_flagged(self):
        self.assertIn("parcial", wallet_card(_observed(), _fmt)[1])

    def test_complete_has_no_partial_flag(self):
        value, sub = wallet_card(_observed(members=2, available=2, unavailable=0,
                                           complete=True), _fmt)
        self.assertNotIn("parcial", sub)
        self.assertIn("2 de 2 com ESI", sub)

    def test_no_wallet_available_shows_dash(self):
        self.assertEqual(wallet_card(_observed(available=0, wallet_credit=0), _fmt),
                         ("—", "sem dados ESI"))

    def test_no_members_shows_dash(self):
        self.assertEqual(wallet_card({"members": 0, "available": 0}, _fmt),
                         ("—", "sem personagens ESI"))
        self.assertEqual(wallet_card(None, _fmt)[0], "—")


class PeakTest(unittest.TestCase):
    def test_sums_minutes_across_members(self):
        valid = [{"bounty_isk_per_minute": {"a": 10, "b": 5}},
                 {"bounty_isk_per_minute": {"a": 7, "c": 1}}]
        self.assertEqual(peak_per_minute(valid), (17, "minuto"))

    def test_falls_back_to_hourly_history(self):
        valid = [{"hour_isk": {"h1": 40}}, {"hour_isk": {"h1": 2, "h2": 9}}]
        self.assertEqual(peak_per_minute(valid), (42, "hora"))

    def test_empty(self):
        self.assertEqual(peak_per_minute([]), (0, "hora"))


class TooltipsTest(unittest.TestCase):
    def setUp(self):
        self.summary = {"eco": {"bounty_gross": 200.0, "payout_tax": 12.0, "ess_withdrawal": 56.0},
                        "kills": 7, "net_per_min": 3.0, "net_peak": 9.0, "peak_unit": "minuto"}

    def test_moved_values_are_reachable(self):
        received = received_tooltip(self.summary, _fmt)
        for text in ("Bounty bruto: 200.0", "Desconto no payout: 12.0", "Eventos de bounty: 7"):
            self.assertIn(text, received)
        rate = rate_tooltip(self.summary, _fmt)
        self.assertIn("ISK por minuto (líquido): 3.0", rate)
        self.assertIn("Maior pico: 9.0 ISK em 1 minuto", rate)
        self.assertIn("56.0", ess_tooltip(self.summary, _fmt, 0.7))
        self.assertIn("70%", ess_tooltip(self.summary, _fmt, 0.7))

    def test_without_data_tooltips_still_explain(self):
        self.assertIn("54%", received_tooltip(None, _fmt))
        self.assertIn("ISK/h líquido", rate_tooltip(None, _fmt))
        self.assertIn("40%", ess_tooltip(None, _fmt, 0.7))


if __name__ == "__main__":
    unittest.main()
