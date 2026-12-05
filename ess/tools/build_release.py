#!/usr/bin/env python3
"""Empacota o ESS para os testers e valida o pacote.

O ZIP gerado no Windows pelo ``Compress-Archive`` usa ``\\`` como separador, o
que quebra fora do Windows (``zipfile``, Java, Docker leem como nome literal).
Aqui as entradas sao escritas sempre com ``/``, sem ``__pycache__``/``.pyc``.

O pacote se valida sozinho: e extraido num diretorio temporario, tem o MANIFEST
conferido (hash, tamanho e arquivos extras), passa por ``compileall`` e roda a
suite de testes **contra o codigo extraido do ZIP**.

O ZIP dos testers e enxuto: ``tests/`` e os docs internos (arquitetura, agente,
plano Linux) ficam no repositorio e nao vao no pacote. Para continuar validando
o que foi empacotado, os testes do repositorio sao copiados para a copia
extraida apenas durante a validacao; o ZIP nao os contem.

Uso:
    python3 tools/build_release.py                 # dist/ess-eve-timer-<versao>.zip
    python3 tools/build_release.py --out /tmp/pkg
    python3 tools/build_release.py --no-verify      # so empacota
    python3 tools/build_release.py --github-output  # escreve zip/sha256/size no $GITHUB_OUTPUT
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "ess-eve-timer"

# O que vai para o tester. Ferramentas de desenvolvimento (tools/, .github/)
# ficam fora: nao ajudam em nada no teste e so aumentam o pacote.
INCLUDE_FILES = (
    "EVETimer_Dashboard_Melhorado.py",
    "EVETimer_Dashboard_Melhorado.pyw",
    "README.md",
    "CHANGELOG.md",
    "TESTE.md",
    "requirements-esi.txt",
)
# Docs que o tester le (README aponta para docs/ESI.md). Os demais docs/ sao
# internos do desenvolvimento e ficam so no repositorio.
INCLUDE_DOCS = ("docs/ESI.md",)
INCLUDE_DIRS = ("evetimer",)
# Testes: ficam fora do ZIP; sao usados so na validacao (ver verify()).
TESTS_DIR = "tests"
EXCLUDED_DIRS = {"__pycache__", ".git", ".venv", "venv", "dist", "build"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}


def package_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    try:
        import tomllib                      # 3.11+
        return str(tomllib.loads(text)["project"]["version"])
    except ModuleNotFoundError:             # 3.10
        match = re.search(r'(?m)^\s*version\s*=\s*"([^"]+)"', text)
        if not match:
            raise SystemExit("versao nao encontrada em pyproject.toml")
        return match.group(1)


def git_sha() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "desconhecido"


def git_commit_date() -> str:
    """Data do commit, nao a do relogio.

    Usar a hora do build faria dois empacotamentos do mesmo commit darem hashes
    diferentes — e o tester que confere o sha256 veria divergencia sem motivo.
    """
    try:
        return subprocess.run(["git", "-C", str(ROOT), "show", "-s", "--format=%cI", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "desconhecida"


def collect_files() -> list[Path]:
    files = []
    for name in INCLUDE_FILES + INCLUDE_DOCS:
        path = ROOT / name
        if path.is_file():
            files.append(path)
    for name in INCLUDE_DIRS:
        base = ROOT / name
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            if EXCLUDED_DIRS & set(path.parts):
                continue
            if path.suffix in EXCLUDED_SUFFIXES:
                continue
            files.append(path)
    return sorted(files, key=lambda p: p.relative_to(ROOT).as_posix())


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(files: list[Path], version: str, root_name: str) -> str:
    lines = [
        f"pacote: {root_name}",
        f"versao: {version}",
        f"commit: {git_sha()} ({git_commit_date()})",
        f"python: {sys.version.split()[0]}",
        "nota: pacote de teste; tests/ e docs internos ficam no repositorio",
        "",
        f"{'sha256':<64}  {'bytes':>8}  arquivo",
    ]
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        lines.append(f"{sha256_of(path):<64}  {path.stat().st_size:>8}  {rel}")
    return "\n".join(lines) + "\n"


def zip_date_time() -> tuple:
    """Data fixa para as entradas do ZIP (a do commit).

    O ZIP guarda o mtime de cada arquivo: sem fixar, dois checkouts do mesmo
    commit geram bytes diferentes e o hash deixa de servir como conferencia.
    """
    try:
        moment = datetime.fromisoformat(git_commit_date())
    except (TypeError, ValueError):
        return (1980, 1, 1, 0, 0, 0)
    return (moment.year, moment.month, moment.day,
            moment.hour, moment.minute, moment.second)


def _add_entry(archive: zipfile.ZipFile, arcname: str, data: bytes, when: tuple) -> None:
    info = zipfile.ZipInfo(arcname, date_time=when)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (0o644 & 0xFFFF) << 16
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def write_zip(destination: Path, root_name: str, files: list[Path], manifest: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()
    when = zip_date_time()
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            # Sempre "/", nunca o separador do sistema.
            arcname = f"{root_name}/{path.relative_to(ROOT).as_posix()}"
            _add_entry(archive, arcname, path.read_bytes(), when)
        _add_entry(archive, f"{root_name}/MANIFEST.txt", manifest.encode("utf-8"), when)


def verify(destination: Path, root_name: str, tests_source: Path | None = None) -> None:
    """Valida o ZIP extraido num diretorio temporario.

    ``tests_source``: pasta de testes a copiar para a copia extraida (o ZIP
    enxuto nao leva ``tests/``). Sem ela, o pacote precisa trazer ``tests/``.
    """
    with tempfile.TemporaryDirectory(prefix="ess-verify-") as tmp:
        with zipfile.ZipFile(destination) as archive:
            names = archive.namelist()
            bad = [n for n in names if "\\" in n or "__pycache__" in n or n.endswith(".pyc")]
            if bad:
                raise SystemExit(f"pacote com entradas invalidas: {bad[:3]}")
            archive.extractall(tmp)

        package = Path(tmp) / root_name
        print(f"  extraido em {package}")

        # --- validacao do MANIFEST.txt ---
        manifest_path = package / "MANIFEST.txt"
        if not manifest_path.is_file():
            raise SystemExit("MANIFEST.txt nao encontrado no pacote")

        # o cabecalho tem 4 linhas de metadados, uma vazia e a linha de colunas;
        # em vez de contar linhas, reconhece as entradas pelo formato
        lines = manifest_path.read_text(encoding="utf-8").splitlines()
        try:
            header = next(i for i, ln in enumerate(lines) if ln.split()[:1] == ["sha256"])
        except StopIteration:
            raise SystemExit("MANIFEST.txt sem cabecalho de colunas")

        entry_re = re.compile(r"^([0-9a-f]{64})\s+(\d+)\s+(.+)$")
        errors: list[str] = []
        checked = 0
        for line in lines[header + 1:]:
            line = line.strip()
            if not line:
                continue
            match = entry_re.match(line)
            if not match:
                errors.append(f"linha mal formatada no MANIFEST: {line}")
                continue
            expected_hash = match.group(1)
            expected_size = int(match.group(2))
            rel_path = match.group(3)
            checked += 1

            file_path = package / rel_path
            if not file_path.is_file():
                errors.append(f"arquivo faltando: {rel_path}")
                continue
            actual_size = file_path.stat().st_size
            if actual_size != expected_size:
                errors.append(
                    f"tamanho divergente em {rel_path}: "
                    f"esperado {expected_size}, obtido {actual_size}")
                continue
            if sha256_of(file_path) != expected_hash:
                errors.append(f"hash divergente em {rel_path}")

        if errors:
            for err in errors:
                print(f"  ERRO: {err}", file=sys.stderr)
            raise SystemExit("falha na validacao do MANIFEST")
        if checked == 0:
            raise SystemExit("MANIFEST.txt sem entradas de arquivo")

        # --- detecção de arquivos extras fora do MANIFEST ---
        # conjunto de caminhos relativos listados no MANIFEST
        listed: set[str] = set()
        for line in lines[header + 1:]:
            line = line.strip()
            if not line:
                continue
            match = entry_re.match(line)
            if not match:
                continue
            listed.add(Path(match.group(3)).as_posix())

        # conjunto de arquivos realmente presentes no pacote (excluindo MANIFEST, __pycache__, .pyc)
        actual: set[str] = set()
        pkg_dir = package
        for root, dirs, files in os.walk(pkg_dir):
            # garantir que root seja Path para operacoes abaixo
            root_path = Path(root)
            # pular __pycache__
            if ("__pycache__" in root_path.relative_to(pkg_dir).parts):
                dirs.clear()
                continue
            for f in files:
                if f.endswith((".pyc", ".pyo")):
                    continue
                full = Path(root) / f
                rel = full.relative_to(pkg_dir).as_posix()
                if rel == "MANIFEST.txt":
                    continue
                actual.add(rel)

        extras = actual - listed
        if extras:
            exemplos = sorted(extras)[:3]
            raise SystemExit(
                f"arquivo(s) no pacote não listado(s) no MANIFEST: {exemplos}"
            )

        print(f"  manifest ok ({checked} arquivos)")

        # --- testes: copiados so para validar; nao fazem parte do ZIP ---
        # (depois da checagem de arquivos extras, para nao contar como extra)
        if tests_source is not None:
            if not Path(tests_source).is_dir():
                raise SystemExit(f"pasta de testes nao encontrada: {tests_source}")
            shutil.copytree(tests_source, package / TESTS_DIR, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
            print("  testes do repositorio copiados para a validacao (nao vao no ZIP)")
        elif not (package / TESTS_DIR).is_dir():
            raise SystemExit("pacote sem tests/ e nenhuma pasta de testes informada para validar")

        # --- resto do verify ja existente ---
        compile_cmd = [sys.executable, "-B", "-m", "compileall", "-q",
                       "evetimer", "tests", "EVETimer_Dashboard_Melhorado.py"]
        result = subprocess.run(compile_cmd, cwd=package, capture_output=True, text=True)
        if result.returncode != 0:
            print(result.stdout[-2000:])
            print(result.stderr[-2000:], file=sys.stderr)
            raise SystemExit("compileall falhou no pacote extraido")
        print("  compileall ok")

        test_cmd = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-q"]
        result = subprocess.run(test_cmd, cwd=package, capture_output=True, text=True)
        summary = [line for line in (result.stderr or "").splitlines()
                   if line.startswith(("Ran ", "OK", "FAILED"))]
        for line in summary:
            print("  " + line)
        if result.returncode != 0:
            print(result.stdout[-2000:])
            print(result.stderr[-4000:], file=sys.stderr)
            raise SystemExit("a suite falhou no pacote extraido")
        print("  suite ok no pacote extraido")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="dist", help="diretorio de saida (padrao: dist)")
    parser.add_argument("--no-verify", action="store_true",
                        help="nao extrai nem roda a suite (so empacota)")
    parser.add_argument("--github-output", action="store_true",
                        help="escreve zip/sha256/size no $GITHUB_OUTPUT")
    args = parser.parse_args()

    version = package_version()
    root_name = f"{PACKAGE}-{version}"
    destination = (ROOT / args.out / f"{root_name}.zip").resolve()

    files = collect_files()
    if not files:
        raise SystemExit("nenhum arquivo para empacotar")

    manifest = build_manifest(files, version, root_name)
    write_zip(destination, root_name, files, manifest)

    digest = sha256_of(destination)
    size = destination.stat().st_size
    count = len(files) + 1          # + MANIFEST.txt

    print(f"pacote : {destination}")
    print(f"versao : {version} (commit {git_sha()})")
    print(f"arquivos: {count}")
    print(f"bytes  : {size}")
    print(f"sha256 : {digest}")

    if not args.no_verify:
        print("validando...")
        verify(destination, root_name, tests_source=ROOT / TESTS_DIR)

    if args.github_output:
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as handle:
                handle.write(f"zip={destination}\n")
                handle.write(f"sha256={digest}\n")
                handle.write(f"size={size}\n")
                handle.write(f"version={version}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
