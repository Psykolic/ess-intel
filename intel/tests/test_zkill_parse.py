"""Parsing dos pacotes R2Z2 (puro, sem rede)."""

from __future__ import annotations

import unittest

from eve_intel.zkill import (
    KillmailParseError,
    parse_killmail,
    parse_package,
)
from tests.zkill_factories import esi_kill, kill_item, package


class ParseKillmailTest(unittest.TestCase):
    def test_full_package_item(self) -> None:
        kill = parse_killmail(kill_item())
        self.assertEqual(kill.killmail_id, 101010101)
        self.assertEqual(kill.solar_system_id, 101)
        self.assertEqual(kill.combat_at, "2026-12-04T13:00:00Z")
        self.assertEqual(kill.victim.character_id, 2001)
        self.assertEqual(kill.victim.ship_type_id, 670)
        self.assertEqual(len(kill.attackers), 1)
        self.assertTrue(kill.attackers[0].final_blow)
        self.assertEqual(kill.final_blow.character_id, 3001)
        self.assertEqual(kill.zkill_url, "https://zkillboard.com/kill/101010101/")
        self.assertEqual(kill.published_at, "2026-12-04T13:05:00Z")
        self.assertTrue(kill.is_located)

    def test_esi_direct_without_envelope(self) -> None:
        kill = parse_killmail(esi_kill())
        self.assertEqual(kill.killmail_id, 202020202)
        self.assertEqual(kill.solar_system_id, 102)
        self.assertIsNone(kill.zkill_url)
        self.assertIsNone(kill.published_at)
        self.assertEqual(kill.attackers, ())

    def test_killmail_id_as_string(self) -> None:
        item = kill_item()
        del item["killmail_id"]  # só o interno, como string
        item["killmail"]["killmail_id"] = "777"
        self.assertEqual(parse_killmail(item).killmail_id, 777)

    def test_top_level_id_wins_when_inner_missing(self) -> None:
        item = kill_item()
        del item["killmail"]["killmail_id"]
        self.assertEqual(parse_killmail(item).killmail_id, 101010101)

    def test_missing_system_is_not_located(self) -> None:
        kill = parse_killmail(kill_item(solar_system_id=None))
        self.assertIsNone(kill.solar_system_id)
        self.assertFalse(kill.is_located)

    def test_missing_id_raises(self) -> None:
        item = kill_item()
        del item["killmail_id"]
        del item["killmail"]["killmail_id"]
        with self.assertRaises(KillmailParseError):
            parse_killmail(item)

    def test_missing_time_raises(self) -> None:
        item = kill_item()
        item["killmail"]["killmail_time"] = ""
        with self.assertRaises(KillmailParseError):
            parse_killmail(item)

    def test_non_mapping_raises(self) -> None:
        with self.assertRaises(KillmailParseError):
            parse_killmail(["nada"])  # type: ignore[arg-type]

    def test_missing_victim_and_attackers_default(self) -> None:
        item = kill_item()
        del item["killmail"]["victim"]
        item["killmail"]["attackers"] = None
        kill = parse_killmail(item)
        self.assertEqual(kill.victim.ship_type_id, None)
        self.assertEqual(kill.attackers, ())

    def test_published_falls_back_to_inserted(self) -> None:
        item = kill_item()
        del item["pubDate"]
        item["zkb"]["inserted"] = "2026-12-04T13:06:00Z"
        self.assertEqual(parse_killmail(item).published_at, "2026-12-04T13:06:00Z")


class ParsePackageTest(unittest.TestCase):
    def test_all_valid(self) -> None:
        kills = parse_package(package(kill_item(1), kill_item(2)))
        self.assertEqual([k.killmail_id for k in kills], [1, 2])

    def test_bad_items_are_skipped(self) -> None:
        good = kill_item(1)
        broken = kill_item(2)
        del broken["killmail"]["killmail_time"]
        kills = parse_package(package(broken, good, "lixo", 42))
        self.assertEqual([k.killmail_id for k in kills], [1])

    def test_empty_package(self) -> None:
        self.assertEqual(parse_package([]), [])

    def test_non_list_raises(self) -> None:
        with self.assertRaises(KillmailParseError):
            parse_package({"not": "a list"})

    def test_string_payload_raises(self) -> None:
        with self.assertRaises(KillmailParseError):
            parse_package("[]")


if __name__ == "__main__":
    unittest.main()
