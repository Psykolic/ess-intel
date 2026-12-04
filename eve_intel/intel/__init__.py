"""Pipeline de intel: parser, classificador, vocabulário e persistência.

Importação preguiçosa como em `logs`/`sde`/`map`: só o que não depende de
banco entra eager (`models`, `parser` puxa `logs.discover`/Qt-free,
`classifier`, `vocabulary`). `processor` importa repositórios do banco e entra
sob demanda — um import circular novo aqui é o primeiro suspeito.
"""

from .models import (
    CLEAR,
    DIRECTION,
    MENTION_CLASSES,
    QUESTION,
    SIGHTING,
    ChatMessage,
    DraftMention,
    IntelEvent,
    ProcessResult,
    ResolvedMention,
)

__all__ = [
    "CLEAR",
    "DIRECTION",
    "MENTION_CLASSES",
    "QUESTION",
    "SIGHTING",
    "ChatMessage",
    "DraftMention",
    "IntelEvent",
    "ProcessResult",
    "ResolvedMention",
    "parse_chat_line",
    "extract_draft_mentions",
    "normalize_text",
    "classify_line",
    "Vocabulary",
    "SystemResolver",
    "IntelProcessor",
    "ProcessingStats",
    "AlertPlan",
    "AlertPolicy",
    "AlertRecord",
    "plan_alerts",
    "choose_sound",
    "SystemIntelState",
    "system_states",
]

_LAZY = {
    "parse_chat_line": ("eve_intel.intel.parser", "parse_chat_line"),
    "extract_draft_mentions": ("eve_intel.intel.parser", "extract_draft_mentions"),
    "normalize_text": ("eve_intel.intel.parser", "normalize_text"),
    "classify_line": ("eve_intel.intel.classifier", "classify_line"),
    "Vocabulary": ("eve_intel.intel.vocabulary", "Vocabulary"),
    "SystemResolver": ("eve_intel.intel.vocabulary", "SystemResolver"),
    "IntelProcessor": ("eve_intel.intel.processor", "IntelProcessor"),
    "ProcessingStats": ("eve_intel.intel.processor", "ProcessingStats"),
    "AlertPlan": ("eve_intel.intel.alerts", "AlertPlan"),
    "AlertPolicy": ("eve_intel.intel.alerts", "AlertPolicy"),
    "AlertRecord": ("eve_intel.intel.alerts", "AlertRecord"),
    "plan_alerts": ("eve_intel.intel.alerts", "plan_alerts"),
    "choose_sound": ("eve_intel.intel.alerts", "choose_sound"),
    "SystemIntelState": ("eve_intel.intel.state", "SystemIntelState"),
    "system_states": ("eve_intel.intel.state", "system_states"),
}


def __getattr__(name: str):
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    module = importlib.import_module(target[0])
    return getattr(module, target[1])


def __dir__() -> list[str]:
    return sorted(__all__)
