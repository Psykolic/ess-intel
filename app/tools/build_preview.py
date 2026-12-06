#!/usr/bin/env python3
"""Monta o zip de prévia ou de release do ESS-Intel só com o que o programa usa.

Regra do dono (05/12/2026): pacote = arquivos indispensáveis + README; nada de
desenvolvimento. A lista vem do grafo de imports (AST) a partir de
``ess_intel/__main__.py``, mais as fontes (com licenças), o lançador e o README.

O lançador é sempre ``app/launcher/ESS-Intel.pyw`` e vai para a raiz do pacote
(``ESS-Intel-preview/ESS-Intel.pyw``) — nunca um ``.bat``/``.cmd``.

No modo de release (``--release VERSAO``) a pasta raiz é ``ESS-Intel-VERSAO``,
o README é ``app/release/LEIA-ME.txt`` (gravado no zip com CRLF, para abrir bem
no Bloco de Notas do Windows) e entram também os módulos do intel alcançáveis
pela CLI (``python -m eve_intel``), inclusive o zKill, que o app avulso usa.
A versão é só números separados por ponto, com sufixo opcional ``-rc.N`` ou
``-beta.N`` (ex.: ``9.0.0``, ``9.0.0-rc.1``); a raiz nunca termina em ponto.

Uso: python app/tools/build_preview.py SAIDA.zip --readme README.txt
     python app/tools/build_preview.py SAIDA.zip --release 9.0.0
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOTS = (REPO / "app", REPO / "ess", REPO / "intel")
ENTRY = REPO / "app" / "ess_intel" / "__main__.py"
INTEL_ENTRY = REPO / "intel" / "eve_intel" / "__main__.py"
LAUNCHER = REPO / "app" / "launcher" / "ESS-Intel.pyw"
PACKAGE_NAME = "ESS-Intel-preview"
RELEASE_README = REPO / "app" / "release" / "LEIA-ME.txt"
# A CLI do intel importa estes dois só pela fachada preguiçosa de ``zkill``
# (strings em ``__getattr__``): o AST não os alcança, mas o avulso precisa deles.
RELEASE_EXTRA_MODULES = ("eve_intel.zkill.client", "eve_intel.zkill.processor")
VERSION_RE = re.compile(r"^\d+\.\d+(?:\.\d+)*(?:-(?:rc|beta)\.\d+)?$")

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


def import_closure(entry: Path = ENTRY, *extra_entries: Path) -> set[Path]:
    """Todo módulo do repositório alcançável por import a partir de ``entry``."""
    seen: set[Path] = set()
    todo = [entry, *extra_entries]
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


def package_files(release: bool = False) -> list[tuple[Path, str]]:
    """(arquivo no disco, caminho no zip) — código alcançável + dados + fontes."""
    if release:
        # Os módulos preguiçosos do zKill entram como entradas do grafo (não só
        # como arquivos soltos): assim as dependências deles também são seguidas.
        extra = []
        for module in RELEASE_EXTRA_MODULES:
            found = _resolve(module)
            if found is None:
                raise FileNotFoundError(f"módulo do pacote não encontrado: {module}")
            extra.append(found)
        closure = import_closure(ENTRY, INTEL_ENTRY, *extra)
    else:
        closure = import_closure()
    files = []
    for path in sorted(closure):
        files.append((path, _arc(path)))
    for path in DATA_FILES:
        files.append((path, _arc(path)))
    fonts = REPO / "app" / "ess_intel" / "assets" / "fonts"
    for path in sorted(fonts.iterdir()):
        if path.suffix in (".ttf", ".txt"):
            files.append((path, f"app/{path.relative_to(REPO / 'app').as_posix()}"))
    return files


def release_package_name(version: str) -> str:
    """``ESS-Intel-9.0.0``; recusa versão vazia, com barras/espaços ou sufixo torto."""
    if not VERSION_RE.fullmatch(version):
        raise ValueError(f"versão inválida para o pacote de release: {version!r}")
    return f"ESS-Intel-{version}"


def _crlf_text(path: Path) -> str:
    """Texto com fim de linha CRLF (o Bloco de Notas do Windows mostra bem)."""
    return "".join(f"{line}\r\n" for line in path.read_text(encoding="utf-8").splitlines())


def build(out: Path, readme: Path, package_name: str = PACKAGE_NAME,
          *, release: bool = False) -> list[str]:
    names = []
    entries = (package_files(release=release)
               + [(readme, "README.txt" if not release else "LEIA-ME.txt"),
                  (LAUNCHER, LAUNCHER.name)])
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, arc in entries:
            if release and arc == "LEIA-ME.txt":
                zf.writestr(f"{package_name}/{arc}", _crlf_text(path).encode("utf-8"))
            else:
                zf.write(path, f"{package_name}/{arc}")
            names.append(arc)
    return names


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--readme", type=Path)
    parser.add_argument("--release", metavar="VERSAO",
                        help="pacote de release ESS-Intel-VERSAO (LEIA-ME.txt como README)")
    args = parser.parse_args(argv)
    release = args.release is not None
    if release:
        if args.readme is not None:
            parser.error("--readme não é permitido no modo --release: usa LEIA-ME.txt")
        try:
            package_name = release_package_name(args.release)
        except ValueError as exc:
            parser.error(str(exc))
        readme = RELEASE_README
    else:
        if args.readme is None:
            parser.error("--readme é obrigatório fora do modo --release")
        package_name, readme = PACKAGE_NAME, args.readme
    names = build(args.out, readme, package_name, release=release)
    print(f"{args.out}: {len(names)} arquivos em {package_name}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
