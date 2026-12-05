"""Registro do piloto (Qt-free): latência por evento e mensagens sem sistema.

**Latência** (meta da especificação: ≥ 95 % dos reports visíveis em ≤ 2 s):
para cada evento novo, `escrito` = mtime do chatlog quando a linha foi lida
(o cliente acabou de gravar o arquivo) e `exibido` = instante em que a janela
atualizou o feed. Com várias linhas na mesma rodada o mtime é o da última
escrita, então a latência das anteriores sai um pouco **subestimada** —
limite conhecido, suficiente para a meta de 2 s. Cada medida vai para
`latencia.csv` na pasta de logs (análise depois do piloto) e o resumo
(p95, máximo, % dentro da meta) aparece na barra de status.

**Mensagens sem sistema**: mensagens de chat dos canais escolhidos que não
viraram evento (nenhum token resolvido: abreviação sem traço, gíria, erro de
digitação). Vão para `mensagens_sem_sistema.txt` — é a matéria-prima para
calibrar o vocabulário.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..utils.logging import get_logger

log = get_logger("intel.pilot")

TARGET_SECONDS = 2.0
TARGET_SHARE = 0.95
LATENCY_FILE = "latencia.csv"
IGNORED_FILE = "mensagens_sem_sistema.txt"
_CSV_HEADER = ["exibido_utc", "arquivo", "latencia_s", "espera_leitura_s"]


@dataclass(frozen=True)
class EventTiming:
    """Um evento novo lido pelo pipeline (vai da thread para a janela)."""

    path: str
    written_at: float     # mtime do arquivo na leitura (epoch)
    read_at: float        # quando a linha foi processada (epoch)


@dataclass(frozen=True)
class LatencySummary:
    count: int
    p95: float
    worst: float
    within_target: float  # fração ≤ TARGET_SECONDS

    @property
    def meets_target(self) -> bool:
        return self.within_target >= TARGET_SHARE

    @property
    def text(self) -> str:
        p95 = f"{self.p95:.1f}".replace(".", ",")
        share = round(self.within_target * 100)
        return f"latência p95 {p95} s · {share}% ≤ 2 s (n={self.count})"


def percentile(values: Sequence[float], share: float) -> float:
    """Percentil pelo método do posto mais próximo (sem interpolação)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(math.ceil(share * len(ordered)) - 1, 0)
    return ordered[min(rank, len(ordered) - 1)]


class PilotLog:
    def __init__(self, folder: Path | None) -> None:
        self.folder = Path(folder) if folder is not None else None
        self.latencies: list[float] = []
        self._warned = False

    # --- latência -------------------------------------------------------- #

    def record_shown(self, timings: Sequence[EventTiming], shown_at: float) -> list[float]:
        """Eventos exibidos agora; devolve as latências medidas."""
        measured = []
        rows = []
        for timing in timings:
            latency = max(shown_at - timing.written_at, 0.0)
            measured.append(latency)
            rows.append([
                datetime.fromtimestamp(shown_at, timezone.utc).isoformat(timespec="milliseconds"),
                Path(timing.path).name,
                f"{latency:.3f}",
                f"{max(timing.read_at - timing.written_at, 0.0):.3f}",
            ])
            if latency > TARGET_SECONDS:
                log.info("latência acima da meta: %.2f s (%s)", latency, Path(timing.path).name)
        self.latencies.extend(measured)
        self._append_csv(rows)
        return measured

    def summary(self) -> LatencySummary | None:
        if not self.latencies:
            return None
        within = sum(1 for value in self.latencies if value <= TARGET_SECONDS)
        return LatencySummary(
            count=len(self.latencies),
            p95=percentile(self.latencies, TARGET_SHARE),
            worst=max(self.latencies),
            within_target=within / len(self.latencies),
        )

    # --- mensagens sem sistema ------------------------------------------- #

    def record_ignored(self, messages: Sequence[str], at: float) -> None:
        if not messages or self.folder is None:
            return
        stamp = datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        self._write(IGNORED_FILE, "".join(f"{stamp}\t{text}\n" for text in messages))

    # --- arquivos -------------------------------------------------------- #

    def _append_csv(self, rows: list[list[str]]) -> None:
        if not rows or self.folder is None:
            return
        target = self.folder / LATENCY_FILE
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            new_file = not target.exists()
            with open(target, "a", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                if new_file:
                    writer.writerow(_CSV_HEADER)
                writer.writerows(rows)
        except OSError as exc:
            self._warn(exc)

    def _write(self, name: str, text: str) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.folder / name, "a", encoding="utf-8") as handle:
                handle.write(text)
        except OSError as exc:
            self._warn(exc)

    def _warn(self, exc: OSError) -> None:
        if not self._warned:   # registro do piloto nunca derruba a janela
            self._warned = True
            log.warning("registro do piloto indisponível: %s", exc)


__all__ = [
    "EventTiming",
    "IGNORED_FILE",
    "LATENCY_FILE",
    "LatencySummary",
    "PilotLog",
    "TARGET_SECONDS",
    "percentile",
]
