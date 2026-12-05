"""Tests for evetimer.services.analytics.dados_parados."""

import unittest
from datetime import datetime, timedelta, timezone

from evetimer.services.analytics import dados_parados


class TestDadosParados(unittest.TestCase):
    def teste_evento_recente_nao_parado(self):
        agora = datetime.now(timezone.utc)
        ultimo = agora - timedelta(minutes=5)
        resultado = dados_parados(agora, ultimo, limite_min=20)
        self.assertFalse(resultado["parado"])
        self.assertEqual(resultado["minutos"], 5)
        self.assertEqual(resultado["mensagem"], "Dados atualizados há 5 min.")

    def teste_evento_antigo_parado(self):
        agora = datetime.now(timezone.utc)
        ultimo = agora - timedelta(minutes=45)
        resultado = dados_parados(agora, ultimo, limite_min=20)
        self.assertTrue(resultado["parado"])
        self.assertEqual(resultado["minutos"], 45)
        self.assertEqual(resultado["mensagem"], "Sem eventos há 45 min.")

    def teste_sem_dados_ultimo_evento_none(self):
        agora = datetime.now(timezone.utc)
        resultado = dados_parados(agora, None, limite_min=20)
        self.assertFalse(resultado["parado"])
        self.assertIsNone(resultado["minutos"])
        self.assertEqual(resultado["mensagem"], "Sem dados ainda.")

    def teste_evento_no_futuro_minutos_zero_nao_parado(self):
        agora = datetime.now(timezone.utc)
        futuro = agora + timedelta(minutes=10)
        resultado = dados_parados(agora, futuro, limite_min=20)
        self.assertFalse(resultado["parado"])
        self.assertEqual(resultado["minutos"], 0)
        self.assertEqual(resultado["mensagem"], "Dados atualizados há 0 min.")


if __name__ == "__main__":
    unittest.main()