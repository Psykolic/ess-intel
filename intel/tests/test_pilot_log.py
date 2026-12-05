"""Registro do piloto: latência (CSV + resumo) e mensagens sem sistema."""

from __future__ import annotations

import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from eve_intel.intel.pilot_log import (
    IGNORED_FILE,
    LATENCY_FILE,
    EventTiming,
    PilotLog,
    percentile,
)


class PilotLogTest(unittest.TestCase):
    def test_percentile_nearest_rank(self) -> None:
        self.assertEqual(percentile([], 0.95), 0.0)
        self.assertEqual(percentile([3.0], 0.95), 3.0)
        values = [float(v) for v in range(1, 21)]          # 1..20
        self.assertEqual(percentile(values, 0.95), 19.0)
        self.assertEqual(percentile(values, 0.5), 10.0)

    def test_latency_csv_and_summary(self) -> None:
        with TemporaryDirectory() as tmp:
            pilot = PilotLog(Path(tmp))
            self.assertIsNone(pilot.summary())
            measured = pilot.record_shown(
                [EventTiming("C:/logs/NEO Intel_1.txt", written_at=100.0, read_at=100.4),
                 EventTiming("C:/logs/NEO Intel_2.txt", written_at=99.0, read_at=99.5)],
                shown_at=101.0,
            )
            self.assertEqual(measured, [1.0, 2.0])
            pilot.record_shown([EventTiming("x.txt", 90.0, 95.0)], shown_at=96.0)   # 6 s
            summary = pilot.summary()
            self.assertEqual((summary.count, summary.worst), (3, 6.0))
            self.assertAlmostEqual(summary.within_target, 2 / 3)
            self.assertFalse(summary.meets_target)
            self.assertIn("67% ≤ 2 s (n=3)", summary.text)

            with open(Path(tmp) / LATENCY_FILE, encoding="utf-8") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0], ["exibido_utc", "arquivo", "latencia_s",
                                       "espera_leitura_s"])        # cabeçalho uma vez
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[1][1:], ["NEO Intel_1.txt", "1.000", "0.400"])

    def test_ignored_messages_and_unwritable_folder(self) -> None:
        with TemporaryDirectory() as tmp:
            pilot = PilotLog(Path(tmp))
            pilot.record_ignored(["[ 2026.12.04 20:00:00 ] Killer > pucrp +3"], at=0.0)
            pilot.record_ignored([], at=0.0)
            text = (Path(tmp) / IGNORED_FILE).read_text(encoding="utf-8")
            self.assertEqual(
                text, "1970-01-01 00:00:00\t[ 2026.12.04 20:00:00 ] Killer > pucrp +3\n")

            blocker = Path(tmp) / "arquivo"
            blocker.write_text("x")
            broken = PilotLog(blocker / "logs")                     # pasta impossível
            broken.record_shown([EventTiming("a.txt", 1.0, 1.0)], shown_at=2.0)
            broken.record_ignored(["msg"], at=0.0)                  # não levanta
            self.assertEqual(broken.summary().count, 1)             # resumo segue valendo

        self.assertIsNone(PilotLog(None).summary())


if __name__ == "__main__":
    unittest.main()
