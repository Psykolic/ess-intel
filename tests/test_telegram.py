"""Telegram notification tests for evetimer alerts."""

import urllib.error
import unittest
from unittest import mock

from evetimer.services.alerts import notify_telegram


class TestNotifyTelegram(unittest.TestCase):

    def test_sem_token_chat(self):
        """Sem token nem chat configurado -> False e nenhuma chamada."""
        with mock.patch("evetimer.services.alerts.urllib.request.urlopen") as m:
            m.side_effect = Exception("blocked")
            result = notify_telegram("olá")
            self.assertFalse(result)
            # urlopen deve ter sido chamado (pela lógica, mas como token/chat são None
            # e _load_config não tem as chaves, retorna False antes da chamada)
            # Neste caso o código retorna False antes de tentar urlopen,
            # então urlopen nunca é chamado.
            # Para garantir, verificamos que urlopen não foi chamado:
            m.assert_not_called()

    def test_com_token_chat(self):
        """Com token/chat -> True, request tem URL e corpo corretos."""
        with mock.patch("evetimer.services.alerts.urllib.request.urlopen") as m:
            m.return_value = mock.MagicMock()
            result = notify_telegram("mensagem de teste", token="12345:ABC", chat_id="987654321")
            self.assertTrue(result)
            # Verifica URL da requisicao
            call_obj = m.call_args[0][0]
            self.assertIn("bot12345:ABC/sendMessage", call_obj.get_full_url())
            # Verifica corpo embedido no Request
            data = call_obj.data
            self.assertIn(b"chat_id=987654321", data)
            # text pode ter espaco codificado como + ou %20
            self.assertTrue(b"text=mensagem" in data or b"text=mensagem%20de%20teste" in data or b"text=mensagem+de+teste" in data)

    def test_urlopen_levanta_excecao(self):
        """urlopen levantando excecao -> False."""
        with mock.patch("evetimer.services.alerts.urllib.request.urlopen") as m:
            m.side_effect = urllib.error.HTTPError(
                url="http://example.com", code=500, msg="Internal Error", hdrs={}, fp=None
            )
            result = notify_telegram("texto", token="12345:ABC", chat_id="987654321")
            self.assertFalse(result)

    def test_texto_vazio(self):
        """Texto vazio -> False sem chamada."""
        with mock.patch("evetimer.services.alerts.urllib.request.urlopen") as m:
            result = notify_telegram("", token="12345:ABC", chat_id="987654321")
            self.assertFalse(result)
            m.assert_not_called()


if __name__ == "__main__":
    unittest.main()