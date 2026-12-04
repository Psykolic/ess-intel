"""Preferencias locais do aplicativo.

Fonte unica de verdade: `prefs.json` no diretorio de dados (editavel a mao).
Regras da especificacao:

- primeira execucao cria as preferencias locais com os defaults;
- load tolerante: arquivo ausente -> defaults; JSON corrompido -> backup + defaults;
- chaves desconhecidas (de versoes futuras) sao ignoradas; chaves ausentes recebem
  o valor padrao;
- save e atomico (tmp + os.replace) para nao corromper em crash/queda do jogo.
"""

from __future__ import annotations

import json
import os
import tempfile
from contextlib import suppress
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .defaults import (
    DEFAULT_CHANNELS,
    DEFAULT_EXPIRY_MINUTES,
    DEFAULT_HOME_SYSTEM,
    DEFAULT_LOG_FOLDER,
    DEFAULT_LOG_LEVEL,
    DEFAULT_MAP_MODE,
    DEFAULT_MAX_JUMPS,
    DEFAULT_MIN_JUMPS,
    DEFAULT_OVERLAY_CLICK_THROUGH,
    DEFAULT_OVERLAY_ENABLED,
    DEFAULT_OVERLAY_HIDE_SECONDS,
    DEFAULT_OVERLAY_OPACITY,
    DEFAULT_OVERLAY_POSITION,
    DEFAULT_OVERLAY_SCREEN,
    DEFAULT_REDUCED_MOTION,
    DEFAULT_SOUND_FILE,
    DEFAULT_THEME,
    DEFAULT_VOCABULARY,
    DOTLAN_AUTO_IMPORT,
    OVERLAY_HIDE_RANGE,
    OVERLAY_OPACITY_RANGE,
    PREFS_SCHEMA_VERSION,
    VALID_LOG_LEVELS,
    VALID_MAP_MODES,
    VALID_OVERLAY_POSITIONS,
    VALID_THEMES,
)


class PreferencesError(ValueError):
    """Erro de validacao das preferencias."""


