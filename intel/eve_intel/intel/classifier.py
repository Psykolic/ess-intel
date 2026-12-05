"""Classificador de menções (especificação, seção 3, passo 3).

Regras (sobre o texto normalizado):

- **pergunta**: a linha termina em `?` — mantém o estado, não encerra destaque
  ("JZV-F4 clear?" seguido de "JZV-F4 clr": a pergunta mantém, o clear encerra);
- **clear**: palavra de clear (`clear`, `clr`, ...) sem `?`;
- **direção**: seta entre dois tokens (`A -> B`);
- **avistamento**: qualquer outro caso com token de sistema.

A direção tem precedência sobre a classe da linha para o par de tokens que a
seta conecta; os demais tokens seguem a classe da linha.
"""

from __future__ import annotations

from .models import CLEAR, DIRECTION, QUESTION, SIGHTING
from .parser import ARROW_WORD

CLEAR_WORDS = frozenset({"clear", "clr", "clean"})


def line_is_question(normalized_text: str) -> bool:
    """True se a linha é uma pergunta (termina em `?`)."""
    return normalized_text.rstrip().endswith("?")


def line_has_clear(normalized_text: str) -> bool:
    """True se a linha contém palavra de clear."""
    return any(word in CLEAR_WORDS for word in normalized_text.split())


def classify_line(normalized_text: str) -> str:
    """Classe da linha: QUESTION > CLEAR > SIGHTING."""
    if line_is_question(normalized_text):
        return QUESTION
    if line_has_clear(normalized_text):
        return CLEAR
    return SIGHTING


def find_direction_pair(
    words: list[str], token_indexes: set[int]
) -> tuple[int, int] | None:
    """Primeiro par `token <seta> token` como (índice_origem, índice_destino).

    Seta só conta quando os dois vizinhos são tokens de sistema — palavras
    soltas com `->` não criam direção.
    """
    for index, word in enumerate(words):
        if word != ARROW_WORD:
            continue
        left, right = index - 1, index + 1
        if left < 0 or right >= len(words):
            continue
        if left in token_indexes and right in token_indexes:
            return left, right
    return None


__all__ = [
    "CLEAR",
    "CLEAR_WORDS",
    "DIRECTION",
    "QUESTION",
    "SIGHTING",
    "classify_line",
    "find_direction_pair",
    "line_has_clear",
    "line_is_question",
]
