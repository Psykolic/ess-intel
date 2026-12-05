"""F3b 4a: detalhes do dashboard sem toolkit (abas Economia / Wallet ESI / Combate)."""

import ast
import pathlib
import unittest

from evetimer.core.metrics import _fmt_isk
from evetimer.services.dashboard_details import ROLES, fleet_details, member_details
from evetimer.services.dashboard_text import DETAIL_TABS

ROOT = pathlib.Path(__file__).resolve().parents[1] / "evetimer"


def _stat(character_id=1, name="Alfa", total_isk=10_000_000, **overrides):
    stat = {"character_id": character_id, "name": name, "total_isk": total_isk,
            "isk_per_hour": total_isk, "isk_per_min": total_isk / 60,
            "duration_s": 3600, "kill_events": 3, "cycle_count": 3,
            "damage_dealt": 1_234_567, "damage_taken": 987_654,
            "hits_dealt": 120, "hits_taken": 80, "enemies": {}, "error": None}
    stat.update(overrides)
    return stat


def _member(character_id=1, name="Alfa", missing=False, **overrides):
    member = {"character_id": character_id, "name": name, "missing": missing}
    member.update(overrides)
    return member


def _raw(stats, wallets=None, members=None):
    return {"hours": 1, "since": None, "now": None,
            "members": members if members is not None else
            [_member(s["character_id"], s["name"]) for s in stats],
            "stats": stats, "wallets": wallets or {}, "history": False,
            "index": None, "index_info": None}


def _by_title(sections, title):
    return next(section for section in sections if section["title"] == title)


def _values(section):
    return [value for _label, value, _role in section["lines"]]


def _eco_values(raw):
    return _values(_by_title(fleet_details(raw), "💰 ECONOMIA DA FLEET"))[:6]


class FleetWaterfallTest(unittest.TestCase):
    def test_known_gross_formats_the_whole_cascade(self):
        sections = fleet_details(_raw([_stat(total_isk=10_000_000)]))
        economy = _by_title(sections, "💰 ECONOMIA DA FLEET")
        values = _values(economy)
        self.assertEqual(values[:5], [_fmt_isk(value) + " ISK" for value in (
            10_000_000, 4_000_000, 6_000_000, 600_000, 5_400_000)])
        self.assertIn(_fmt_isk(2_800_000) + " ISK", values)   # saque: 70% de 4 M
        labels = [label for label, _value, _role in economy["lines"]]
        self.assertIn("Saque do ESS · 70%", labels)

    def test_wallet_credit_never_moves_the_gamelog_cascade(self):
        stat = _stat(total_isk=10_000_000)
        low = _raw([stat], {1: {"status": "disponível",
                                "summary": {"wallet_credit": 100_000,
                                            "payout_count": 1}}})
        high = _raw([stat], {1: {"status": "disponível",
                                 "summary": {"wallet_credit": 9_000_000,
                                             "payout_count": 1}}})
        self.assertEqual(_eco_values(low), _eco_values(high))
        wallet_low = _by_title(fleet_details(low), "💳 WALLET ESI · TOTAL DA FLEET")
        wallet_high = _by_title(fleet_details(high), "💳 WALLET ESI · TOTAL DA FLEET")
        self.assertNotEqual(wallet_low["metrics"], wallet_high["metrics"])

    def test_no_valid_log_shows_sem_dados_after_the_wallet(self):
        sections = fleet_details(_raw([{"name": "Alfa", "character_id": 1,
                                        "error": "log não encontrado",
                                        "total_isk": 0}]))
        titles = [section["title"] for section in sections]
        self.assertIn("⚠ SEM DADOS", titles)
        self.assertNotIn("💰 ECONOMIA DA FLEET", titles)


class FleetSectionsTest(unittest.TestCase):
    def test_damage_per_character_replaces_the_bar_chart(self):
        sections = fleet_details(_raw([_stat(name="Alfa", damage_dealt=1_234_567)]))
        combat = _by_title(sections, "⚔ COMBATE CONSOLIDADO")
        lines = {label: value for label, value, _role in combat["lines"]}
        self.assertEqual(lines["Alfa"], _fmt_isk(1_234_567))
        self.assertNotIn("⚔ Dano por personagem", [
            section["title"] for section in sections])

    def test_missing_logs_get_their_own_section(self):
        sections = fleet_details(_raw(
            [_stat()], members=[_member(1, "Alfa"), _member(2, "Beta", missing=True)]))
        missing = _by_title(sections, "⚠ LOGS NÃO ENCONTRADOS")
        self.assertEqual(missing["lines"], [("Personagem", "Beta", "alert")])

    def test_member_status_derives_log_status_when_absent(self):
        sections = fleet_details(_raw(
            [_stat()], members=[_member(1, "Alfa"),
                                _member(2, "Beta", missing=True)]))
        status = _by_title(sections, "👥 STATUS DOS PERSONAGENS ESI")
        self.assertIn(("Alfa", "ID 1 · encontrado · ESI indisponível", "warn"),
                      status["lines"])
        self.assertIn(("Beta", "ID 2 · sem Gamelog · ESI indisponível", "warn"),
                      status["lines"])


