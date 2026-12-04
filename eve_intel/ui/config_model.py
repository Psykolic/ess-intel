"""Regras da janela de configuração (fase 4) — sem Qt.

O diálogo (`ui/config_dialog.py`) só desenha; tudo o que decide mora aqui:

- `ConfigDraft`: cópia **profunda** das prefs + linhas do vocabulário. Cancelar
  nunca toca as prefs vivas;
- `validate_draft`: problemas **bloqueantes** (`errors`) e avisos (`warnings`),
  conferidos contra o SDE local quando importado;
- `apply_draft`: ordem fixa para não deixar estado pela metade —
  valida → troca o home no banco (distâncias) → grava `prefs.json` → grava
  `vocabulary.yaml`. Falha na troca do home aborta antes de gravar arquivos;
- `discover_channels`: canais dos chatlogs **mais recentes** (pela data no
  nome do arquivo), com as contas que ouvem cada um.

Campos das prefs fora da janela, de propósito (ver `EXCLUDED_FIELDS`):
`dotlan_auto_import` (não existe importação automática; a importação é pela
CLI) e `vocabulary` (legado: a fonte é o `vocabulary.yaml`, editado na aba
Vocabulário).
"""

from __future__ import annotations

import copy
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Preferences
from ..config.defaults import (
    OVERLAY_HIDE_RANGE,
    OVERLAY_OPACITY_RANGE,
    VALID_LOG_LEVELS,
    VALID_MAP_MODES,
    VALID_OVERLAY_POSITIONS,
)
from ..intel.classifier import CLEAR_WORDS
from ..intel.vocabulary import Vocabulary

# campos com controle na janela (`ui/config_dialog.py`)
CONTROLLED_FIELDS = (
    "home_system",
    "min_jumps",
    "max_jumps",
    "sound_file",
    "channels",
    "log_folder",
    "map_mode",
    "reduced_motion",
    "expiry_minutes",
    "log_level",
    "overlay_enabled",
    "overlay_position",
    "overlay_hide_seconds",
    "overlay_opacity",
    "overlay_click_through",
    "overlay_screen",
    "theme",
)

# campo → motivo de não ter controle na janela
EXCLUDED_FIELDS: dict[str, str] = {
    "dotlan_auto_import": "não há importação automática; use --dotlan-import",
    "vocabulary": "legado: o vocabulário vive em vocabulary.yaml (aba Vocabulário)",
}

SOUND_EXTENSIONS = (".wav",)   # QSoundEffect toca WAV; mp3/ogg não


