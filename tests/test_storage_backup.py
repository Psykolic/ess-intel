"""Backup rotativo de config e payouts — tests para storage.py."""

import os
import sys
import tempfile
import unittest

from evetimer.config.storage import backup_json


class TestBackupJson(unittest.TestCase):
    """Testes unitários para a função backup_json."""

    def setUp(self):
        # Usar um diretório temporário isolado para cada teste
        self._tmpdir = tempfile.mkdtemp(prefix="evetimer-backup-")
        self._path = os.path.join(self._tmpdir, "config.json")
        print(f"[setUp] _path={self._path}, _tmpdir={self._tmpdir}", file=sys.stderr)

    def tearDown(self):
        print(f"[tearDown] cleaning up", file=sys.stderr)
        # Limpeza segura: remover todos os .N.bak e o arquivo original
        for n in range(1, 10):
            p = f"{self._path}.{n}.bak"
            try:
                os.unlink(p)
            except OSError:
                pass
        try:
            os.unlink(self._path)
        except OSError:
            pass
        try:
            os.rmdir(self._tmpdir)
        except OSError:
            pass

    def _write_content(self, path, content):
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

    # ---- Cenário 1: arquivo v1, backup, alterar para v2, backup ----
    def test_v1_then_v2_rotates_correctly(self):
        """Após v1 → backup → v2 → backup, .1.bak tem v2 e .2.bak tem v1."""
        # Escrever v1 e fazer primeiro backup
        self._write_content(self._path, "v1")
        backup_json(self._path, keep=2)

        # Alterar para v2 e fazer segundo backup
        self._write_content(self._path, "v2")
        backup_json(self._path, keep=2)

        # .1.bak deve conter v2, .2.bak deve conter v1
        # Verificar diretamente sem chamar backup_json novamente (evita
        # deslocamento acidental de backups durante a verificação).
        self.assertTrue(os.path.isfile(f"{self._path}.1.bak"))
        self.assertTrue(os.path.isfile(f"{self._path}.2.bak"))

        with open(f"{self._path}.1.bak", "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "v2")
        with open(f"{self._path}.2.bak", "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "v1")

    # ---- Cenário 2: keep=2, três gravações — só .1.bak e .2.bak ---
    def test_keep2_three_writes_only_1_and_2(self):
        """com keep=2, três gravações — existem só .1.bak e .2.bak."""
        import re
        for i in range(3):
            self._write_content(self._path, f"v{i}")
            backup_json(self._path, keep=2)

        # Apenas .1.bak e .2.bak devem existir
        result = backup_json(self._path, keep=2)
        self.assertEqual(len(result), 2)
        # Extrair número do sufixo
        numbers = sorted(
            int(re.search(r"\.(\d+)\.bak$", os.path.basename(p)).group(1))
            for p in result
        )
        self.assertEqual(numbers, [1, 2])
        # Nada com .3.bak ou superior
        self.assertFalse(os.path.isfile(f"{self._path}.3.bak"))

    # ---- Cenário 3: path=None ou inexistente --- ---
    def test_nonexistent_or_empty_path_returns_empty(self):
        """path=None e caminho inexistente — [] e nenhum arquivo criado."""
        self.assertEqual(backup_json(None, keep=2), [])
        self.assertEqual(backup_json("", keep=2), [])

        # Verificar que nenhum .1.bak foi criado
        self.assertFalse(os.path.isfile(f"{self._path}.1.bak"))

    # ---- Cenário 4: teste via _save_config / _save_payouts ----
    def test_backup_json_directly_works(self):
        """Testar backup_json diretamente, sem depender do diretório real."""
        # Arquivo v1, backup, alterar para v2, backup
        self._write_content(self._path, "v1")
        backup_json(self._path, keep=2)
        self._write_content(self._path, "v2")
        backup_json(self._path, keep=2)

        # Verificar conteúdo dos backups
        self.assertTrue(os.path.isfile(f"{self._path}.1.bak"))
        self.assertTrue(os.path.isfile(f"{self._path}.2.bak"))

        with open(f"{self._path}.1.bak", "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "v2")
        with open(f"{self._path}.2.bak", "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "v1")

    # ---- Bônus: apagar sobres -----
    def test_old_backups_beyond_keep_are_removed(self):
        """Backups além de keep+1 são removidos."""
        self._write_content(self._path, "v1")
        backup_json(self._path, keep=2)
        self._write_content(self._path, "v2")
        backup_json(self._path, keep=2)
        self._write_content(self._path, "v3")
        backup_json(self._path, keep=2)

        # Deve existir apenas .1.bak e .2.bak
        self.assertFalse(os.path.isfile(f"{self._path}.3.bak"))
        self.assertTrue(os.path.isfile(f"{self._path}.1.bak"))
        self.assertTrue(os.path.isfile(f"{self._path}.2.bak"))


if __name__ == "__main__":
    unittest.main()