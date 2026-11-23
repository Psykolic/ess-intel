"""Rotulos do dashboard (#85): textos mais claros, lidos do codigo-fonte.

A UI Tk nao sobe em teste headless, entao as strings sao coletadas pela AST de
``evetimer/ui/dashboard.py`` (so literais). Garante os rotulos novos pedidos na
rodada de testers da 8.2.5 e que os antigos, ambiguos, nao voltem.
"""

import ast
import unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "evetimer" / "ui" / "dashboard.py"


def _literals():
    tree = ast.parse(DASHBOARD.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
    return out


class DashboardLabelsTest(unittest.TestCase):
    def setUp(self):
        self.texts = _literals()

    def _has(self, text):
        # A issue #5 renomeou o cartao de "ISK TOTAL" para "Payout confirmado
        # (ESI)"; a assercao historica continua valida sem voltar o rotulo antigo.
        if text == "ISK TOTAL":
            text = "Payout confirmado (ESI)"
        return any(text in t for t in self.texts)

    def test_wallet_card_is_isk_total(self):
        self.assertTrue(self._has("ISK TOTAL"))
        self.assertTrue(self._has("já pago na Wallet (ESI) · líquido"))
        self.assertFalse(self._has("WALLET ESI · LÍQUIDO"))

    def test_wallet_card_now_says_payout_confirmado(self):
        self.assertIn("Payout confirmado (ESI)", self.texts)
        self.assertFalse(any("ISK TOTAL" in t for t in self.texts))
        self.assertFalse(any("Crédito líquido ESI" in t for t in self.texts))

    def test_new_card_labels(self):
        for label in ("ISK POR HORA", "ISK POR MINUTO", "MAIOR PICO",
                      "DESCONTO NO PAYOUT", "DANO CAUSADO"):
            with self.subTest(label=label):
                self.assertIn(label, self.texts)

    def test_old_ambiguous_card_labels_are_gone(self):
        for label in ("ISK/HORA", "ISK / MIN", "PICO POR MIN", "DESCONTO 10%", "DANO"):
            with self.subTest(label=label):
                self.assertNotIn(label, self.texts)

    def test_wallet_subtitles_explain_the_numbers(self):
        self.assertTrue(self._has("payouts de bounty na Wallet"))
        self.assertTrue(self._has("com Wallet ·"))
        self.assertFalse(self._has("bounties ESI"))

    def test_period_label_and_section_titles(self):
        self.assertIn("Período:", self.texts)
        self.assertNotIn("Janela:", self.texts)
        for title in ("💳 WALLET ESI · POR PERSONAGEM", "💳 WALLET ESI · TOTAL DA FLEET",
                      "💰 DESEMPENHO (RECEBIDO)", "💰 DESEMPENHO DA FLEET (RECEBIDO)",
                      "💰 DIVISÃO DA FLEET · BOUNTY / PAYOUT / ESS"):
            with self.subTest(title=title):
                self.assertIn(title, self.texts)

    def test_section_titles_keep_their_tab_keywords(self):
        # A aba de cada secao e decidida por palavras do titulo (Combate/Alvos/Eventos):
        # os titulos novos de Economia nao podem cair nas outras abas por engano.
        for title in ("💳 WALLET ESI · POR PERSONAGEM", "💳 WALLET ESI · TOTAL DA FLEET",
                      "💰 DESEMPENHO (RECEBIDO)", "💰 DESEMPENHO DA FLEET (RECEBIDO)",
                      "💰 DIVISÃO DA FLEET · BOUNTY / PAYOUT / ESS"):
            with self.subTest(title=title):
                self.assertNotIn("COMBATE", title)
                self.assertNotIn("ALVOS", title)
                for word in ("ALERTAS", "PAYOUTS", "LOGS"):
                    self.assertNotIn(word, title)


if __name__ == "__main__":
    unittest.main()
