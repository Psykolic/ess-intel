"""Testes para a função cycle_report do módulo report."""

import unittest
from evetimer.services.report import cycle_report


class TestCycleReport(unittest.TestCase):
    def test_dois_personagens(self):
        """Dois personagens com valores conhecidos → string exata esperada."""
        stats = [
            {
                'name': 'Aurora',
                'isk_per_hour': 1500000,
                'cycle_count': 5,
                'total_isk': 10_000_000,
                'biggest_bounty': (500_000, 3_600),
                'duration_s': 10000,
            },
            {
                'name': 'Belto',
                'isk_per_hour': 2000000,
                'cycle_count': 3,
                'total_isk': 6_000_000,
                'biggest_bounty': (300_000, 7_200),
                'duration_s': 6200,
            },
        ]
        resultado = cycle_report(stats, window_label="mineracao")
        esperado = (
            "# Relatório ESS — mineracao\n"
            "\n"
            "- Ciclos: 8\n"
            "- ISK líquido: 16.000.000 ISK\n"
            "- Tempo ativo: 4h30m\n"
            "- Melhor ciclo: 500.000 ISK\n"
            "- Personagens: 2\n"
            "\n"
            "| Personagem | ISK/h | Ciclos |\n"
            "| --- | --- | --- |\n"
            "| Belto | 2.000.000 ISK/h | 3 |\n"
            "| Aurora | 1.500.000 ISK/h | 5 |\n"
        )
        self.assertEqual(resultado, esperado)

    def test_lista_vazia(self):
        """Lista vazia → contém 'Sem dados no período.' e não contém '| Personagem |'."""
        resultado = cycle_report([])
        self.assertIn("Sem dados no período.", resultado)
        self.assertNotIn("| Personagem |", resultado)

    def test_biggest_bounty_none_em_todos(self):
        """biggest_bounty=None em todos → linha 'Melhor ciclo' ausente."""
        stats = [
            {
                'name': 'Aurora',
                'isk_per_hour': 1500000,
                'cycle_count': 5,
                'total_isk': 10_000_000,
                'biggest_bounty': None,
            },
            {
                'name': 'Belto',
                'isk_per_hour': 2000000,
                'cycle_count': 3,
                'total_isk': 6_000_000,
                'biggest_bounty': None,
            },
        ]
        resultado = cycle_report(stats)
        self.assertNotIn("Melhor ciclo", resultado)

    def test_nao_altera_dicionarios(self):
        """Função deve ser pura e não alterar os dicionários recebidos."""
        original = [
            {
                'name': 'Aurora',
                'isk_per_hour': 1500000,
                'cycle_count': 5,
                'total_isk': 10_000_000,
                'biggest_bounty': (500_000, 3_600),
            }
        ]
        import copy
        antes = copy.deepcopy(original)
        cycle_report(original)
        self.assertEqual(original, antes)


if __name__ == '__main__':
    unittest.main()