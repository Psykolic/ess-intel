"""Cliente do feed R2Z2 do zKillboard (especificação, seção 2).

Fluxo: cursor em `/ephemeral/sequence.json`, pacotes numerados
`<sequence>.json` no host `r2-z2.zkillboard.com`, User-Agent identificado,
filtro por sistema local (no processador).

Regras de rede incorporadas:

- **404 na ponta**: o pacote ainda não foi publicado → `fetch_package` devolve
  `None` (não é erro) e o cliente não volta a pedir antes de
  `TIP_COOLDOWN_S` (especificação: "aguardar pelo menos 6 s");
- **falha de conexão/HTTP 5xx**: `ZKillHTTPError`; o processador recua sem
  avançar o cursor (limitação de taxa / falhas → recuo);
- **intervalo mínimo** entre pedidos de pacote (`MIN_INTERVAL_S`) para
  respeitar a limitação de taxa.

Sem dependência no import: o transporte (`_http_get`) importa `httpx` sob
demanda e é sempre injetável nos testes — nada de rede aqui.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .. import __version__
from ..utils.logging import get_logger

log = get_logger("intel.zkill")

USER_AGENT = f"eve-intel/{__version__} (painel pessoal de intel EVE Online)"
SEQUENCE_URL = "https://r2-z2.zkillboard.com/ephemeral/sequence.json"
PACKAGE_URL = "https://r2-z2.zkillboard.com/{sequence}.json"

MIN_INTERVAL_S = 1.0      # intervalo mínimo entre pacotes (limitação de taxa)
TIP_COOLDOWN_S = 6.0      # após 404 na ponta, aguardar antes de pedir de novo
HTTP_TIMEOUT_S = 30.0

# (status, corpo) devolvidos pelo transporte injetável
Fetcher = Callable[[str, Mapping[str, str]], "tuple[int, bytes]"]


class ZKillHTTPError(RuntimeError):
    """Falha de rede/HTTP que não o 404 da ponta (recuar sem avançar)."""


@dataclass
class ZKillClient:
    """Acesso ao R2Z2 com cadência, User-Agent e transporte injetável."""

    fetcher: Fetcher | None = None
    user_agent: str = USER_AGENT
    sequence_url: str = SEQUENCE_URL
    package_url: str = PACKAGE_URL
    min_interval_s: float = MIN_INTERVAL_S
    tip_cooldown_s: float = TIP_COOLDOWN_S
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep

    _last_request_at: float | None = None
    _tip_not_before: float | None = None

    # ------------------------------------------------------------------ #

    def fetch_sequence(self) -> int:
        """Número de sequência atual (`sequence.json`)."""
        status, body = self._request(self.sequence_url)
        if status != 200:
            raise ZKillHTTPError(f"sequence.json respondeu {status}")
        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ZKillHTTPError(f"sequence.json inválido: {exc}") from exc
        if isinstance(data, Mapping):
            data = data.get("sequence")
        try:
            return int(data)
        except (TypeError, ValueError) as exc:
            raise ZKillHTTPError(f"sequence.json sem 'sequence': {data!r}") from exc

    def fetch_package(self, sequence: int) -> list[Any] | None:
        """Pacote numerado; `None` = 404 (ponta ainda não publicada).

        Levanta `ZKillHTTPError` em qualquer outra falha.
        """
        url = self.package_url.format(sequence=sequence)
        status, body = self._request(url)
        if status == 404:
            # ponta não publicada: não martelar antes do cooldown
            self._tip_not_before = self.clock() + self.tip_cooldown_s
            return None
        if status != 200:
            raise ZKillHTTPError(f"{url} respondeu {status}")
        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ZKillHTTPError(f"{url} inválido: {exc}") from exc
        return list(data) if isinstance(data, list) else []

    # ------------------------------------------------------------------ #
    # Interno                                                            #
    # ------------------------------------------------------------------ #

    def _request(self, url: str) -> tuple[int, bytes]:
        self._respect_cadence()
        fetcher = self.fetcher or _http_get
        status, body = fetcher(url, {"User-Agent": self.user_agent})
        self._last_request_at = self.clock()
        return int(status), body

    def _respect_cadence(self) -> None:
        """Espera o que faltar dos intervalos (intervalo mínimo e cooldown)."""
        now = self.clock()
        wait_until = None
        if self._last_request_at is not None:
            wait_until = self._last_request_at + self.min_interval_s
        if self._tip_not_before is not None:
            cooldown_end = self._tip_not_before
            wait_until = cooldown_end if wait_until is None else max(wait_until, cooldown_end)
        if wait_until is None:
            return
        remaining = wait_until - now
        if remaining > 0:
            self.sleep(remaining)


def _http_get(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
    """Transporte real (httpx, import preguiçoso)."""
    try:
        import httpx
    except ImportError as exc:  # dependência declarada, ausente neste ambiente
        raise ZKillHTTPError(
            "httpx não instalado (pip install httpx para o feed zKillboard)"
        ) from exc

    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_S, headers=dict(headers)) as client:
            response = client.get(url)
            return response.status_code, response.content
    except httpx.HTTPError as exc:
        raise ZKillHTTPError(f"{url}: {exc}") from exc


__all__ = [
    "HTTP_TIMEOUT_S",
    "MIN_INTERVAL_S",
    "PACKAGE_URL",
    "SEQUENCE_URL",
    "TIP_COOLDOWN_S",
    "USER_AGENT",
    "ZKillClient",
    "ZKillHTTPError",
]
