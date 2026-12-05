"""Tests for evetimer config theme."""
import unittest

from evetimer.config.theme import TEMA, TEMA_CLARO, tema


class TestTheme(unittest.TestCase):
    def test_chaves_iguais(self):
        self.assertEqual(set(TEMA), set(TEMA_CLARO))

    def test_tema_claro(self):
        self.assertIs(tema("claro"), TEMA_CLARO)

    def test_tema_escuro(self):
        self.assertIs(tema("escuro"), TEMA)

    def test_tema_none(self):
        self.assertIs(tema(None), TEMA)

    def test_tema_invalido(self):
        self.assertIs(tema("x"), TEMA)

    def test_cores_tkinter(self):
        for dicionario in (TEMA, TEMA_CLARO):
            for valor in dicionario.values():
                self.assertIsInstance(valor, str)
                self.assertTrue(valor.startswith("#"))


if __name__ == "__main__":
    unittest.main()