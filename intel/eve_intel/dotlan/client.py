"""Cliente do RSS do DOTLAN (`/feed/<sistema>`), com transporte injetável.

Educação com o serviço: o feed é por sistema e os itens têm semanas/meses de
intervalo — consultar só o home (ou uma lista curta), User-Agent identificado
e intervalo mínimo entre pedidos. Nada de varrer a região.

Erros (rede, HTTP != 200) viram `DotlanHTTPError`; o chamador registra o
estado "RSS indisponível" sem apagar o que já foi importado.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .. import __version__
from ..utils.links import dotlan_feed_url
from ..utils.logging import get_logger

log = get_logger("intel.dotlan")

USER_AGENT = f"eve-intel/{__version__} (painel pessoal de intel EVE Online)"
MIN_INTERVAL_S = 2.0
HTTP_TIMEOUT_S = 30.0

Fetcher = Callable[[str, Mapping[str, str]], "tuple[int, bytes]"]


class DotlanHTTPError(RuntimeError):
    """RSS indisponível (rede/HTTP); distinto de "sem associação confiável"."""


@dataclass
class DotlanClient:
    fetcher: Fetcher | None = None
    user_agent: str = USER_AGENT
    min_interval_s: float = MIN_INTERVAL_S
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep

    _last_request_at: float | None = None

    def feed_url(self, system_name: str) -> str:
        return dotlan_feed_url(system_name)

    def fetch_feed(self, system_name: str) -> bytes:
        """Corpo do RSS do sistema; levanta `DotlanHTTPError` em falha."""
        url = self.feed_url(system_name)
        if self._last_request_at is not None:
            remaining = self._last_request_at + self.min_interval_s - self.clock()
            if remaining > 0:
                self.sleep(remaining)
        fetcher = self.fetcher or _http_get
        status, body = fetcher(url, {"User-Agent": self.user_agent})
        self._last_request_at = self.clock()
        if int(status) != 200:
            raise DotlanHTTPError(f"{url} respondeu {status}")
        return body


def _http_get(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
    """Transporte real (httpx, import preguiçoso)."""
    try:
        import httpx
    except ImportError as exc:
        raise DotlanHTTPError(
            "httpx não instalado (pip install httpx para o RSS do DOTLAN)"
        ) from exc
    try:
        with httpx.Client(
            timeout=HTTP_TIMEOUT_S, headers=dict(headers), follow_redirects=True
        ) as client:
            response = client.get(url)
            return response.status_code, response.content
    except httpx.HTTPError as exc:
        raise DotlanHTTPError(f"{url}: {exc}") from exc


__all__ = ["DotlanClient", "DotlanHTTPError", "HTTP_TIMEOUT_S", "MIN_INTERVAL_S", "USER_AGENT"]
