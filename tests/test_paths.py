"""Paths de plataforma: overrides por ambiente e convencoes por SO."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from eve_intel.utils import paths


class PathsTest(unittest.TestCase):
    def setUp(self) -> None:
        # ambiente limpo para nao vazar EVE_INTEL_* da maquina
        self._env = mock.patch.dict(
            "os.environ",
            {},
            clear=False,
        )
        self._env.start()
        for key in ("EVE_INTEL_HOME", "EVE_INTEL_DB", "APPDATA", "XDG_CONFIG_HOME"):
            os.environ.pop(key, None)

    def tearDown(self) -> None:
        self._env.stop()

    # ------------------------------------------------------------------ #

    def test_env_home_override(self) -> None:
        with TemporaryDirectory() as tmp, mock.patch.dict(
            "os.environ", {"EVE_INTEL_HOME": tmp}
        ):
            self.assertEqual(paths.user_data_dir(), Path(tmp))
            self.assertEqual(paths.db_path(), Path(tmp) / "intel.db")
            self.assertEqual(paths.prefs_path(), Path(tmp) / "prefs.json")
            self.assertEqual(paths.logs_dir(), Path(tmp) / "logs")

    def test_env_db_override(self) -> None:
        with TemporaryDirectory() as tmp:
            custom = Path(tmp) / "outro.db"
            with mock.patch.dict("os.environ", {"EVE_INTEL_DB": str(custom)}):
                self.assertEqual(paths.db_path(), custom)

    def test_create_makes_dirs(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "aninhado" / "eve-intel"
            with mock.patch.dict("os.environ", {"EVE_INTEL_HOME": str(target)}):
                self.assertFalse(target.exists())
                paths.user_data_dir(create=True)
                self.assertTrue(target.is_dir())
                paths.db_path(create=True)
                self.assertTrue((target / "intel.db").parent.is_dir())

    def test_windows_default(self) -> None:
        with TemporaryDirectory() as tmp:
            env = {"APPDATA": tmp, "EVE_INTEL_HOME": "", "EVE_INTEL_DB": ""}
            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.dict("os.environ", env):
                self.assertEqual(paths.user_data_dir(), Path(tmp) / "EVE-Intel")

    def test_linux_default_uses_xdg(self) -> None:
        with TemporaryDirectory() as tmp:
            env = {"XDG_CONFIG_HOME": tmp}
            with mock.patch.object(sys, "platform", "linux"), \
                 mock.patch.dict("os.environ", env):
                self.assertEqual(paths.user_data_dir(), Path(tmp) / "eve-intel")


if __name__ == "__main__":
    unittest.main()
