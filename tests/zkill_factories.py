"""Fixtures sintéticas de pacotes R2Z2 (formato zKillboard, sem rede)."""

from __future__ import annotations

from typing import Any

COMBAT_BASE = "2026-12-04T13:00:00Z"


def kill_item(
    killmail_id: int = 101010101,
    *,
    solar_system_id: int | None = 101,
    killmail_time: str = COMBAT_BASE,
    victim: dict[str, Any] | None = None,
    attackers: list[dict[str, Any]] | None = None,
    url: str | None = "https://zkillboard.com/kill/101010101/",
    published_at: str | None = "2026-12-04T13:05:00Z",
) -> dict[str, Any]:
    """Item de pacote no formato R2Z2 (`killmail` + `zkb`)."""
    return {
        "killmail_id": killmail_id,
        "killmail": {
            "killmail_id": killmail_id,
            "killmail_time": killmail_time,
            "solar_system_id": solar_system_id,
            "victim": victim
            if victim is not None
            else {
                "character_id": 2001,
                "corporation_id": 1001,
                "alliance_id": 3001,
                "ship_type_id": 670,
                "damage_taken": 1234,
            },
            "attackers": attackers
            if attackers is not None
            else [
                {
                    "character_id": 3001,
                    "corporation_id": 1002,
                    "ship_type_id": 671,
                    "damage_done": 1234,
                    "final_blow": True,
                }
            ],
        },
        "zkb": {
            "href": url,
            "totalValue": 1000.0,
            "labels": [],
        },
        "pubDate": published_at,
    }


def package(*items: dict[str, Any]) -> list[dict[str, Any]]:
    return list(items)


def esi_kill(
    killmail_id: int = 202020202,
    *,
    solar_system_id: int | None = 102,
    killmail_time: str = COMBAT_BASE,
) -> dict[str, Any]:
    """Killmail ESI direta (sem o envelope `killmail`/`zkb`)."""
    return {
        "killmail_id": killmail_id,
        "killmail_time": killmail_time,
        "solar_system_id": solar_system_id,
        "victim": {"character_id": 1, "ship_type_id": 2},
        "attackers": [],
    }


class FakeClient:
    """Cliente R2Z2 falso: sequência e pacotes programados (sem rede)."""

    def __init__(
        self,
        *,
        sequence: int = 100,
        packages: dict[int, Any] | None = None,
        sequence_error: Exception | None = None,
        package_errors: dict[int, Exception] | None = None,
    ):
        self.sequence = sequence
        self.packages = packages or {}
        self.sequence_error = sequence_error
        self.package_errors = package_errors or {}
        self.requests: list[str] = []

    def fetch_sequence(self) -> int:
        self.requests.append("sequence")
        if self.sequence_error is not None:
            raise self.sequence_error
        return self.sequence

    def fetch_package(self, sequence: int) -> list[Any] | None:
        self.requests.append(f"package:{sequence}")
        error = self.package_errors.get(sequence)
        if error is not None:
            raise error
        if sequence not in self.packages:
            return None  # 404 na ponta
        return self.packages[sequence]
