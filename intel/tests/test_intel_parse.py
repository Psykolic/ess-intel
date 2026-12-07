"""Parser das linhas de chat: formato, normalização, tokens e direção."""

from __future__ import annotations

import unittest

from eve_intel.intel.models import DIRECTION
from eve_intel.intel.parser import (
    extract_draft_mentions,
    find_tokens,
    is_token_shape,
    normalize_text,
    parse_chat_line,
    parse_quantity,
)
from eve_intel.intel.vocabulary import Vocabulary


def message(body: str):
    line = f"[ 2026.11.26 13:02:00 ] Killer > {body}"
    return parse_chat_line(line)


class ParseChatLineTest(unittest.TestCase):
    def test_standard_line(self) -> None:
        parsed = message("JZV-F4 +3 neuts")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.author, "Killer")
        self.assertEqual(parsed.text, "JZV-F4 +3 neuts")
        self.assertEqual(parsed.eve_time_raw, "2026.11.26 13:02:00")
        self.assertIsNotNone(parsed.eve_time)
        self.assertEqual(parsed.eve_time.year, 2026)
        self.assertEqual(parsed.eve_time.month, 11)
        self.assertEqual(parsed.eve_time.day, 26)
        self.assertEqual(parsed.eve_time.hour, 13)

    def test_line_without_author_separator_is_not_chat(self) -> None:
        # canal notify do cliente: sem " > " → não é chat de jogador
        parsed = parse_chat_line("[ 2026.11.18 13:23:32 ] (notify) Following Psykolic in warp")
        self.assertIsNone(parsed)

    def test_header_line_is_not_chat(self) -> None:
        parsed = parse_chat_line("\tChannel ID:      'intel.neo'")
        self.assertIsNone(parsed)

    def test_empty_author_is_not_chat(self) -> None:
        self.assertIsNone(parse_chat_line("[ 2026.11.26 13:02:00 ] > text"))

    def test_unrecognizable_time_keeps_raw(self) -> None:
        parsed = parse_chat_line("[ 26/11/2026 13:02 ] Killer > JZV-F4 +3")
        self.assertIsNotNone(parsed)
        self.assertIsNone(parsed.eve_time)
        self.assertEqual(parsed.eve_time_raw, "26/11/2026 13:02")

    def test_author_with_spaces_and_case_preserved(self) -> None:
        parsed = parse_chat_line("[ 2026.11.26 13:02:00 ] Dari Ordadre > JZV-F4 +3")
        self.assertEqual(parsed.author, "Dari Ordadre")


class NormalizeTextTest(unittest.TestCase):
    def test_lowercase_and_collapse_spaces(self) -> None:
        self.assertEqual(normalize_text("  JZV-F4   +3  Neuts "), "jzv-f4 +3 neuts")

    def test_numbers_and_question_preserved(self) -> None:
        self.assertEqual(normalize_text("JZV-F4 +3?"), "jzv-f4 +3?")

    def test_arrow_variants_normalized(self) -> None:
        self.assertEqual(normalize_text("JZV-F4 → I60-9Q"), "jzv-f4 -> i60-9q")
        self.assertEqual(normalize_text("JZV-F4 => I60-9Q"), "jzv-f4 -> i60-9q")
        self.assertEqual(normalize_text("JZV-F4->I60-9Q"), "jzv-f4 -> i60-9q")

    def test_direction_representation_survives(self) -> None:
        self.assertIn("->", normalize_text("A -> B"))

    def test_tabs_and_newlines_collapsed(self) -> None:
        self.assertEqual(normalize_text("a\t\nb   c"), "a b c")


class TokenShapeTest(unittest.TestCase):
    def test_eve_system_shape(self) -> None:
        self.assertTrue(is_token_shape("jzv-f4"))
        self.assertTrue(is_token_shape("7rm-n0"))
        self.assertTrue(is_token_shape("b-r5vr6"))
        self.assertTrue(is_token_shape("abcdefgh1-12345678"))

    def test_non_tokens(self) -> None:
        self.assertFalse(is_token_shape("f4"))        # abreviação: só via vocabulário
        self.assertFalse(is_token_shape("hello"))     # sem dash
        self.assertFalse(is_token_shape("-f4"))       # lado vazio
        self.assertFalse(is_token_shape("f4-"))
        self.assertFalse(is_token_shape("a-"))
        self.assertFalse(is_token_shape("+3"))
        self.assertFalse(is_token_shape("não-é"))


class FindTokensTest(unittest.TestCase):
    def test_dashed_tokens_found(self) -> None:
        parsed = message("JZV-F4 +3 e 7RM-N0 clean")
        tokens = [word for _, word in find_tokens(parsed)]
        self.assertEqual(tokens, ["jzv-f4", "7rm-n0"])

    def test_vocabulary_words_found(self) -> None:
        vocab = Vocabulary.from_dict({"systems": {"f4": "JZV-F4"}})
        parsed = message("F4 clean")
        tokens = [word for _, word in find_tokens(parsed, vocab)]
        self.assertEqual(tokens, ["f4"])

    def test_vocabulary_word_case_insensitive(self) -> None:
        vocab = Vocabulary.from_dict({"systems": {"f4": "JZV-F4"}})
        parsed = message("f4 clean")
        tokens = [word for _, word in find_tokens(parsed, vocab)]
        self.assertEqual(tokens, ["f4"])

    def test_arrow_word_is_not_a_token(self) -> None:
        parsed = message("JZV-F4 -> I60-9Q")
        indexes = {index for index, _ in find_tokens(parsed)}
        words = parsed.normalized_text.split()
        arrow_index = words.index("->")
        self.assertNotIn(arrow_index, indexes)