class MemberSectionsTest(unittest.TestCase):
    def test_error_stat_stops_at_sem_dados(self):
        raw = _raw([{"name": "Alfa", "character_id": 1, "total_isk": 0,
                     "error": "log não encontrado"}])
        sections = member_details(raw, 1)
        titles = [section["title"] for section in sections]
        self.assertIn("⚠ SEM DADOS", titles)
        self.assertNotIn("💰 ECONOMIA", titles)
        self.assertNotIn("📈 ATIVIDADE", titles)
        wallet = _by_title(sections, "💳 WALLET ESI · POR PERSONAGEM")
        self.assertIn(("Gamelog", "não encontrado", "text"), wallet["lines"])

    def test_wallet_ratio_only_when_there_is_credit_and_gamelog(self):
        raw = _raw([_stat()], {1: {"status": "disponível",
                                   "summary": {"wallet_credit": 5_400_000,
                                               "payout_count": 1}}})
        wallet = _by_title(member_details(raw, 1), "💳 WALLET ESI · POR PERSONAGEM")
        labels = [label for label, _value, _role in wallet["lines"]]
        self.assertIn("Recebido (54%) × pago (Wallet)", labels)
        self.assertIn("Razão pago/recebido", labels)
        self.assertIn(("Razão pago/recebido", "100.00%", "live"), wallet["lines"])

    def test_minimal_stat_never_raises(self):
        raw = _raw([{"name": "Alfa", "character_id": 1, "total_isk": 0}],
                   members=[_member(1, "Alfa", missing=True)])
        self.assertIsInstance(fleet_details(raw), list)
        sections = member_details(raw, 1)
        self.assertIsInstance(sections, list)
        titles = [section["title"] for section in sections]
        self.assertIn("💰 ECONOMIA", titles)
        self.assertIn("📈 ATIVIDADE", titles)

    def test_unknown_character_returns_nothing(self):
        self.assertEqual(member_details(_raw([_stat()]), 999), [])


class ShapeTest(unittest.TestCase):
    def _raw_full(self):
        return _raw(
            [_stat(enemies={"Frigate": {"damage": 2_000_000, "hits": 30}},
                   named_engaged=["Oficial"], bursts=[], payouts_total=1,
                   payouts_recent=[{"kind": "payout", "ts": "2026-12-05T04:00:00"}],
                   history=True, sessions=1, files=1),
             {"name": "Beta", "character_id": 2, "total_isk": 0,
              "error": "log não encontrado"}],
            {1: {"status": "disponível",
                 "summary": {"wallet_credit": 5_400_000, "payout_count": 1}}})

    def test_every_section_has_a_tab_and_role_names(self):
        raw = self._raw_full()
        for sections in (fleet_details(raw), member_details(raw, 1),
                         member_details(raw, 2)):
            for section in sections:
                with self.subTest(title=section["title"]):
                    self.assertIn(section["tab"], DETAIL_TABS)
                    self.assertIsInstance(section["title"], str)
                    self.assertTrue(section["subtitle"] is None
                                    or isinstance(section["subtitle"], str))
                    self.assertIsInstance(section["lines"], list)
                    self.assertIsInstance(section["metrics"], list)
                    for label, value, role in section["lines"] + section["metrics"]:
                        self.assertIsInstance(label, str)
                        self.assertIsInstance(value, str)
                        self.assertIn(role, ROLES)


class NoToolkitTest(unittest.TestCase):
    def test_details_services_import_no_toolkit_nor_ui(self):
        tree = ast.parse(
            (ROOT / "services" / "dashboard_details.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            module = (node.module if isinstance(node, ast.ImportFrom)
                      else ",".join(alias.name for alias in node.names)
                      if isinstance(node, ast.Import) else None)
            if module:
                self.assertFalse(module.startswith(("tkinter", "PySide6", "evetimer.ui")),
                                 f"dashboard_details.py: {module}")


if __name__ == "__main__":
    unittest.main()
