"""Vocabulário: carga tolerante, roundtrip e resolução contra o SDE."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from eve_intel.intel.vocabulary import SystemResolver, Vocabulary


class VocabularyLoadTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_defaults_are_empty(self) -> None:
        vocab = Vocabulary.defaults()
        self.assertEqual(dict(vocab.systems), {})
        self.assertEqual(dict(vocab.aliases), {})

    def test_missing_file_gives_defaults(self) -> None:
        vocab = Vocabulary.load(self.base / "nao-existe.yaml")
        self.assertEqual(dict(vocab.systems), {})

    def test_load_valid_yaml(self) -> None:
        path = self.base / "vocabulary.yaml"
        path.write_text(
            yaml.safe_dump({"systems": {"f4": "JZV-F4"}, "aliases": {"red": "hostil"}}),
            encoding="utf-8",
        )
        vocab = Vocabulary.load(path)
        self.assertEqual(vocab.systems["f4"], "JZV-F4")
        self.assertEqual(vocab.aliases["red"], "hostil")

    def test_corrupt_yaml_gives_defaults(self) -> None:
        path = self.base / "vocabulary.yaml"
        path.write_text("systems: [\n  quebrado", encoding="utf-8")
        vocab = Vocabulary.load(path)
        self.assertEqual(dict(vocab.systems), {})

    def test_non_map_yaml_gives_defaults(self) -> None:
        path = self.base / "vocabulary.yaml"
        path.write_text("- a\n- b\n", encoding="utf-8")
        vocab = Vocabulary.load(path)
        self.assertEqual(dict(vocab.systems), {})

    def test_from_dict_ignores_garbage(self) -> None:
        vocab = Vocabulary.from_dict(
            {"systems": {"f4": "JZV-F4", 42: "x", "bad": None}, "aliases": "nada"}
        )
        self.assertEqual(vocab.systems, {"f4": "JZV-F4"})
        self.assertEqual(vocab.aliases, {})

    def test_from_dict_none(self) -> None:
        self.assertEqual(Vocabulary.from_dict(None).systems, {})

    def test_save_roundtrip(self) -> None:
        path = self.base / "sub" / "vocabulary.yaml"
        vocab = Vocabulary.from_dict({"systems": {"f4": "JZV-F4"}, "aliases": {}})
        vocab.save(path)
        loaded = Vocabulary.load(path)
        self.assertEqual(loaded.systems["f4"], "JZV-F4")

    def test_load_or_seed_migrates_prefs_once(self) -> None:
        path = self.base / "vocabulary.yaml"
        seed = {"systems": {"f4": "JZV-F4"}, "aliases": {}}
        first = Vocabulary.load_or_seed(path, seed=seed)
        self.assertTrue(path.exists())
        self.assertEqual(first.systems["f4"], "JZV-F4")

        # segunda carga vem do arquivo, não do seed
        path.write_text("systems: {jzv: JZV-F4}\n", encoding="utf-8")
        second = Vocabulary.load_or_seed(path, seed=seed)
        self.assertEqual(second.systems["jzv"], "JZV-F4")

    def test_load_or_seed_without_seed_writes_nothing(self) -> None:
        path = self.base / "vocabulary.yaml"
        Vocabulary.load_or_seed(path)
        self.assertFalse(path.exists())


class CanonicalTokenTest(unittest.TestCase):
    def setUp(self) -> None:
        self.vocab = Vocabulary.from_dict(
            {"systems": {"f4": "JZV-F4", "jzv": "JZV-F4"}, "aliases": {"red": "hostil"}}
        )

    def test_known_token_maps_to_canonical(self) -> None:
        self.assertEqual(self.vocab.canonical_token("F4"), "JZV-F4")
        self.assertEqual(self.vocab.canonical_token("jzv"), "JZV-F4")

    def test_unknown_token_passes_through(self) -> None:
        self.assertEqual(self.vocab.canonical_token("7rm-n0"), "7rm-n0")

    def test_canonical_word(self) -> None:
        self.assertEqual(self.vocab.canonical_word("RED"), "hostil")
        self.assertEqual(self.vocab.canonical_word("neut"), "neut")


class SystemResolverTest(unittest.TestCase):
    def setUp(self) -> None:
        self.names = {"JZV-F4": 9001, "JZV-F5": 9002, "I60-9Q": 9003}

    def test_not_ready_without_systems(self) -> None:
        resolver = SystemResolver({})
        self.assertFalse(resolver.is_ready)

    def test_exact_name_case_insensitive(self) -> None:
        resolver = SystemResolver(self.names)
        resolution = resolver.resolve("jzv-f4")
        self.assertEqual(resolution.system_id, 9001)
        self.assertEqual(resolution.system_name, "JZV-F4")
        self.assertFalse(resolution.ambiguous)
        self.assertFalse(resolution.unresolved)

    def test_unique_prefix_resolves(self) -> None:
        resolver = SystemResolver(self.names)
        resolution = resolver.resolve("i60")
        self.assertEqual(resolution.system_id, 9003)

    def test_ambiguous_prefix_marks_candidates(self) -> None:
        resolver = SystemResolver(self.names)
        resolution = resolver.resolve("jzv")
        self.assertTrue(resolution.ambiguous)
        self.assertFalse(resolution.unresolved)
        self.assertIsNone(resolution.system_id)
        self.assertEqual(
            set(resolution.candidates), {"JZV-F4", "JZV-F5"}
        )

    def test_unknown_token_is_unresolved(self) -> None:
        resolver = SystemResolver(self.names)
        resolution = resolver.resolve("zzz-999")
        self.assertTrue(resolution.unresolved)
        self.assertFalse(resolution.ambiguous)

    def test_vocabulary_abbreviation_resolves(self) -> None:
        vocab = Vocabulary.from_dict({"systems": {"f4": "JZV-F4"}})
        resolver = SystemResolver(self.names, vocab)
        resolution = resolver.resolve("F4")
        self.assertEqual(resolution.system_id, 9001)

    def test_vocabulary_canonical_name_ambiguous_via_prefix(self) -> None:
        # abreviação "v" → "Vinte": 3 sistemas começam com "vinte"
        names = {"VinteUm": 21, "VinteDois": 22, "VinteTres": 23}
        vocab = Vocabulary.from_dict({"systems": {"v": "Vinte"}})
        resolver = SystemResolver(names, vocab)
        resolution = resolver.resolve("v")
        self.assertTrue(resolution.ambiguous)
        self.assertEqual(len(resolution.candidates), 3)

    def test_exact_beats_prefix(self) -> None:
        # vocabulário aponta para nome exato mesmo com prefixo ambíguo
        vocab = Vocabulary.from_dict({"systems": {"jzv": "JZV-F5"}})
        resolver = SystemResolver(self.names, vocab)
        resolution = resolver.resolve("jzv")
        self.assertFalse(resolution.ambiguous)
        self.assertEqual(resolution.system_id, 9002)


if __name__ == "__main__":
    unittest.main()
