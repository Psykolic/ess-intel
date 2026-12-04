"""Fabricas de chatlogs sintéticos (encoding UTF-16 LE como o cliente EVE)."""

from __future__ import annotations

from pathlib import Path

HEADER_LINES = [
    "\t-------------------------------------------------------------",
    "\tChannel ID:      'intel.neo'",
    "\tChannel Name:    'NEO Intel'",
    "\tListener:        Psykolic",
    "\tSession started: 2026.11.26 13:00:00",
    "\t-------------------------------------------------------------",
]


def build_chatlog(
    path: Path,
    *,
    lines: list[str] | None = None,
    encoding: str = "utf-16-le",
    header: list[str] | None = None,
    with_header: bool = True,
) -> Path:
    """Escreve um chatlog com cabeçalho + linhas, na codificação pedida."""
    body: list[str] = []
    if with_header:
        body.extend(HEADER_LINES if header is None else header)
    body.extend(
        lines
        if lines is not None
        else [
            "[ 2026.11.26 13:01:00 ] Asdrubous > JZV-F4 clear?",
            "[ 2026.11.26 13:02:00 ] Killer > JZV-F4 +3 neuts",
            "[ 2026.11.26 13:03:00 ] Dari > 7RM-N0 clr",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    write_lines(path, body, encoding)
    return path


def write_lines(path: Path, lines: list[str], encoding: str = "utf-16-le") -> None:
    text = "\n".join(lines) + "\n"
    if encoding == "utf-16-le":
        path.write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
    elif encoding == "utf-8":
        path.write_bytes(text.encode("utf-8"))
    elif encoding == "utf-8-sig":
        path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    elif encoding == "utf-16-be":
        path.write_bytes(b"\xfe\xff" + text.encode("utf-16-be"))
    else:
        path.write_text(text, encoding=encoding)
