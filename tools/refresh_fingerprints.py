#!/usr/bin/env python3
"""Regenera ``tests/migration_fingerprints.json`` e revisa o drift por simbolo.

O ``test_migration`` guarda o hash do AST de cada funcao para provar que a
extracao (8.0) nao alterou corpos. Quando um simbolo muda de proposito, e
preciso regravar o fingerprint -- e **revisar o que mudou** antes de aceitar.

As listas de excecao vem do proprio teste (fonte unica): o que esta em
``DELIBERATELY_EVOLVED`` ou ``DISCONTINUED`` nao conta como drift, e o que esta
em ``PENDING_REVIEW`` e reportado a parte, porque ainda nao foi revisado.

Uso:
    python3 tools/refresh_fingerprints.py                 # so o relatorio
    python3 tools/refresh_fingerprints.py --diff          # + diff do codigo normalizado
    python3 tools/refresh_fingerprints.py --diff --against 39e1a76
    python3 tools/refresh_fingerprints.py --write         # regrava o JSON

Saida: 0 quando nao ha drift pendente (ou depois de gravar); 1 quando ha.
"""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_migration import (  # noqa: E402  (mesma coleta e as mesmas listas)
    DELIBERATELY_EVOLVED,
    DISCONTINUED,
    canonical_dump,
    collect_symbols,
    symbols_in_source,
)

FINGERPRINTS = ROOT / "tests" / "migration_fingerprints.json"


def digest(node) -> str:
    return hashlib.sha256(canonical_dump(node).encode()).hexdigest()


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args],
                          capture_output=True, text=True, check=True).stdout


def symbols_at_rev(rev: str) -> dict:
    """Simbolos do codigo em ``rev`` (para o diff de revisao)."""
    try:
        listing = git("ls-tree", "-r", "--name-only", rev, "evetimer")
    except subprocess.CalledProcessError:
        raise SystemExit(f"revisao inexistente: {rev}")
    found = {}
    for rel in listing.splitlines():
        if rel.endswith(".py"):
            found.update(symbols_in_source(git("show", f"{rev}:{rel}")))
    return found


def print_diff(name: str, old_node, new_node, rev: str, max_lines: int) -> None:
    print(f"\n{'-' * 70}\n{name}\n{'-' * 70}")
    if old_node is None:
        print("  (simbolo nao existia na revisao de comparacao)")
        return
    old_src = ast.unparse(old_node).splitlines()
    new_src = ast.unparse(new_node).splitlines()
    diff = list(difflib.unified_diff(old_src, new_src,
                                     fromfile=f"{rev}:{name}", tofile=f"HEAD:{name}",
                                     lineterm="", n=2))
    if not diff:
        print("  (sem diferenca textual; mudou so a estrutura do AST)")
        return
    for line in diff[:max_lines]:
        print("  " + line)
    if len(diff) > max_lines:
        print(f"  ... ({len(diff) - max_lines} linhas omitidas; use --max-lines)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--diff", action="store_true",
                        help="mostra o diff do codigo normalizado")
    parser.add_argument("--against", default="39e1a76",
                        help="revisao usada no diff (padrao: ultimo commit antes da 8.1)")
    parser.add_argument("--write", action="store_true",
                        help="regrava os hashes dos simbolos ja gravados")
    parser.add_argument("--add-new", action="store_true",
                        help="com --write, tambem carimba simbolos sem fingerprint")
    parser.add_argument("--max-lines", type=int, default=60,
                        help="linhas de diff por simbolo (padrao: 60)")
    args = parser.parse_args()

    nodes = collect_symbols(ROOT)
    current = {name: digest(node) for name, node in nodes.items()}
    stored = json.loads(FINGERPRINTS.read_text(encoding="utf-8"))

    exempt = DELIBERATELY_EVOLVED | DISCONTINUED
    common = stored.keys() & current.keys()
    changed = sorted(n for n in common if stored[n] != current[n])
    drift = [n for n in changed if n not in exempt]
    ignored = [n for n in changed if n in exempt]
    added = sorted(current.keys() - stored.keys())
    removed = sorted(stored.keys() - current.keys())
    orphan = [n for n in removed if n not in DISCONTINUED]

    print(f"simbolos: {len(current)} no codigo, {len(stored)} gravados")
    print(f"  iguais:            {len(common) - len(changed)}")
    print(f"  DRIFT:             {len(drift)}")
    print(f"  evoluidos por decisao: {len(ignored)}")
    print(f"  sem fingerprint:   {len(added)}  (nao entram no contrato da extracao)")
    print(f"  fingerprints orfaos: {len(orphan)}")

    if drift:
        print("\nDRIFT (precisa de justificativa):")
        for name in drift:
            print(f"  ~ {name}")
    if orphan:
        print("\nORFAOS (nao existem no codigo nem em DISCONTINUED):")
        for name in orphan:
            print(f"  - {name}")
    if added:
        print(f"\nSEM FINGERPRINT ({len(added)} simbolos):")
        for name in added:
            print(f"  + {name}")

    if args.diff:
        before = symbols_at_rev(args.against)
        for name in drift:
            print_diff(name, before.get(name), nodes[name], args.against, args.max_lines)

    status = 1 if (drift or orphan) else 0

    if args.write:
        # Preserva a ordem original do arquivo e os hashes historicos dos
        # simbolos que evoluem por decisao (eles sao ignorados pelo teste).
        updated = {}
        for name, old in stored.items():
            if name in current and name not in exempt:
                updated[name] = current[name]
            else:
                updated[name] = old
        if args.add_new:
            for name in added:
                updated[name] = current[name]
        payload = json.dumps(updated, indent=2, ensure_ascii=False) + "\n"
        FINGERPRINTS.write_text(payload, encoding="utf-8")
        refreshed = [n for n in updated if n in changed and n not in exempt]
        print(f"\ngravado: {FINGERPRINTS.relative_to(ROOT)} "
              f"({len(updated)} simbolos, {len(refreshed)} atualizados)")
        return status

    if status:
        print("\nha drift pendente: revise com --diff e so entao use --write.")
    return status


if __name__ == "__main__":
    sys.exit(main())
