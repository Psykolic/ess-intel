"""Modelos e parsing do RSS "Live Ticker" do DOTLAN (puro, sem banco/rede).

Formato validado contra o feed real de JZV-F4 capturado em 2026-12-04
(`tests/fixtures/dotlan_feed_jzv-f4.xml`):

- cada `<item>` traz `title`, `description` (CDATA com HTML), `link`
  (`http://evemaps.dotlan.net/ticker/<n>`), `category` e `pubDate` (RFC 822);
- o significado é **contexto regional lento**: soberania (Gain/Lost/Transfer/
  Upgrade) e incursões (AttackStart/State/Boss/AttackEnd). Não é intel de
  presença — nunca alimenta estado de sistema, pulso ou som;
- a associação vem dos IDs nos spans `class="igb link-<typeID>-<itemID>"` da
  descrição, não do texto: typeID 5 = sistema solar, 4 = constelação,
  3 = região (2 = corporação e 16159 = aliança são ignorados aqui).

`source_id` = número final de `/ticker/<n>` (estável); sem ele, o `link`
inteiro. Item sem título ou sem data é descartado (contado em `skipped`).
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

TYPE_SYSTEM = 5
TYPE_CONSTELLATION = 4
TYPE_REGION = 3

_REF_RE = re.compile(
    r'link-(\d+)-(\d+)"[^>]*>(.*?)</span>', re.IGNORECASE | re.DOTALL
)
_TAG_RE = re.compile(r"<[^>]+>")
_TICKER_RE = re.compile(r"/ticker/(\d+)")


class DotlanParseError(ValueError):
    """O corpo não é um RSS legível (XML inválido ou sem `<channel>`)."""


@dataclass(frozen=True)
class DotlanRef:
    """Uma entidade citada na descrição (`link-<type_id>-<item_id>`)."""

    type_id: int
    item_id: int
    name: str


@dataclass(frozen=True)
class DotlanItem:
    """Um item do ticker, já interpretado (sem associação ao SDE local)."""

    source_id: str
    title: str
    link: str
    category: str
    published_at: str            # ISO 8601 em UTC
    refs: tuple[DotlanRef, ...]
    raw_xml: str

    def refs_of(self, type_id: int) -> list[DotlanRef]:
        """Refs distintas de um tipo, na ordem em que aparecem."""
        seen: set[int] = set()
        result: list[DotlanRef] = []
        for ref in self.refs:
            if ref.type_id == type_id and ref.item_id not in seen:
                seen.add(ref.item_id)
                result.append(ref)
        return result


@dataclass
class DotlanFeed:
    """Resultado do parsing de um feed inteiro."""

    title: str
    items: list[DotlanItem] = field(default_factory=list)
    skipped: int = 0


# ---------------------------------------------------------------------- #


def parse_feed(body: bytes | str) -> DotlanFeed:
    """Interpreta o RSS; item ruim é ignorado (contado), feed ruim levanta."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise DotlanParseError(f"RSS inválido: {exc}") from exc
    channel = root.find("channel")
    if channel is None:
        raise DotlanParseError("RSS sem <channel>")

    feed = DotlanFeed(title=(channel.findtext("title") or "").strip())
    for element in channel.findall("item"):
        item = parse_item(element)
        if item is None:
            feed.skipped += 1
        else:
            feed.items.append(item)
    return feed


def parse_item(element: ET.Element) -> DotlanItem | None:
    title = (element.findtext("title") or "").strip()
    link = (element.findtext("link") or "").strip()
    published = parse_pubdate(element.findtext("pubDate"))
    if not title or not link or published is None:
        return None
    match = _TICKER_RE.search(link)
    source_id = match.group(1) if match else link
    return DotlanItem(
        source_id=source_id,
        title=title,
        link=link,
        category=(element.findtext("category") or "").strip(),
        published_at=published,
        refs=tuple(extract_refs(element.findtext("description") or "")),
        raw_xml=ET.tostring(element, encoding="unicode").strip(),
    )


def extract_refs(description_html: str) -> list[DotlanRef]:
    """Spans `igb link-<type>-<id>` da descrição, com o texto visível."""
    refs: list[DotlanRef] = []
    for type_id, item_id, inner in _REF_RE.findall(description_html):
        name = html.unescape(_TAG_RE.sub("", inner)).strip()
        refs.append(DotlanRef(int(type_id), int(item_id), name))
    return refs


def parse_pubdate(value: str | None) -> str | None:
    """RFC 822 (`Fri, 24 Apr 2026 12:28:47 +0000`) → ISO UTC; inválido → None."""
    if not value:
        return None
    try:
        moment = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError):
        return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat()


def kind_of(category: str) -> str:
    """"Sovereignty: Upgrade" → "soberania"; "Incursions: Boss" → "incursão"."""
    head = category.split(":", 1)[0].strip().lower()
    return {"sovereignty": "soberania", "incursions": "incursão"}.get(head, "outro")


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


__all__ = [
    "TYPE_CONSTELLATION",
    "TYPE_REGION",
    "TYPE_SYSTEM",
    "DotlanFeed",
    "DotlanItem",
    "DotlanParseError",
    "DotlanRef",
    "extract_refs",
    "kind_of",
    "now_utc_iso",
    "parse_feed",
    "parse_item",
    "parse_pubdate",
]