class DraftMentionsTest(unittest.TestCase):
    def test_sighting_with_quantity(self) -> None:
        drafts = extract_draft_mentions(message("JZV-F4 +3 neuts"))
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.system_token, "jzv-f4")
        self.assertEqual(draft.mention_class, "sighting")
        self.assertEqual(draft.quantity, 3)
        self.assertEqual(draft.direction_from, None)

    def test_negative_quantity_preserved(self) -> None:
        draft = extract_draft_mentions(message("JZV-F4 -2"))[0]
        self.assertEqual(draft.quantity, -2)

    def test_quantity_excludes_token_digits(self) -> None:
        # "4" de F4 não pode virar quantidade
        draft = extract_draft_mentions(message("F4-2X +1"))[0]
        self.assertEqual(draft.quantity, 1)

    def test_no_quantity(self) -> None:
        draft = extract_draft_mentions(message("JZV-F4 neuts"))[0]
        self.assertIsNone(draft.quantity)

    def test_clear_line(self) -> None:
        draft = extract_draft_mentions(message("JZV-F4 clr"))[0]
        self.assertEqual(draft.mention_class, "clear")

    def test_question_line(self) -> None:
        draft = extract_draft_mentions(message("JZV-F4 clear?"))[0]
        self.assertEqual(draft.mention_class, "question")

    def test_direction_pair(self) -> None:
        drafts = extract_draft_mentions(message("JZV-F4 -> I60-9Q"))
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.mention_class, DIRECTION)
        self.assertEqual(draft.direction_from, "jzv-f4")
        self.assertEqual(draft.direction_to, "i60-9q")

    def test_direction_with_extra_token(self) -> None:
        drafts = extract_draft_mentions(message("JZV-F4 -> I60-9Q e B-R5 staging"))
        by_token = {d.system_token: d for d in drafts}
        self.assertEqual(by_token["jzv-f4"].mention_class, DIRECTION)
        self.assertEqual(by_token["b-r5"].mention_class, "sighting")

    def test_arrow_between_words_is_not_direction(self) -> None:
        # seta sem tokens dos dois lados não cria direção
        drafts = extract_draft_mentions(message("indo -> jita agora"))
        self.assertEqual(drafts, [])

    def test_same_token_twice_is_one_mention(self) -> None:
        drafts = extract_draft_mentions(message("JZV-F4 +3 JZV-F4 clr"))
        self.assertEqual(len(drafts), 1)

    def test_snippet_contains_token_and_context(self) -> None:
        draft = extract_draft_mentions(message("vi 3 neuts em JZV-F4 ontem a tarde"))[0]
        self.assertIn("jzv-f4", draft.snippet)
        self.assertIn("3", draft.snippet)

    def test_line_without_tokens_has_no_drafts(self) -> None:
        self.assertEqual(extract_draft_mentions(message("hello everyone")), [])


class MarkedSystemTest(unittest.TestCase):
    """Convenção do canal: sistema marcado com `*` (e pontuação colada)."""

    def test_asterisk_sighting_with_pilot_name(self) -> None:
        drafts = extract_draft_mentions(message("OE-4HB* Nazgylka"))
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].system_token, "oe-4hb")
        self.assertEqual(drafts[0].mention_class, "sighting")

    def test_asterisk_clear(self) -> None:
        drafts = extract_draft_mentions(message("OE-4HB* clr"))
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].system_token, "oe-4hb")
        self.assertEqual(drafts[0].mention_class, "clear")

    def test_asterisk_system_with_pilots_and_ships(self) -> None:
        drafts = extract_draft_mentions(message("A1RR-M* 2 huginn, 1 lachesis"))
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].system_token, "a1rr-m")
        self.assertEqual(drafts[0].mention_class, "sighting")

    def test_quantity_after_asterisk_is_kept(self) -> None:
        # `9+` continua virando quantidade 9, não o `+` do marcador
        draft = extract_draft_mentions(message("30-D5G* 9+ hostiles"))[0]
        self.assertEqual(draft.system_token, "30-d5g")
        self.assertEqual(draft.quantity, 9)

    def test_double_asterisk(self) -> None:
        draft = extract_draft_mentions(message("OE-4HB** clr"))[0]
        self.assertEqual(draft.system_token, "oe-4hb")
        self.assertEqual(draft.mention_class, "clear")

    def test_punctuation_glued_to_token(self) -> None:
        for body in ("OE-4HB, 3 neuts", "OE-4HB! 3 neuts",
                     "'OE-4HB' 3 neuts", "(OE-4HB) 3 neuts"):
            with self.subTest(body=body):
                draft = extract_draft_mentions(message(body))[0]
                self.assertEqual(draft.system_token, "oe-4hb")

    def test_direction_with_marked_systems(self) -> None:
        drafts = extract_draft_mentions(message("OE-4HB* -> H-PA29*"))
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.mention_class, DIRECTION)
        self.assertEqual(draft.direction_from, "oe-4hb")
        self.assertEqual(draft.direction_to, "h-pa29")

class ParseQuantityTest(unittest.TestCase):
    def test_signed_numbers(self) -> None:
        self.assertEqual(parse_quantity("+3"), (3, "+"))
        self.assertEqual(parse_quantity("-2"), (-2, "-"))

    def test_non_numbers(self) -> None:
        self.assertIsNone(parse_quantity("3"))
        self.assertIsNone(parse_quantity("+abc"))
        self.assertIsNone(parse_quantity("+3x"))


if __name__ == "__main__":
    unittest.main()
