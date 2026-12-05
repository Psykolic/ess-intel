"""ESI finance: real-world 2026-11-10 Wallet sample; no ESI network."""
from decimal import Decimal
import unittest
from evetimer.services.esi_finance import summarize_wallet, format_wallet_report


class WalletFinanceTests(unittest.TestCase):
    def test_actual_character_wallet_credit_not_double_taxed(self):
        rows = [
            {"id": 10, "date": "2026-11-10T04:29:17Z",
             "ref_type": "bounty_prizes", "amount": 14693969.16},
            {"id": 11, "date": "2026-11-10T04:09:17Z",
             "ref_type": "bounty_prizes", "amount": 9907869.24},
            {"id": 12, "date": "2026-11-09T22:11:14Z",
             "ref_type": "ess_escrow_transfer", "amount": 6176494.44},
        ]
        result = summarize_wallet(rows + [rows[0]])
        self.assertEqual(result["payout_count"], 2)
        self.assertEqual(result["wallet_credit"], Decimal("24601838.40"))
        self.assertEqual(result["tax_count"], 0)
        report = format_wallet_report(result, "Alexa Rocker")
        self.assertIn("14,693,969.16 ISK", report)
        self.assertIn("04:29:17", report)
        self.assertIn("não há lançamento separado", report)
        self.assertIn("ESS ESCROW TRANSFER", report)

    def test_report_uses_payout_confirmado_label(self):
        rows = [
            {"id": 1, "date": "2026-11-10T04:29:17Z",
             "ref_type": "bounty_prizes", "amount": 100},
        ]
        report = format_wallet_report(summarize_wallet(rows), "Test")
        self.assertIn("Payout confirmado (ESI)", report)
        self.assertNotIn("Crédito líquido", report)

    def test_tax_journal_line_is_not_double_subtracted(self):
        rows = [
            {"id": 1, "date": "2026-11-10T04:29:17Z",
             "ref_type": "bounty_prizes", "amount": 14693969.16},
            {"id": 2, "date": "2026-11-10T04:29:17Z",
             "ref_type": "bounty_prize_corporation_tax", "amount": -1632663},
        ]
        summary = summarize_wallet(rows)
        self.assertEqual(summary["wallet_credit"], Decimal("14693969.16"))
        self.assertEqual(summary["tax_entries"], Decimal("-1632663"))
        report = format_wallet_report(summary, "Test")
        self.assertIn("NÃO são descontadas novamente", report)

    def test_invalid_rows_and_empty_data(self):
        rows = [
            {"id": 1, "date": "bad date", "ref_type": "bounty_prizes", "amount": 100},
            {"id": 2, "date": "2026-11-10T04:29:17Z", "ref_type": "bounty_prizes", "amount": "NaN"},
            {"id": 3, "date": "2026-11-10T04:09:17Z", "ref_type": "insurance", "amount": 300},
        ]
        result = summarize_wallet(rows)
        self.assertFalse(result["verified"])
        self.assertEqual(result["wallet_credit"], Decimal("0"))
        self.assertIn("Nenhum bounty_prizes", format_wallet_report(result, "Test"))


if __name__ == "__main__":
    unittest.main()