@dataclass
class Preferences:
    """Preferencias editaveis na janela de configuracao."""

    home_system: str = DEFAULT_HOME_SYSTEM
    min_jumps: int = DEFAULT_MIN_JUMPS
    max_jumps: int = DEFAULT_MAX_JUMPS
    channels: list[str] = field(default_factory=lambda: list(DEFAULT_CHANNELS))
    log_folder: str | None = DEFAULT_LOG_FOLDER
    sound_file: str | None = DEFAULT_SOUND_FILE
    map_mode: str = DEFAULT_MAP_MODE
    reduced_motion: bool = DEFAULT_REDUCED_MOTION
    expiry_minutes: int = DEFAULT_EXPIRY_MINUTES
    theme: str = DEFAULT_THEME
    log_level: str = DEFAULT_LOG_LEVEL
    dotlan_auto_import: bool = DOTLAN_AUTO_IMPORT
    vocabulary: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_VOCABULARY))
    overlay_enabled: bool = DEFAULT_OVERLAY_ENABLED
    overlay_position: str = DEFAULT_OVERLAY_POSITION
    overlay_hide_seconds: int = DEFAULT_OVERLAY_HIDE_SECONDS
    overlay_opacity: int = DEFAULT_OVERLAY_OPACITY
    overlay_click_through: bool = DEFAULT_OVERLAY_CLICK_THROUGH
    overlay_screen: str = DEFAULT_OVERLAY_SCREEN

    # ------------------------------------------------------------------ #
    # Serializacao                                                       #
    # ------------------------------------------------------------------ #

    def to_json_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["schema_version"] = PREFS_SCHEMA_VERSION
        return data

    @classmethod
    def from_json_dict(cls, data: dict[str, Any]) -> Preferences:
        known = {f.name for f in fields(cls)}
        kwargs: dict[str, Any] = {}

        for f in fields(cls):
            if f.name not in data:
                continue  # ausente -> default do dataclass
            raw = data[f.name]
            try:
                kwargs[f.name] = _coerce(f.name, f.type, raw)
            except (TypeError, ValueError):
                kwargs[f.name] = getattr(cls(), f.name)  # valor invalido -> default

        # data["schema_version"] e chaves futuras sao ignoradas deliberadamente
        _ = known
        return cls(**kwargs)

    def save(self, path: Path | str) -> Path:
        """Grava atomicamente; valida antes. Retorna o caminho escrito."""
        self.validate()
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)

        payload = json.dumps(self.to_json_dict(), indent=2, ensure_ascii=False)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=target.name, suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            with suppress(OSError):
                os.unlink(tmp_name)
            raise
        return target

    # ------------------------------------------------------------------ #
    # Load                                                               #
    # ------------------------------------------------------------------ #

    @classmethod
    def load(cls, path: Path | str) -> Preferences:
        """Carrega do disco; cria com defaults se ausente; recupera se corrompido."""
        target = Path(path)
        if not target.exists():
            prefs = cls()
            prefs.save(target)
            return prefs

        try:
            raw = target.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup = target.with_name(f"{target.name}.corrompido-{stamp}")
            with suppress(OSError):
                target.replace(backup)
            prefs = cls()
            prefs.save(target)
            prefs._recovered_from = backup  # type: ignore[attr-defined]
            prefs._recovered_error = str(exc)  # type: ignore[attr-defined]
            return prefs

        if not isinstance(data, dict):
            return cls()

        prefs = cls.from_json_dict(data)
        if prefs.is_valid():
            return prefs
        # valores semanticamente invalos (ex.: faixa invertida): defaults
        return cls()

    # ------------------------------------------------------------------ #
    # Validacao                                                          #
    # ------------------------------------------------------------------ #

    def is_valid(self) -> bool:
        """True se as preferencias passam na validacao semantica."""
        try:
            self.validate()
        except PreferencesError:
            return False
        return True

    def validate(self) -> None:
        """Levanta PreferencesError com todos os problemas encontrados."""
        problems: list[str] = []

        if not isinstance(self.home_system, str) or not self.home_system.strip():
            problems.append("home_system: nome do sistema home nao pode ser vazio")
        if self.min_jumps < 0:
            problems.append(f"min_jumps: {self.min_jumps} < 0")
        if self.max_jumps < self.min_jumps:
            problems.append(
                f"max_jumps: {self.max_jumps} < min_jumps ({self.min_jumps})"
            )
        if self.expiry_minutes <= 0:
            problems.append(f"expiry_minutes: {self.expiry_minutes} <= 0")
        if self.map_mode not in VALID_MAP_MODES:
            problems.append(
                f"map_mode: '{self.map_mode}' fora de {list(VALID_MAP_MODES)}"
            )
        if self.theme not in VALID_THEMES:
            problems.append(f"theme: '{self.theme}' fora de {list(VALID_THEMES)}")
        if self.log_level not in VALID_LOG_LEVELS:
            problems.append(
                f"log_level: '{self.log_level}' fora de {list(VALID_LOG_LEVELS)}"
            )
        if not isinstance(self.channels, list) or not all(
            isinstance(c, str) for c in self.channels
        ):
            problems.append("channels: deve ser lista de strings")
        if not isinstance(self.vocabulary, dict):
            problems.append("vocabulary: deve ser objeto")
        if self.overlay_position not in VALID_OVERLAY_POSITIONS:
            problems.append(
                f"overlay_position: '{self.overlay_position}' fora de "
                f"{list(VALID_OVERLAY_POSITIONS)}"
            )
        low, high = OVERLAY_HIDE_RANGE
        if not low <= self.overlay_hide_seconds <= high:
            problems.append(
                f"overlay_hide_seconds: {self.overlay_hide_seconds} fora de {low}..{high}"
            )
        low, high = OVERLAY_OPACITY_RANGE
        if not low <= self.overlay_opacity <= high:
            problems.append(f"overlay_opacity: {self.overlay_opacity} fora de {low}..{high}")

        for path_value in (self.log_folder, self.sound_file):
            if path_value and not Path(path_value).exists():
                # ausencia de pasta/som nao impede o app; apenas registrada
                continue

        if problems:
            raise PreferencesError("; ".join(problems))


# ---------------------------------------------------------------------- #
# Coercao de tipos                                                        #
# ---------------------------------------------------------------------- #

_INT_FIELDS = {
    "min_jumps", "max_jumps", "expiry_minutes", "overlay_hide_seconds", "overlay_opacity",
}
_BOOL_FIELDS = {
    "reduced_motion", "dotlan_auto_import", "overlay_enabled", "overlay_click_through",
}
_LIST_FIELDS = {"channels"}


def _coerce(name: str, type_hint: Any, raw: Any) -> Any:
    if raw is None:
        return None
    if name in _INT_FIELDS:
        return int(raw)
    if name in _BOOL_FIELDS:
        return bool(raw)
    if name in _LIST_FIELDS:
        if isinstance(raw, (list, tuple)):
            return [str(item) for item in raw]
        raise TypeError(f"{name} deve ser lista")
    if name in ("home_system", "map_mode", "theme", "log_level", "overlay_position",
                "overlay_screen"):
        return str(raw)
    if name == "vocabulary":
        if isinstance(raw, dict):
            return raw
        raise TypeError("vocabulary deve ser objeto")
    return raw
