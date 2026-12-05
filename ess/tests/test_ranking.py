"""Testes para a função character_ranking do módulo metrics."""

import unittest
import copy
from evetimer.core.metrics import character_ranking


class TestCharacterRanking(unittest.TestCase):
    def test_tres_personagens_fora_de_ordem(self):
        """Três personagens fora de ordem -> ordem correta e campos certos."""
        stats = [
            {'name': 'Akira', 'cycle_count': 5, 'duration_s': 3600,
             'total_isk': 10_000_000, 'isk_per_hour': 10_000_000},
            {'name': 'Beto', 'cycle_count': 3, 'duration_s': 1800,
             'total_isk': 5_000_000, 'isk_per_hour': 10_000_000},
            {'name': 'Carla', 'cycle_count': 2, 'duration_s': 1200,
             'total_isk': 2_000_000, 'isk_per_hour': 6_000_000},
        ]
        resultado = character_ranking(stats)
        # Beto e Akira empatam em ISK/h; desempate por nome (Akira < Beto)
        self.assertEqual([r['name'] for r in resultado], ['Akira', 'Beto', 'Carla'])
        self.assertEqual(resultado[0]['isk_per_hour'], 10_000_000)
        self.assertEqual(resultado[0]['cycles'], 5)
        self.assertEqual(resultado[0]['uptime_s'], 3600)
        self.assertEqual(resultado[0]['total_isk'], 10_000_000)
        self.assertEqual(resultado[1]['isk_per_hour'], 10_000_000)
        self.assertEqual(resultado[2]['isk_per_hour'], 6_000_000)

    def test_personagem_com_error_e_nome_vazio_entram_de_fora(self):
        """Personagem com error e nome vazio ficam de fora."""
        stats = [
            {'name': 'Dana', 'cycle_count': 1, 'duration_s': 600,
             'total_isk': 1_000_000, 'isk_per_hour': 6_000_000, 'error': 'timeout'},
            {'name': '', 'cycle_count': 2, 'duration_s': 1200,
             'total_isk': 2_000_000, 'isk_per_hour': 6_000_000},
            {'name': 'Eli', 'cycle_count': 4, 'duration_s': 2400,
             'total_isk': 4_000_000, 'isk_per_hour': 6_000_000},
        ]
        resultado = character_ranking(stats)
        self.assertEqual([r['name'] for r in resultado], ['Eli'])
        # Apenas Eli permanece (Dana tem error, nome vazio é filtrado)

    def test_lista_vazia(self):
        """Lista vazia -> []."""
        self.assertEqual(character_ranking([]), [])

    def test_empate_em_isk_h_desempate_por_nome(self):
        """Empate em ISK/h -> desempate por nome."""
        stats = [
            {'name': 'Zed', 'cycle_count': 1, 'duration_s': 600,
             'total_isk': 1_000_000, 'isk_per_hour': 6_000_000},
            {'name': 'Alice', 'cycle_count': 1, 'duration_s': 600,
             'total_isk': 1_000_000, 'isk_per_hour': 6_000_000},
            {'name': 'Marco', 'cycle_count': 1, 'duration_s': 600,
             'total_isk': 1_000_000, 'isk_per_hour': 6_000_000},
        ]
        resultado = character_ranking(stats)
        nomes = [r['name'] for r in resultado]
        self.assertEqual(nomes, ['Alice', 'Marco', 'Zed'])

    def test_dicionarios_nao_sao_modificados(self):
        """Dicionários de entrada nao sao modificados (comparar copia)."""
        original = [
            {'name': 'Teste', 'cycle_count': 3, 'duration_s': 1800,
             'total_isk': 3_000_000, 'isk_per_hour': 5_000_000},
        ]
        antes = copy.deepcopy(original)
        character_ranking(original)
        self.assertEqual(original, antes)


if __name__ == '__main__':
    unittest.main()