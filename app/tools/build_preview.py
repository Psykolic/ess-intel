#!/usr/bin/env python3
"""Monta o zip de prévia do ESS-Intel só com o que o programa usa.

Regra do dono (05/12/2026): pacote = arquivos indispensáveis + README; nada de
desenvolvimento. A lista vem do grafo de imports (AST) a partir de
``ess_intel/__main__.py``, mais as fontes (com licenças), o lançador e o README.

O lançador é sempre ``app/launcher/ESS-Intel.pyw`` e vai para a raiz do pacote
(``ESS-Intel-preview/ESS-Intel.pyw``) — nunca um ``.bat``/``.cmd``.

Uso: python app/tools/build_preview.py SAIDA.zip --readme README.txt
"""

from __future__ import annotations

import argparse
import ast
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOTS = (REPO / "app", REPO / "ess", REPO / "intel")
ENTRY = REPO / "app" / "ess_intel" / "__main__.py"
LAUNCHER = REPO / "app" / "launcher" / "ESS-Intel.pyw"
PACKAGE_NAME = "ESS-Intel-preview"

# Dados lidos em runtime por caminho relativo ao módulo (o grafo de imports só
# acha `.py`). Lista de inclusão explícita: nada de varrer a árvore.
DATA_FILES = (
    REPO / "intel" / "eve_intel" / "db" / "schema.sql",
    REPO / "intel" / "eve_intel" / "ui" / "assets" / "check.svg",
    REPO / "intel" / "eve_intel" / "ui" / "assets" / "check-on-accent.svg",
    REPO / "intel" / "eve_intel" / "ui" / "assets" / "arrow-up.svg",
    REPO / "intel" / "eve_intel" / "ui" / "assets" / "arrow-down.svg",
)


def _resolve(module: str) -> Path | None:
    parts = module.split(".")
    for root in ROOTS:
        base = root.joinpath(*parts)
        if base.with_suffix(".py").is_file():
            return base.with_suffix(".py")
        if (base / "__init__.py").is_file():
            return base / "__init__.py"
    return None


def _package_of(path: Path) -> list[str]:
    """Pacote que contém ``path`` (para resolver imports relativos)."""
    for root in ROOTS:
        if root in path.parents:
            return list(path.relative_to(root).parts[:-1])
    return []


def import_closure(entry: Path = ENTRY) -> set[Path]:
    """Todo módulo do repositório alcançável por import a partir de ``entry``."""
    seen: set[Path] = set()
    todo = [entry]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        pkg = _package_of(path)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = pkg[:len(pkg) - node.level + 1] if node.level > 1 else pkg
                    module = ".".join(base + ([node.module] if node.module else []))
                else:
                    module = node.module or ""
                names = [module] + [f"{module}.{alias.name}" for alias in node.names]
            for name in names:
                parts = name.split(".")
                for i in range(1, len(parts) + 1):
                    found = _resolve(".".join(parts[:i]))
                    if found is not None and found not in seen:
                        todo.append(found)
    return seen


def _arc(path: Path) -> str:
    """Caminho do arquivo dentro do zip (``app/...``, ``ess/...``, ``intel/...``)."""
    root = next(r for r in ROOTS if r in path.parents)
    return f"{root.name}/{path.relative_to(root).as_posix()}"


def package_files() -> list[tuple[Path, str]]:
    """(arquivo no disco, caminho no zip) — código alcançável + dados + fontes."""
    files = []
    for path in sorted(import_closure()):
        files.append((path, _arc(path)))
    for path in DATA_FILES:
        files.append((path, _arc(path)))
    fonts = REPO / "app" / "ess_intel" / "assets" / "fonts"
    for path in sorted(fonts.iterdir()):
        if path.suffix in (".ttf", ".txt"):
            files.append((path, f"app/{path.relative_to(REPO / 'app').as_posix()}"))
    return files


def build(out: Path, readme: Path) -> list[str]:
    names = []
    entries = package_files() + [(readme, "README.txt"), (LAUNCHER, LAUNCHER.name)]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, arc in entries:
            zf.write(path, f"{PACKAGE_NAME}/{arc}")
            names.append(arc)
    return names


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--readme", type=Path, required=True)
    args = parser.parse_args(argv)
    names = build(args.out, args.readme)
    print(f"{args.out}: {len(names)} arquivos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
