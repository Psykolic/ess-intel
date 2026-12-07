"""Parser das linhas de chat do EVE (especificação, seção 3, passo 2).

Formato do cliente:

    [ 2026.11.26 13:02:00 ] Killer > JZV-F4 +3 neuts
    [ 2026.11.18 13:23:32 ] (notify) Loading the Condenser Pack ...   <- sem " > "

Linha sem ` > ` não é chat de jogador (ex.: canal `notify` do cliente) e é
descartada sem evento. Funções puras sobre texto — testáveis sem banco.

Normalização: somente diferenças de representação — minúsculas, espaços
colapsados, setas canônicas (`->` com espaços). Números, `?` e a direção em si
são preservados.
"""

from __future__ import annotations

import re

from ..logs.discover import parse_eve_timestamp
from .models import DIRECTION, ChatMessage, DraftMention
from .vocabulary import Vocabulary

# ---------------------------------------------------------------------- #
# Expressões regulares                                                   #
# ---------------------------------------------------------------------- #

LINE_RE = re.compile(
    r"^\[\s*(?P<time>[^\]]{4,40}?)\s*\]\s*(?P<author>.*?)\s*>\s*(?P<text>.*)$"
)

# Token com forma de nome de sistema EVE: LETRAS/NÚMEROS - LETRAS/NÚMEROS.
TOKEN_RE = re.compile(r"^(?P<token>[A-Za-z0-9]{1,9}-[A-Za-z0-9]{1,9})$")

# Marcador/pontuação que o canal cola no token (`oe-4hb*`, `oe-4hb**`,
# `(oe-4hb)`, `oe-4hb!`). A forma do sistema em si não tem pontuação; o
# marcador é removido só na hora de reconhecer o token, não no texto
# normalizado (dedup e exibição continuam com a linha original).
TOKEN_WRAPPERS = "*!.,;:'\"()[]“”‘’"

ARROW_VARIANTS_RE = re.compile(r"\s*(?:->|-->|=>|→|⇒|➔|➞)\s*")
QUANTITY_RE = re.compile(r"(?<![\w+\-])(?P<sign>[+-]?)(?P<digits>\d+)(?![\w\-])")

ARROW_WORD = "->"


def normalize_text(text: str) -> str:
    """Texto canônico: minúsculas, espaços colapsados, setas normalizadas."""
    cleaned = (text or "").strip().lower()
    cleaned = ARROW_VARIANTS_RE.sub(f" {ARROW_WORD} ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def parse_chat_line(text: str) -> ChatMessage | None:
    """Linha → `ChatMessage`; None se não for chat de jogador."""
    match = LINE_RE.match(text or "")
    if match is None:
        return None
    author = match.group("author").strip()
    body = match.group("text")
    if not author:
        return None
    eve_time = parse_eve_timestamp(match.group("time"))
    return ChatMessage(
        eve_time_raw=match.group("time").strip(),
        eve_time=eve_time,
        author=author,
        text=body,
        normalized_text=normalize_text(body),
    )


def is_token_shape(word: str) -> bool:
    """True se a palavra tem a forma LETRAS/NÚMEROS-LETRAS/NÚMEROS."""
    return TOKEN_RE.match(word) is not None


def strip_token_wrappers(word: str) -> str:
    """Remove marcadores/pontuação colados ao token (`oe-4hb*` → `oe-4hb`)."""
    return word.strip(TOKEN_WRAPPERS)


def find_tokens(
    message: ChatMessage, vocabulary: Vocabulary | None = None
) -> list[tuple[int, str]]:
    """Índices/palavras candidatas a sistema no texto normalizado.

    Candidatos: tokens com forma de sistema EVE + palavras que o vocabulário
    conhece (abreviações regionais sem dash, ex.: `f4`).
    """
    vocab = vocabulary or Vocabulary.defaults()
    words = message.normalized_text.split()
    found: list[tuple[int, str]] = []
    for index, word in enumerate(words):
        token = strip_token_wrappers(word)
        if token == ARROW_WORD:
            continue
        if not token:
            continue
        if is_token_shape(token) or token in vocab.systems:
            found.append((index, token))
    return found


def extract_draft_mentions(
    message: ChatMessage, vocabulary: Vocabulary | None = None
) -> list[DraftMention]:
    """Extrai menções provisórias (classe + trecho + token, sem resolução).

    - par `A -> B` com tokens nas duas pontas → uma menção de direção;
    - demais tokens → classe da linha (pergunta > clear > avistamento);
    - quantidade: primeiro `[+-]N` do texto que não seja parte de um token.
    """
    from .classifier import classify_line, find_direction_pair

    vocab = vocabulary or Vocabulary.defaults()
    tokens = find_tokens(message, vocab)
    if not tokens:
        return []

    words = message.normalized_text.split()
    token_by_index = dict(tokens)
    token_indexes = set(token_by_index)
    pair = find_direction_pair(words, token_indexes)
    drafts: list[DraftMention] = []

    if pair is not None:
        left_index, right_index = pair
        left_token = token_by_index[left_index]
        right_token = token_by_index[right_index]
        drafts.append(
            DraftMention(
                snippet=_snippet(words, left_index),
                system_token=left_token,
                mention_class=DIRECTION,
                direction_from=left_token,
                direction_to=right_token,
            )
        )
        consumed = {left_index, right_index}
    else:
        consumed = set()

    line_class = classify_line(message.normalized_text)
    text_without_tokens = _strip_tokens(message.normalized_text, [w for _, w in tokens])
    quantity = _first_quantity(text_without_tokens)

    for index, token in tokens:
        if index in consumed:
            continue
        drafts.append(
            DraftMention(
                snippet=_snippet(words, index),
                system_token=token,
                mention_class=line_class,
                quantity=quantity,
            )
        )

    # uma menção por (token, classe): o mesmo sistema citado 2x = 1 evidência
    unique: dict[tuple[str, str], DraftMention] = {}
    for draft in drafts:
        key = (draft.system_token or "", draft.mention_class)
        unique.setdefault(key, draft)
    return list(unique.values())


# ---------------------------------------------------------------------- #
# Utilidades                                                             #
# ---------------------------------------------------------------------- #


def _snippet(words: list[str], index: int, before: int = 3, after: int = 3) -> str:
    start = max(0, index - before)
    end = min(len(words), index + after + 1)
    return " ".join(words[start:end])


def _strip_tokens(text: str, tokens: list[str]) -> str:
    result = text
    for token in tokens:
        result = result.replace(token, " ")
    return result


def _first_quantity(text: str) -> int | None:
    """Primeiro número com sinal que não faça parte de um token."""
    match = QUANTITY_RE.search(text)
    if match is None:
        return None
    sign = match.group("sign")
    value = int(match.group("digits"))
    return -value if sign == "-" else value


def parse_quantity(word: str) -> tuple[int, str] | None:
    """'+3' → (3, '+') — exposto para testes e futuras integrações."""
    match = re.fullmatch(r"(?P<sign>[+-])(?P<digits>\d+)", word)
    if match is None:
        return None
    sign = match.group("sign")
    value = int(match.group("digits"))
    return (-value if sign == "-" else value), sign
