"""Vocabulário configurável de intel (especificação, seção 3, passo 3).

O vocabulário mora em `<dados>/vocabulary.yaml` (editável à mão; editor na
janela de configuração chega na fase 4) e cobre:

- `systems`: token/abreviação → nome canônico do sistema
  (ex.: `f4: JZV-F4`, `jzv: JZV-F4`);
- `aliases`: gíria → palavra canônica (ex.: `red: hostil`) — documentação do
  canal, disponível para o classificador e o futuro editor.

Regras de carga (mesmas preferências): arquivo ausente → defaults; YAML
inválido → defaults com aviso no log (nada é sobrescrito sem `save`).
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..config.defaults import DEFAULT_VOCABULARY
from ..utils.logging import get_logger

log = get_logger("intel.vocab")

VOCABULARY_FILENAME = "vocabulary.yaml"


@dataclass(frozen=True)
class Vocabulary:
    """Mapas token→sistema e alias→palavra (chaves em minúsculas)."""

    systems: Mapping[str, str] = field(default_factory=dict)
    aliases: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, object] | None) -> Vocabulary:
        """Constrói tolerante: formato inesperado → campo vazio."""
        data = data or {}
        systems_raw = data.get("systems") if isinstance(data, Mapping) else None
        aliases_raw = data.get("aliases") if isinstance(data, Mapping) else None
        systems = _clean_str_map(systems_raw)
        aliases = _clean_str_map(aliases_raw)
        return cls(systems=systems, aliases=aliases)

    @classmethod
    def defaults(cls) -> Vocabulary:
        return cls.from_dict(DEFAULT_VOCABULARY)

    @classmethod
    def load_or_seed(cls, path: Path | str, seed: Mapping[str, object] | None = None) -> Vocabulary:
        """Carrega o YAML; se ausente e houver `seed`, migra uma vez e grava.

        `seed` é o dicionário `vocabulary` das preferências (formato anterior);
        depois da migração o YAML é a fonte única.
        """
        target = Path(path)
        if target.exists():
            return cls.load(target)
        vocabulary = cls.from_dict(seed) if seed else cls.defaults()
        if vocabulary.systems or vocabulary.aliases:
            vocabulary.save(target)
            log.info("vocabulary.yaml criado a partir das preferências: %s", target)
        return vocabulary

    @classmethod
    def load(cls, path: Path | str) -> Vocabulary:
        """Carrega do YAML; ausente/corrompido → defaults."""
        target = Path(path)
        if not target.exists():
            return cls.defaults()
        try:
            data = yaml.safe_load(target.read_text(encoding="utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            log.warning("vocabulary.yaml inválido (%s); usando defaults", exc)
            return cls.defaults()
        if data is None:
            return cls.defaults()
        if not isinstance(data, dict):
            log.warning("vocabulary.yaml não é um mapa; usando defaults")
            return cls.defaults()
        return cls.from_dict(data)

    def save(self, path: Path | str) -> Path:
        """Grava o YAML de forma atômica (tmp + `os.replace`), como as prefs.

        Um `--process-logs` lendo o arquivo ao mesmo tempo vê o antigo ou o
        novo, nunca um pela metade. Comentários feitos à mão não sobrevivem.
        """
        import os
        import tempfile

        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "systems": dict(self.systems),
            "aliases": dict(self.aliases),
        }
        text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=target.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            with suppress(OSError):
                os.unlink(tmp_name)
            raise
        return target

    # ------------------------------------------------------------------ #
    # Consulta                                                            #
    # ------------------------------------------------------------------ #

    def canonical_token(self, token: str) -> str:
        """Token → nome canônico se conhecido; o próprio token caso contrário."""
        key = token.strip().lower()
        return self.systems.get(key, token).strip()

    def canonical_word(self, word: str) -> str:
        """Palavra gíria → palavra canônica (aliases); senão ela mesma."""
        key = word.strip().lower()
        return self.aliases.get(key, word).strip()


def _clean_str_map(raw: object) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    clean: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        key = key.strip().lower()
        value = value.strip()
        if key and value:
            clean[key] = value
    return clean


# ---------------------------------------------------------------------- #
# Resolução contra o SDE importado                                        #
# ---------------------------------------------------------------------- #


@dataclass(frozen=True)
class Resolution:
    """Resultado de resolver um token em sistemas."""

    system_id: int | None
    system_name: str | None
    candidates: tuple[str, ...] = ()   # nomes candidatos (para revisão)
    ambiguous: bool = False            # 2+ candidatos → som suprimido
    unresolved: bool = False           # nenhum candidato


class SystemResolver:
    """Resolve tokens de sistemas usando os nomes do SDE + o vocabulário.

    Ordem: nome exato (após canon do vocabulário) → prefixo inequívoco.
    Prefixo com 2+ candidatos = ambíguo (evidência mantida, som suprimido).
    """

    def __init__(
        self,
        names: Mapping[str, int],
        vocabulary: Vocabulary | None = None,
    ):
        # chave de busca em minúsculas; `_display` guarda o nome como está no SDE
        self._names = {str(name).lower(): int(system_id) for name, system_id in names.items()}
        self._display = {str(name).lower(): str(name) for name in names}
        self._vocabulary = vocabulary or Vocabulary.defaults()

    @classmethod
    def from_connection(cls, conn, vocabulary: Vocabulary | None = None) -> SystemResolver:
        """Constrói a partir das colunas `systems` do banco."""
        from ..db.repositories.systems import list_systems

        names = {system.name: system.system_id for system in list_systems(conn)}
        return cls(names, vocabulary)

    @property
    def is_ready(self) -> bool:
        """True se há sistemas importados para resolver."""
        return bool(self._names)

    def resolve(self, token: str) -> Resolution:
        canonical = self._vocabulary.canonical_token(token)
        if not canonical:
            return Resolution(None, None, unresolved=True)

        key = canonical.lower()
        exact_id = self._names.get(key)
        if exact_id is not None:
            return Resolution(exact_id, self._display[key])

        candidates = [name for name in self._names if name.startswith(key)]
        if len(candidates) == 1:
            name = candidates[0]
            return Resolution(self._names[name], self._display[name])
        if candidates:
            return Resolution(
                None,
                None,
                candidates=tuple(self._display[name] for name in candidates),
                ambiguous=True,
            )
        return Resolution(None, None, unresolved=True)
