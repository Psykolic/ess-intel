"""Painel Detalhes (#85 parte 4): abas, aviso de log e estrutura da tela."""

import ast
import pathlib
import unittest

from evetimer.ui.dashboard_text import DETAIL_TABS, detail_tab_for, missing_logs_notice

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TabsTest(unittest.TestCase):
    def test_tab_order(self):
        self.assertEqual(DETAIL_TABS, ("Economia", "Wallet ESI", "Combate"))

    def test_sections_go_to_the_right_tab(self):
        cases = {
            "💰 ECONOMIA DA FLEET": "Economia",
            "💰 ECONOMIA": "Economia",
            "👥 POR PERSONAGEM": "Economia",
            "📈 ATIVIDADE": "Economia",
            "💳 WALLET ESI · TOTAL DA FLEET": "Wallet ESI",
            "💳 WALLET ESI · POR PERSONAGEM": "Wallet ESI",
            "⚖ RECEBIDO (54%) × PAGO (WALLET)": "Wallet ESI",
            "👥 STATUS DOS PERSONAGENS ESI": "Wallet ESI",
            "⚔ COMBATE": "Combate",
            "⚔ COMBATE CONSOLIDADO": "Combate",
            "🎯 TOP 5 ALVOS": "Combate",
            "🗂 DADOS DOS LOGS": "Combate",
            "⚠ ALERTAS E EVENTOS": "Combate",
            "🧾 HISTÓRICO DE PAYOUTS": "Combate",
            "⚠ LOGS NÃO ENCONTRADOS": "Combate",
        }
        for title, tab in cases.items():
            with self.subTest(title=title):
                self.assertEqual(detail_tab_for(title), tab)
                self.assertIn(tab, DETAIL_TABS)


class NoticeTest(unittest.TestCase):
    def test_empty_when_nothing_missing(self):
        self.assertEqual(missing_logs_notice([]), "")
        self.assertEqual(missing_logs_notice([None, ""]), "")

    def test_names_and_link_to_events(self):
        text = missing_logs_notice(["Alfa", "Beta", "Gama"])
        self.assertIn("Alfa, Beta +1", text)
        self.assertIn("Combate", text)


class ScreenStructureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = (ROOT / "evetimer/ui/dashboard.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.src)
        cls.texts = [n.value for n in ast.walk(cls.tree)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)]

    def test_details_button_and_collapsed_by_default(self):
        self.assertIn("Detalhes ▸", self.texts)
        self.assertIn("paned.forget(detail_frame)", self.src)
        self.assertIn("def toggle_details(", self.src)

    def test_notebook_uses_the_three_tabs(self):
        self.assertIn("for tab_name in DETAIL_TABS", self.src)

    def test_old_duplicate_sections_are_gone(self):
        for title in ("💰 DESEMPENHO (RECEBIDO)", "💰 DESEMPENHO DA FLEET (RECEBIDO)",
                      "👥 PRODUÇÃO POR PERSONAGEM", "RANKING POR PERSONAGEM",
                      "💰 DIVISÃO BOUNTY / PAYOUT / ESS",
                      "💰 DIVISÃO DA FLEET · BOUNTY / PAYOUT / ESS"):
            with self.subTest(title=title):
                self.assertNotIn(title, self.texts)

    def test_economy_is_a_waterfall_and_keeps_every_metric(self):
        for label in ("Bounty bruto · 100%", "− ESS · 40%", "= Payout bruto · 60%",
                      "− Desconto · 10% do payout", "= RECEBIDO LÍQUIDO · 54%", "Saque do ESS",
                      "Recebido por hora", "Eventos bounty", "Recebido/h", "Recebido/min",
                      "Maior bounty (bruto)"):
            with self.subTest(label=label):
                self.assertTrue(any(label in t for t in self.texts))

    def test_log_notice_opens_combat_tab(self):
        self.assertIn('toggle_details(show=True, tab="Combate")', self.src)


if __name__ == "__main__":
    unittest.main()
