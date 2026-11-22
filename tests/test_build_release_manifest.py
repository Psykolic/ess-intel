"""Testes de validação de MANIFEST no verify() de build_release.py.

Usa importlib para importar o módulo pelo caminho, monta ZIPs mínimos em
tempfile e testa os 4 cenários: pacote íntegro, conteúdo alterado, arquivo
listado removido e arquivo extra não listado.
"""
import hashlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import zipfile
import unittest
from pathlib import Path

# Importar build_release pelo caminho (como a issue pede)
_REPO_ROOT = Path(__file__).resolve().parent.parent
_BUILD_RELEASE_PATH = _REPO_ROOT / "tools" / "build_release.py"


def _import_mod():
    # Try the normal path first (test file in repo root)
    if _BUILD_RELEASE_PATH.is_file():
        spec = importlib.util.spec_from_file_location("build_release", _BUILD_RELEASE_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    # Fallback: test file is inside an extracted ZIP.
    # Walk up from the test file's directory looking for pyproject.toml
    # (the repo root) or directly for tools/build_release.py.
    here = Path(__file__).resolve().parent
    target = here
    for _ in range(20):  # safety limit
        candidate = target / "tools" / "build_release.py"
        if candidate.is_file():
            spec = importlib.util.spec_from_file_location(
                "build_release", str(candidate)
            )
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        # Stop at filesystem root
        if target == target.parent:
            break
        target = target.parent

    # Last resort: look for pyproject.toml to identify repo root
    target = here
    for _ in range(20):
        candidate = target / "pyproject.toml"
        if candidate.is_file():
            repo_root = target
            break
        if target == target.parent:
            break
        target = target.parent
    else:
        raise FileNotFoundError(
            f"Cannot find build_release.py. Tried "
            f"{_BUILD_RELEASE_PATH} and walked up from {here}"
        )

    spec = importlib.util.spec_from_file_location(
        "build_release", str(_BUILD_RELEASE_PATH)
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_zip(tmpdir: str, root_name: str,
              manifest_entries: list[tuple[str, bytes]] | None = None,
              extra_files: list[tuple[str, bytes]] | None = None) -> Path:
    """Criar um ZIP mínimo.

    manifest_entries: lista de (rel_path, content) que aparecem no MANIFEST.
    extra_files: lista de (rel_path, content) que estao no ZIP MAS n„o no MANIFEST
                 (cena de arquivo extra nao listado).
    """
    import zipfile as _zf

    # 1. Coletar todos os arquivos que estarão no ZIP
    all_files: dict[str, bytes] = {}  # rel -> content

    if manifest_entries:
        for rel, content in manifest_entries:
            all_files[rel] = content

    # Adicionar arquivos extras (apenas no ZIP, n„o no MANIFEST)
    if extra_files:
        for rel, content in extra_files:
            all_files[rel] = content

    # 2. Criar pasta tests/minimal para unittest discover
    tests_dir = Path(tempfile.mkdtemp())
    Path(tests_dir).mkdir(parents=True, exist_ok=True)
    Path(tests_dir / "test_minimal.py").write_text(
        "import unittest\n"
        "class TestMinimal(unittest.TestCase):\n"
        "    def test_pass(self):\n"
        "        self.assertTrue(True)\n"
    )
    all_files["tests/test_minimal.py"] = Path(tests_dir / "test_minimal.py").read_bytes()

    # 3. Adicionar evetimer/ para compileall
    evetimer_dir = _REPO_ROOT / "evetimer"
    if evetimer_dir.is_dir():
        for path in sorted(evetimer_dir.rglob("*.py")):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(_REPO_ROOT)
            all_files[rel] = path.read_bytes()

    # 4. Adicionar EVETimer_Dashboard_Melhorado.py
    dashboard_file = _REPO_ROOT / "EVETimer_Dashboard_Melhorado.py"
    if dashboard_file.is_file():
        rel = dashboard_file.relative_to(_REPO_ROOT)
        all_files[rel] = dashboard_file.read_bytes()

    # 5. Gerar MANIFEST com todos os arquivos
    manifest_lines = [f"pacote: {root_name}",
                      "versao: 1.0.0",
                      "commit: (vazio)",
                      "python: 3.11",
                      "",
                      f"{'sha256':<64}  {'bytes':>8}  arquivo"]

    entries_dict: dict[str, tuple[str, int]] = {}
    for rel, content in all_files.items():
        h = hashlib.sha256(content).hexdigest()
        sz = len(content)
        entries_dict[rel] = (h, sz)
        manifest_lines.append(f"{h:<64}  {sz:>8}  {rel}")

    manifest_txt = "\n".join(manifest_lines) + "\n"

    # 6. Criar ZIP
    zip_path = os.path.join(tmpdir, f"{root_name}.zip")
    with _zf.ZipFile(zip_path, "w", _zf.ZIP_DEFLATED) as z:
        # Escrever todos os arquivos
        for rel, content in all_files.items():
            z.writestr(f"{root_name}/{rel}", content)
        # MANIFEST.txt
        z.writestr(f"{root_name}/MANIFEST.txt", manifest_txt.encode("utf-8"))
        # Incluir tests/minimal para unittest discover
        for path in Path(tests_dir).rglob("*"):
            if path.is_file():
                rel_path = path.relative_to(tests_dir)
                z.writestr(f"{root_name}/tests/{rel_path}", path.read_bytes())

    return Path(zip_path)


@unittest.skipUnless(
    _BUILD_RELEASE_PATH.is_file(),
    "tools/build_release.py nao vai no pacote de entrega",
)
class VerifyManifestTests(unittest.TestCase):
    """Testes que chamam verify() importado por caminho."""

    def setUp(self):
        self.mod = _import_mod()

    def test_pacote_intacto(self):
        """verify() passa quando o pacote corresponde exatamente ao MANIFEST."""
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = _make_zip(tmp, "ess-eve-timer-1.0.0",
                                 [("README.md", b"hello world"),
                                  ("LICENSE", b"licenca mit")])
            # Chamar verify() diretamente pelo módulo importado
            try:
                self.mod.verify(zip_path, "ess-eve-timer-1.0.0")
                # Se chegou aqui, verify() n„o levantou SystemExit -> passa
            except SystemExit as e:
                self.fail(f"verify() deveria ter passado, mas levantou SystemExit(code={e.code})")

    def test_conteudo_alterado_hash_tamanho(self):
        """verify() falha quando hash ou tamanho de arquivo diferem do MANIFEST."""
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = _make_zip(tmp, "ess-eve-timer-1.0.0",
                                 [("README.md", b"conteudo original")])
            import zipfile
            zip_fake = Path(tmp) / "corrompido.zip"
            with zipfile.ZipFile(zip_fake, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("ess-eve-timer-1.0.0/README.md", b"conteudo original")
                manifest_text = (
                    f"pacote: ess-eve-timer-1.0.0\n"
                    "versao: 1.0.0\n"
                    "commit: (vazio)\n"
                    "python: 3.11\n"
                    "\n"
                    "sha256  bytes  arquivo\n"
                    "0000000000000000000000000000000000000000000000000000000000000000  8  README.md\n"  # hash falso
                    "\n"
                )
                z.writestr("ess-eve-timer-1.0.0/MANIFEST.txt", manifest_text.encode("utf-8"))
            with self.assertRaises(SystemExit):
                self.mod.verify(zip_fake, "ess-eve-timer-1.0.0")

    def test_arquivo_listado_removido_do_zip(self):
        """verify() falha quando arquivo listado no MANIFEST nao esta no ZIP."""
        with tempfile.TemporaryDirectory() as tmp:
            # Criar ZIP sem o arquivo que esta no MANIFEST
            zip_path = _make_zip(tmp, "ess-eve-timer-1.0.0", [])
            # Sobrescrever o MANIFEST para listar um arquivo que nao existe
            import zipfile
            manifest_text = (
                f"pacote: ess-eve-timer-1.0.0\n"
                "versao: 1.0.0\n"
                "commit: (vazio)\n"
                "python: 3.11\n"
                "\n"
                "sha256  bytes  arquivo\n"
                f"{hashlib.sha256(b'whatever').hexdigest():<64}  8  README.md\n"
                "\n"
            )
            zip_fake = Path(tmp) / "nofile.zip"
            with zipfile.ZipFile(zip_fake, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("ess-eve-timer-1.0.0/MANIFEST.txt", manifest_text.encode("utf-8"))
                # nao adicionamos o README.md
            with self.assertRaises(SystemExit):
                self.mod.verify(zip_fake, "ess-eve-timer-1.0.0")

    def test_arquivo_nao_listado_no_zip(self):
        """verify() falha quando arquivo presente no pacote nao esta listado no MANIFEST."""
        with tempfile.TemporaryDirectory() as tmp:
            # Criar ZIP manualmente com arquivo extra nao listado no MANIFEST
            import zipfile
            root_name = "ess-eve-timer-1.0.0"
            zip_path = os.path.join(tmp, f"{root_name}.zip")

            # Arquivos listados no MANIFEST
            all_files = {"README.md": b"hello world"}

            # Gerar MANIFEST apenas com os arquivos listados
            manifest_lines = [f"pacote: {root_name}",
                              "versao: 1.0.0",
                              "commit: (vazio)",
                              "python: 3.11",
                              "",
                              f"{'sha256':<64}  {'bytes':>8}  arquivo"]

            h = hashlib.sha256(b"hello world").hexdigest()
            manifest_lines.append(f"{h:<64}  8  README.md")

            manifest_txt = "\n".join(manifest_lines) + "\n"

            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
                # Escrever arquivos listados no MANIFEST
                for rel, content in all_files.items():
                    z.writestr(f"{root_name}/{rel}", content)
                # MANIFEST.txt
                z.writestr(f"{root_name}/MANIFEST.txt", manifest_txt.encode("utf-8"))
                # Arquivo extra nao listado no MANIFEST
                z.writestr(f"{root_name}/extra.txt", b"arquivo secreto fora do MANIFEST")

            with self.assertRaises(SystemExit):
                self.mod.verify(zip_path, root_name)


def _make_lean_zip(tmpdir: str, root_name: str) -> Path:
    """ZIP enxuto valido: codigo + MANIFEST, sem tests/ (como o pacote dos testers)."""
    files = {
        "README.md": b"leia-me",
        "EVETimer_Dashboard_Melhorado.py": b"x = 1\n",
        "evetimer/__init__.py": b"",
    }
    lines = [f"pacote: {root_name}", "versao: 1.0.0", "commit: (vazio)", "python: 3.11", "",
             f"{'sha256':<64}  {'bytes':>8}  arquivo"]
    for rel, content in files.items():
        lines.append(f"{hashlib.sha256(content).hexdigest():<64}  {len(content):>8}  {rel}")
    zip_path = Path(tmpdir) / f"{root_name}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, content in files.items():
            z.writestr(f"{root_name}/{rel}", content)
        z.writestr(f"{root_name}/MANIFEST.txt", ("\n".join(lines) + "\n").encode("utf-8"))
    return zip_path


def _make_tests_dir(tmpdir: str, body: str) -> Path:
    tests = Path(tmpdir) / "tests_src"
    tests.mkdir()
    (tests / "test_pacote.py").write_text(body, encoding="utf-8")
    return tests


@unittest.skipUnless(
    _BUILD_RELEASE_PATH.is_file(),
    "tools/build_release.py nao vai no pacote de entrega",
)
class PacoteEnxutoTests(unittest.TestCase):
    """O ZIP dos testers nao leva tests/ nem docs internos, mas continua validado."""

    ROOT_NAME = "ess-eve-timer-1.0.0"

    def setUp(self):
        self.mod = _import_mod()

    def test_collect_files_exclui_testes_e_docs_internos(self):
        rels = {p.relative_to(self.mod.ROOT).as_posix() for p in self.mod.collect_files()}
        self.assertFalse([r for r in rels if r.startswith("tests/")], "tests/ nao deve ir no ZIP")
        for interno in ("docs/AGENTE.md", "docs/ARCHITECTURE.md", "docs/PLANO-LINUX.md"):
            self.assertNotIn(interno, rels)
        for presente in ("docs/ESI.md", "README.md", "TESTE.md", "CHANGELOG.md",
                         "EVETimer_Dashboard_Melhorado.pyw", "evetimer/__init__.py"):
            self.assertIn(presente, rels)

    def test_validacao_roda_testes_do_repositorio_contra_o_codigo_extraido(self):
        """Os testes vem de fora, rodam no diretorio do pacote e nao alteram o ZIP."""
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = _make_lean_zip(tmp, self.ROOT_NAME)
            tests = _make_tests_dir(tmp, (
                "import unittest\nfrom pathlib import Path\n"
                "class T(unittest.TestCase):\n"
                "    def test_roda_no_pacote_extraido(self):\n"
                "        self.assertTrue(Path('evetimer/__init__.py').is_file())\n"
                "        self.assertFalse(Path('docs').exists())\n"))
            antes = hashlib.sha256(zip_path.read_bytes()).hexdigest()
            self.mod.verify(zip_path, self.ROOT_NAME, tests_source=tests)
            self.assertEqual(antes, hashlib.sha256(zip_path.read_bytes()).hexdigest())
            self.assertFalse([n for n in zipfile.ZipFile(zip_path).namelist() if "/tests/" in n])

    def test_teste_que_falha_reprova_o_pacote(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = _make_lean_zip(tmp, self.ROOT_NAME)
            tests = _make_tests_dir(tmp, (
                "import unittest\nclass T(unittest.TestCase):\n"
                "    def test_falha(self):\n        self.fail('quebrado')\n"))
            with self.assertRaises(SystemExit):
                self.mod.verify(zip_path, self.ROOT_NAME, tests_source=tests)

    def test_sem_tests_no_zip_e_sem_tests_source_falha(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = _make_lean_zip(tmp, self.ROOT_NAME)
            with self.assertRaises(SystemExit):
                self.mod.verify(zip_path, self.ROOT_NAME)

    def test_tests_source_inexistente_falha(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = _make_lean_zip(tmp, self.ROOT_NAME)
            with self.assertRaises(SystemExit):
                self.mod.verify(zip_path, self.ROOT_NAME,
                                tests_source=Path(tmp) / "nao-existe")


if __name__ == "__main__":
    unittest.main()