class ConfigError(ValueError):
    """Rascunho inválido (lista de problemas bloqueantes)."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass
class ConfigDraft:
    prefs: Preferences
    vocab_systems: list[tuple[str, str]] = field(default_factory=list)   # abreviação → sistema
    vocab_aliases: list[tuple[str, str]] = field(default_factory=list)   # gíria → palavra

    def vocabulary(self) -> Vocabulary:
        return Vocabulary.from_dict(
            {"systems": dict(self.vocab_systems), "aliases": dict(self.vocab_aliases)}
        )


@dataclass
class Validation:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    canonical_home: str | None = None   # nome do home como está no SDE

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass
class ApplyResult:
    prefs: Preferences
    vocabulary: Vocabulary
    home_changed: bool
    changed_fields: list[str]


# ---------------------------------------------------------------------- #


def draft_from(prefs: Preferences, vocabulary: Vocabulary) -> ConfigDraft:
    return ConfigDraft(
        prefs=copy.deepcopy(prefs),
        vocab_systems=sorted(vocabulary.systems.items()),
        vocab_aliases=sorted(vocabulary.aliases.items()),
    )


def _sde_names(conn: sqlite3.Connection | None) -> dict[str, str]:
    """nome em minúsculas → nome canônico (vazio se não há SDE)."""
    if conn is None:
        return {}
    rows = conn.execute("SELECT name FROM systems").fetchall()
    return {str(row[0]).lower(): str(row[0]) for row in rows}


def _known_channels(conn: sqlite3.Connection | None) -> set[str]:
    """Canais dos logs já registrados no banco (vazio se nenhum)."""
    if conn is None:
        return set()
    from ..db.repositories.logfiles import channels_in_use

    try:
        return set(channels_in_use(conn))
    except sqlite3.Error:
        return set()


def validate_draft(conn: sqlite3.Connection | None, draft: ConfigDraft) -> Validation:
    result = Validation()
    prefs = draft.prefs
    names = _sde_names(conn)

    # --- geral ------------------------------------------------------------ #
    home = (prefs.home_system or "").strip()
    if not home:
        result.errors.append("Home: informe o sistema home.")
    elif names:
        canonical = names.get(home.lower())
        if canonical is None:
            result.errors.append(f"Home: '{home}' não existe no SDE importado.")
        else:
            result.canonical_home = canonical
    else:
        result.warnings.append("Home: SDE não importado; o nome não pôde ser conferido.")
        result.canonical_home = home

    if prefs.min_jumps < 0:
        result.errors.append("Faixa: o mínimo não pode ser negativo.")
    if prefs.max_jumps < prefs.min_jumps:
        result.errors.append(
            f"Faixa: o máximo ({prefs.max_jumps}) é menor que o mínimo ({prefs.min_jumps})."
        )
    if prefs.expiry_minutes <= 0:
        result.errors.append("Expiração: precisa ser maior que zero minuto.")
    if prefs.map_mode not in VALID_MAP_MODES:
        result.errors.append(f"Mapa: modo '{prefs.map_mode}' desconhecido.")
    if prefs.log_level not in VALID_LOG_LEVELS:
        result.errors.append(f"Log: nível '{prefs.log_level}' desconhecido.")
    if prefs.overlay_position not in VALID_OVERLAY_POSITIONS:
        result.errors.append(f"Faixa de radar: posição '{prefs.overlay_position}' desconhecida.")
    low, high = OVERLAY_HIDE_RANGE
    if not low <= prefs.overlay_hide_seconds <= high:
        result.errors.append(f"Faixa de radar: tempo na tela fora de {low}–{high} s.")
    low, high = OVERLAY_OPACITY_RANGE
    if not low <= prefs.overlay_opacity <= high:
        result.errors.append(f"Faixa de radar: opacidade fora de {low}–{high}%.")

    if prefs.sound_file:
        sound = Path(prefs.sound_file)
        if not sound.is_file():
            result.errors.append(f"Som: arquivo não encontrado: {sound}")
        elif sound.suffix.lower() not in SOUND_EXTENSIONS:
            result.errors.append("Som: use um arquivo .wav (o Qt não toca mp3/ogg).")
    if prefs.log_folder and not Path(prefs.log_folder).is_dir():
        result.errors.append(f"Chatlogs: pasta não encontrada: {prefs.log_folder}")

    if any(not channel.strip() for channel in prefs.channels):
        result.errors.append("Canais: há um canal sem nome.")
    known = _known_channels(conn)
    if known:
        unknown = [c for c in prefs.channels if c.strip() and c.strip() not in known]
        if unknown:
            result.warnings.append(
                "Canais: nenhum log ativo com o nome exato "
                + ", ".join(f"'{c}'" for c in unknown)
                + " (maiúsculas contam); mensagens desses canais não existem para o filtro."
            )

    # --- vocabulário ------------------------------------------------------ #
    _validate_vocab_systems(draft.vocab_systems, names, result)
    _validate_aliases(draft.vocab_aliases, result)
    return result


def _validate_vocab_systems(
    rows: Iterable[tuple[str, str]], names: dict[str, str], result: Validation
) -> None:
    seen: dict[str, str] = {}
    for raw_key, raw_target in rows:
        key = (raw_key or "").strip()
        target = (raw_target or "").strip()
        label = f"Vocabulário '{key or '?'}'"
        if not key or not target:
            result.errors.append(f"{label}: abreviação e sistema são obrigatórios.")
            continue
        if any(char.isspace() for char in key):
            result.errors.append(f"{label}: a abreviação é uma palavra só (sem espaços).")
            continue
        folded = key.lower()
        if folded in seen:
            result.errors.append(f"{label}: abreviação repetida (já usada por '{seen[folded]}').")
            continue
        seen[folded] = key
        if folded in CLEAR_WORDS:
            result.errors.append(
                f"{label}: é palavra de 'clear' do classificador; escolha outra."
            )
            continue
        if not names:
            continue  # sem SDE: não há como conferir os sistemas
        canonical_target = names.get(target.lower())
        if canonical_target is None:
            result.errors.append(f"{label}: o sistema '{target}' não existe no SDE.")
            continue
        shadowed = names.get(folded)
        if shadowed is not None and shadowed != canonical_target:
            result.errors.append(
                f"{label}: é o nome do sistema {shadowed}; mapeá-la para "
                f"{canonical_target} esconderia o sistema real."
            )
        elif shadowed is not None:
            result.warnings.append(f"{label}: já é o nome exato do sistema (entrada redundante).")


def _validate_aliases(rows: Iterable[tuple[str, str]], result: Validation) -> None:
    seen: set[str] = set()
    for raw_key, raw_value in rows:
        key = (raw_key or "").strip()
        value = (raw_value or "").strip()
        if not key or not value:
            result.errors.append(f"Gíria '{key or '?'}': gíria e palavra são obrigatórias.")
            continue
        if key.lower() in seen:
            result.errors.append(f"Gíria '{key}': repetida.")
            continue
        seen.add(key.lower())


def apply_draft(
    conn: sqlite3.Connection | None,
    current: Preferences,
    draft: ConfigDraft,
    *,
    prefs_file: Path | str,
    vocabulary_file: Path | str,
) -> ApplyResult:
    """Aplica o rascunho na ordem segura; levanta `ConfigError` se inválido.

    Não altera `current`: devolve as prefs novas (o chamador as adota).
    """
    validation = validate_draft(conn, draft)
    if not validation.ok:
        raise ConfigError(validation.errors)

    new_prefs = copy.deepcopy(draft.prefs)
    if validation.canonical_home:
        new_prefs.home_system = validation.canonical_home
    new_prefs.channels = sorted({channel.strip() for channel in new_prefs.channels})
    new_prefs.vocabulary = copy.deepcopy(current.vocabulary)  # legado: intocado

    home_changed = new_prefs.home_system.lower() != (current.home_system or "").lower()
    if home_changed and conn is not None and _sde_names(conn):
        from ..sde.service import set_home

        set_home(conn, new_prefs, new_prefs.home_system)   # distâncias no banco
        conn.commit()

    new_prefs.save(prefs_file)
    vocabulary = draft.vocabulary()
    vocabulary.save(vocabulary_file)

    changed = [
        name
        for name in vars(new_prefs)
        if not name.startswith("_") and getattr(new_prefs, name) != getattr(current, name, None)
    ]
    return ApplyResult(
        prefs=new_prefs, vocabulary=vocabulary, home_changed=home_changed,
        changed_fields=changed,
    )


# ---------------------------------------------------------------------- #
# Descoberta de canais                                                    #
# ---------------------------------------------------------------------- #


@dataclass(frozen=True)
class ChannelInfo:
    name: str                       # chave do filtro (= `log_files.channel`)
    listeners: tuple[str, ...]      # contas que têm o canal aberto
    files: int
    last_seen: str                  # data do arquivo mais recente (do nome)


def discover_channels(folder: Path | str, *, limit: int = 400) -> list[ChannelInfo]:
    """Canais dos `limit` chatlogs mais recentes (pela data no nome do arquivo).

    O cliente grava `<Canal>_<AAAAMMDD>_<HHMMSS>[_<id>].txt`; ordenar pelo nome
    agruparia por canal, por isso a ordem é pela data extraída do nome.
    Leitura só do cabeçalho de cada arquivo (rápido, mas fora da thread da GUI).
    """
    from ..logs.discover import describe_file, iter_log_files, parse_filename

    target = Path(folder)
    if not target.is_dir():
        return []
    files = iter_log_files(target)
    files.sort(key=lambda path: (parse_filename(path)[1], path.name), reverse=True)

    grouped: dict[str, dict] = {}
    for path in files[: max(int(limit), 0)]:
        try:
            meta = describe_file(path)
        except OSError:
            continue
        name = meta.channel
        if not name:
            continue
        entry = grouped.setdefault(name, {"listeners": set(), "files": 0, "last": ""})
        if meta.listener:
            entry["listeners"].add(meta.listener)
        entry["files"] += 1
        stamp = parse_filename(path)[1]
        if stamp > entry["last"]:
            entry["last"] = stamp
    return [
        ChannelInfo(
            name=name,
            listeners=tuple(sorted(info["listeners"])),
            files=info["files"],
            last_seen=info["last"],
        )
        for name, info in sorted(grouped.items(), key=lambda item: item[0].lower())
    ]


__all__ = [
    "CONTROLLED_FIELDS",
    "EXCLUDED_FIELDS",
    "SOUND_EXTENSIONS",
    "ApplyResult",
    "ChannelInfo",
    "ConfigDraft",
    "ConfigError",
    "Validation",
    "apply_draft",
    "discover_channels",
    "draft_from",
    "validate_draft",
]
