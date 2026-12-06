"""Descoberta dos chatlogs do EVE.

Layout Windows:
    %USERPROFILE%\\Documents\\EVE\\logs\\Chatlogs\\<canal>_<ouvinte>_<timestamp>.txt

Regras da especificação:
- descobrir a pasta Documentos do Windows e permitir ajuste manual;
- uma pasta compartilhada pode conter arquivos de diversas contas;
- identificar sessão, canal e observador **pelo arquivo e pelo cabeçalho** — o
  nome do arquivo é ambíguo (canal e ouvinte contêm espaços/_ ), então o
  cabeçalho manda; o nome só sugere.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from .models import LogFileMeta, SessionHeader

CHATLOGS_RELATIVE = ("Documents", "EVE", "logs", "Chatlogs")
# FOLDERID_Documents (known folder do Windows) — Documentos redirecionado
# (OneDrive, política de domínio) ou localizado (ex.: "Documentos").
FOLDERID_DOCUMENTS = "FDD39AD0-238F-46AF-ADB4-6C85480369C7"
# sufixo _AAAAMMDDHHMMSS antes de .txt
TIMESTAMP_SUFFIX = re.compile(r"_(?P<stamp>\d{14})$")

CHANNEL_ID_LINE = re.compile(r"^\s*Channel ID:\s*(?P<value>.*?)\s*$")
CHANNEL_NAME_LINE = re.compile(r"^\s*Channel Name:\s*(?P<value>.*?)\s*$")
LISTENER_LINE = re.compile(r"^\s*Listener:\s*(?P<value>.*?)\s*$")
SESSION_STARTED_LINE = re.compile(r"^\s*Session started:\s*(?P<value>.*?)\s*$")
SEPARATOR_LINE = re.compile(r"^-{10,}\s*$")
EVE_TIME = "%Y.%m.%d %H:%M:%S"


def default_chatlogs_dir() -> Path | None:
    """Pasta de chatlogs do cliente EVE no Windows (None se não existir).

    Documentos pode estar redirecionado/localizado (OneDrive, pt-BR); a known
    folder do Windows manda, e `OneDrive\\Documentos` cobre o caso em que o
    cliente segue o nome localizado sem a known folder.
    """
    home = Path.home()
    documents = _documents_dir_from_known_folder()
    candidates: list[Path] = []
    if documents is not None:
        candidates.append(documents)
    candidates.extend(
        (
            home / "Documents",
            # alguns clientes usam OneDrive/redirecionamento de Documentos
            home / "OneDrive" / "Documents",
            home / "OneDrive" / "Documentos",
        )
    )
    for base in candidates:
        candidate = base / "EVE" / "logs" / "Chatlogs"
        if candidate.is_dir():
            return candidate
    return home / "Documents" / "EVE" / "logs" / "Chatlogs"


def _documents_dir_from_known_folder() -> Path | None:
    """Documentos do Windows via `SHGetKnownFolderPath` (None fora do Windows)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        import uuid
        from ctypes import wintypes
    except ImportError:
        return None

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    raw = uuid.UUID(FOLDERID_DOCUMENTS)
    guid = _GUID(
        raw.time_low,
        raw.time_mid,
        raw.time_hi_version,
        (ctypes.c_ubyte * 8)(*raw.bytes[8:]),
    )
    try:
        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        path = ctypes.c_wchar_p()
        result = shell32.SHGetKnownFolderPath(
            ctypes.byref(guid), 0, None, ctypes.byref(path)
        )
        try:
            if result != 0 or not path.value:
                return None
            return Path(path.value)
        finally:
            # o chamador é dono da memória devolvida, mesmo em HRESULT de erro
            if path.value is not None:
                ole32.CoTaskMemFree(ctypes.cast(path, ctypes.c_void_p))
    except (AttributeError, OSError, TypeError, ValueError, ctypes.ArgumentError):
        return None


