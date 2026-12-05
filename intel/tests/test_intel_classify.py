"""Classificador: pergunta > clear > avistamento; direção por seta."""

from __future__ import annotations

import unittest

from eve_intel.intel.classifier import (
    CLEAR_WORDS,
    classify_line,
    find_direction_pair,
    line_has_clear,
    line_is_question,
)
from eve_intel.intel.models import CLEAR, QUESTION, SIGHTING


class LineClassTest(unittest.TestCase):
    def test_sighting_default(self) -> None:
        self.assertEqual(classify_line("jzv-f4 +3 neuts"), SIGHTING)

    def test_question_wins_over_clear(self) -> None:
        # "JZV-F4 clear?" é pergunta: mantém o estado
        self.assertEqual(classify_line("jzv-f4 clear?"), QUESTION)
        self.assertTrue(line_is_question("jzv-f4 clear?"))

    def test_question_without_clear_word(self) -> None:
        self.assertEqual(classify_line("jzv-f4?"), QUESTION)
        self.assertEqual(classify_line("jzv-f4 +3?"), QUESTION)

    def test_clear_variants(self) -> None:
        for text in ("jzv-f4 clear", "jzv-f4 clr", "jzv-f4 clean"):
            self.assertEqual(classify_line(text), CLEAR, text)
            self.assertTrue(line_has_clear(text), text)

    def test_clear_words_are_whole_words(self) -> None:
        self.assertFalse(line_has_clear("jzv-f4 cleared ontem"))
        self.assertFalse(line_has_clear("jzv-f4 clrs"))

    def test_question_requires_final_mark(self) -> None:
        self.assertFalse(line_is_question("jzv-f4? nao sei"))
        self.assertTrue(line_is_question("jzv-f4 ?"))


class DirectionPairTest(unittest.TestCase):
    def test_both_neighbors_are_tokens(self) -> None:
        words = ["jzv-f4", "->", "i60-9q"]
        token_indexes = {0, 2}
        self.assertEqual(find_direction_pair(words, token_indexes), (0, 2))

    def test_arrow_without_token_neighbors(self) -> None:
        words = ["indo", "->", "jita"]
        self.assertIsNone(find_direction_pair(words, set()))

    def test_arrow_at_edge_has_no_pair(self) -> None:
        words = ["->", "jzv-f4"]
        self.assertIsNone(find_direction_pair(words, {1}))

    def test_first_pair_wins(self) -> None:
        words = ["a-b", "->", "c-d", "->", "e-f"]
        token_indexes = {0, 2, 4}
        self.assertEqual(find_direction_pair(words, token_indexes), (0, 2))

    def test_no_arrow(self) -> None:
        self.assertIsNone(find_direction_pair(["jzv-f4", "+3"], {0}))

    def test_clear_words_set_contents(self) -> None:
        self.assertEqual(CLEAR_WORDS, frozenset({"clear", "clr", "clean"}))


if __name__ == "__main__":
    unittest.main()
