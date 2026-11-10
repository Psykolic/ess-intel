"""Behavioral financial reconciliations with no external API or Tk root."""
import unittest
from evetimer.services.esi_finance import (
    summarize_wallet, group_payouts_by_minute, format_wallet_report,
)


class WalletFinanceTests(unittest.TestCase):
    def test_wallet_bounty_tax_and_ess_are_separate(self):
        rows = [
            {"id": 10, "date": "2026-11-10T04:29:00Z",
             "ref_type": "bounty_prizes", "amount": 16326632},
            {"id": 11, "date": "2026-11-10T04:29:00Z",
             "ref_type": "bounty_prize_corporation_tax", "amount": -1632663},
            {"id": 12, "date": "2026-11-10T04:30:00Z",
             "ref_type": "ess_escrow_transfer", "amount": 100000},
            {"id": 13, "date": "2026-11-10T04:31:00Z",
             "ref_type": "insurance", "amount": 123456},
        ]
        result = summarize_wallet(rows + [rows[0]])  # repeated page row
        self.assertEqual(result["payout_gross"], 16326632)
        self.assertEqual(result["corporation_tax"], -1632663)
        self.assertEqual(result["payout_net"], 14693969)
        self.assertEqual(result["payout_count"], 1)
        self.assertEqual(result["ess_count"], 1)
        self.assertEqual(group_payouts_by_minute(result)[0]["net"], 14693969)
        report = format_wallet_report(result, "Alexa Rocker")
        self.assertIn("14,693,969 ISK", report)
        self.assertIn("ESS ESCROW TRANSFER", report)
        self.assertIn("NÃO alteram o timer", report)

    def test_invalid_wallet_rows_are_ignored(self):
        rows = [{"id": 1, "date": "not-a-date", "ref_type": "bounty_prizes", "amount": 400},
                {"id": 2, "date": "2026-11-10T04:10:00Z",
                 "ref_type": "bounty_prizes", "amount": "NaN"},
                {"id": 3, "date": "2026-11-10T04:09:00+00:00",
                 "ref_type": "bounty_prizes", "amount": 20}]
        summary = summarize_wallet(rows)
        self.assertEqual(summary["payout_gross"], 20)
        self.assertEqual(summary["payout_count"], 1)

    def test_empty_wallet_does_not_create_fake_payouts(self):
        result = summarize_wallet([])
        self.assertFalse(result["verified"])
        self.assertEqual(result["payout_net"], 0)
        self.assertIn("Nenhum pagamento", format_wallet_report(result, "Test"))


if __name__ == "__main__":
    unittest.main()