def eve_clock_now() -> datetime:
    """Agora na hora do EVE (UTC, ingênuo) — a mesma base do cabeçalho do log.

    "Session started" é gravado em hora do EVE; comparar com `datetime.now()`
    local (ex.: UTC-3) faria sessões das últimas horas parecerem posteriores à
    abertura do app e o histórico seria relido (com som).
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_eve_timestamp(raw: str) -> datetime | None:
    """Converte '2026.11.18 12:01:30' em datetime (ingênuo, hora local do EVE)."""
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw, EVE_TIME)
    except ValueError:
        return None


def parse_filename(path: Path) -> tuple[str, str]:
    """(sugestão de nome, timestamp) do nome do arquivo.

    `sugestão` é tudo antes do último `_<14 dígitos>` (sem separar canal de
    ouvinte — o cabeçalho resolve); pode vir vazio.
    """
    stem = path.stem
    match = TIMESTAMP_SUFFIX.search(stem)
    if match:
        return stem[: match.start()], match.group("stamp")
    return stem, ""


def strip_quotes(value: str) -> str:
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def parse_header_block(lines: list[str]) -> SessionHeader | None:
    """Extrai o cabeçalho de sessão das primeiras linhas do arquivo.

    Retorna None se o arquivo não tem cabeçalho reconhecível. O EVE escreve o
    cabeçalho no topo; uma sessão nova reescreve o bloco no meio do arquivo, que
    o tailer trata como fronteira.
    """
    fields: dict[str, str] = {}
    started_at: datetime | None = None

    for line in lines[:64]:
        for pattern, key in (
            (CHANNEL_ID_LINE, "channel_id"),
            (CHANNEL_NAME_LINE, "channel_name"),
            (LISTENER_LINE, "listener"),
            (SESSION_STARTED_LINE, "started_raw"),
        ):
            match = pattern.match(line)
            if not match:
                continue
            fields[key] = strip_quotes(match.group("value"))
            if key == "started_raw":
                started_at = parse_eve_timestamp(fields[key])
            break

        if (
            "channel_id" in fields
            and "listener" in fields
            and (SEPARATOR_LINE.match(line.strip()) or "started_raw" in fields)
        ):
            break

    if not fields:
        return None
    if not {"channel_id", "listener", "started_raw"} <= set(fields):
        # bloco incompleto (coleta incremental do tailer): ainda não é sessão
        return None

    return SessionHeader(
        channel_id=fields.get("channel_id", ""),
        channel_name=fields.get("channel_name", ""),
        listener=fields.get("listener", ""),
        session_started_raw=fields.get("started_raw", ""),
        started_at=started_at,
    )


def iter_log_files(folder: Path | str) -> list[Path]:
    """Arquivos .txt do diretório (sem recursão), ordenados por nome.

    O nome termina em `_AAAAMMDDHHMMSS`, então a ordem alfabética já é
    cronológica — e é estável, ao contrário de mtime (arquivos criados no mesmo
    segundo trocariam de lugar entre execuções).
    """
    folder = Path(folder)
    if not folder.is_dir():
        return []
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".txt"]
    return sorted(files, key=lambda p: p.name)


def read_prefix(path: Path, max_bytes: int = 8192) -> bytes:
    """Primeiros bytes de um arquivo (para detectar encoding e cabeçalho)."""
    with open(path, "rb") as handle:
        return handle.read(max_bytes)


def detect_encoding(raw: bytes) -> str:
    """Detecta a codificação pelos primeiros bytes (delega ao tailer)."""
    from .tailer import detect_encoding as _detect

    return _detect(raw)


def decode_prefix(raw: bytes, encoding: str) -> list[str]:
    """Decodifica o prefixo em linhas (perdendo o BOM)."""
    text = _decode(raw, encoding)
    return text.splitlines()


def _decode(raw: bytes, encoding: str) -> str:
    if encoding in ("utf-16-le", "utf-16-be") and raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raw = raw[2:]
    return raw.decode(encoding, errors="replace")


def describe_file(path: Path, encoding: str | None = None) -> LogFileMeta:
    """Metadados completos: nome + cabeçalho (encoding detectado se não informado)."""
    raw = read_prefix(path)
    if encoding is None:
        encoding = detect_encoding(raw)
    lines = decode_prefix(raw, encoding)
    header = parse_header_block(lines)
    hint, _stamp = parse_filename(path)

    if header is not None:
        meta = LogFileMeta(
            path=path,
            channel_id=header.channel_id,
            channel_name=header.channel_name,
            listener=header.listener,
            session_started_raw=header.session_started_raw,
            session_id=header.session_id,
            started_at=header.started_at,
            encoding=encoding,
            size_bytes=path.stat().st_size,
            name_hint=hint,
        )
        return meta

    return LogFileMeta(
        path=path,
        channel_id="",
        channel_name="",
        listener="",
        session_started_raw=_stamp,
        session_id=f"arquivo|{path.name}",
        started_at=None,
        encoding=encoding,
        size_bytes=path.stat().st_size,
        name_hint=hint,
    )
