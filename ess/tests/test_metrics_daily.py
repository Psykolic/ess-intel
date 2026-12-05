"""Testes para a função daily_summary do módulo metrics."""

import unittest
from datetime import datetime
from evetimer.core.metrics import daily_summary


class TestDailySummary(unittest.TestCase):
    def test_lista_vazia(self):
        """Lista vazia deve retornar 'Hoje: sem ciclos'."""
        self.assertEqual(daily_summary([]), "Hoje: sem ciclos")

    def test_dois_personagens(self):
        """Dois personagens com ciclos, ISK e durações conhecidas, um biggest_bounty=None."""
        agora = datetime(2026, 11, 10, 1, 0, 0)
        stats = [
            {
                'cycle_count': 3,
                'total_isk': 1_000_000,
                'biggest_bounty': (500_000, 3_600),
                'duration_s': 3600,
            },
            {
                'cycle_count': 2,
                'total_isk': 2_000_000,
                'biggest_bounty': None,
                'duration_s': 1800,
            },
        ]
        resultado = daily_summary(stats)
        esperado = "Hoje: 5 ciclos · 3.000.000 ISK líquido · melhor ciclo 500.000 · 1h30m ativo"
        self.assertEqual(resultado, esperado)

    def test_todos_bounty_none(self):
        """Todos biggest_bounty=None devem conter 'melhor ciclo —'."""
        stats = [
            {
                'cycle_count': 3,
                'total_isk': 1_000_000,
                'biggest_bounty': None,
                'duration_s': 3600,
            },
            {
                'cycle_count': 2,
                'total_isk': 2_000_000,
                'biggest_bounty': None,
                'duration_s': 1800,
            },
        ]
        resultado = daily_summary(stats)
        self.assertIn("melhor ciclo —", resultado)

    def test_nao_altera_dicionarios(self):
        """Função deve ser pura e não alterar os dicionários recebidos."""
        original = [
            {
                'cycle_count': 3,
                'total_isk': 1_000_000,
                'biggest_bounty': None,
                'duration_s': 3600,
            }
        ]
        # Fazer uma cópia para comparar depois
        import copy
        antes = copy.deepcopy(original)
        daily_summary(original)
        self.assertEqual(original, antes)


if __name__ == '__main__':
    unittest.main()