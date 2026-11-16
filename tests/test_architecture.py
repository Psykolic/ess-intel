"""Fronteira da camada de plataforma e invariancia da coleta de simbolos.

Duas garantias que o resto da suite assume:

1. so ``evetimer/platform/`` fala com o sistema operacional;
2. um simbolo com fingerprint tem **uma** definicao no codigo — a coleta do
   ``test_migration`` indexa por nome, entao nome duplicado esconderia um dos
   dois e o hash passaria a depender da ordem do ``rglob``.
"""

import ast
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evetimer import platform

ROOT = Path(__file__).resolve().parents[1]
PLATFORM_DIR = ROOT / "evetimer" / "platform"

# Tudo que so faz sentido no SO de origem. Fora de ``evetimer/platform/``,
# aparece em algum lugar que o Linux nao executa e o teste headless nao cobre.
OS_TOKENS = ("ctypes", "windll", "winreg", "USERPROFILE")


def python_files():
    return [p for p in (ROOT / "evetimer").rglob("*.py")
            if "__pycache__" not in p.parts]


class PlatformBoundary(unittest.TestCase):
    def test_only_platform_package_touches_the_os(self):
        offenders = []
        for path in python_files():
            if PLATFORM_DIR in path.parents:
                continue
            text = path.read_text(encoding="utf-8")
            for token in OS_TOKENS:
                if token in text:
                    offenders.append(f"{path.relative_to(ROOT)}: {token}")
        self.assertEqual([], offenders)

    def test_env_override_wins_over_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"EVE_GAMELOG_DIR": tmp}):
                self.assertEqual([tmp], platform.gamelog_dirs())
                self.assertEqual(tmp, platform.gamelog_dir())

    def test_missing_override_folder_is_ignored(self):
        with patch.dict(os.environ, {"EVE_GAMELOG_DIR": "caminho/que/nao/existe"}):
            self.assertNotIn("caminho/que/nao/existe", platform.gamelog_dirs())

    def test_round_corners_is_safe_without_a_real_window(self):
        class FakeRoot:
            def update_idletasks(self): pass
            def winfo_id(self): return 0
            def winfo_width(self): return 0
            def winfo_height(self): return 0
        platform.apply_round_corners(FakeRoot(), 12)   # nao pode levantar


class TopLevelNamesAreUnique(unittest.TestCase):
    """A coleta do ``test_migration`` indexa por nome: duplicata esconde um dos
    dois e o hash passa a depender da ordem do ``rglob``.

    Exceção: ``platform/windows.py`` e ``platform/linux.py`` têm implementações
    paralelas de propósito.
    """

    IMPL = {"windows.py", "linux.py"}

    def test_no_duplicate_top_level_names(self):
        seen = {}
        for path in python_files():
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                    seen.setdefault(node.name, set()).add(path)
        offenders = {}
        for name, paths in seen.items():
            if len(paths) < 2:
                continue
            parallel = all(p.parent.name == "platform" and p.name in self.IMPL
                           for p in paths)
            if not parallel:
                offenders[name] = sorted(p.relative_to(ROOT).as_posix() for p in paths)
        self.assertEqual({}, offenders)


if __name__ == "__main__":
    unittest.main()
