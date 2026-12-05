"""F1 do ESS-Intel: o motor do ciclo não depende de toolkit."""

import ast
import pathlib
import unittest

from evetimer.services.cycle_host import FakeHost

ROOT = pathlib.Path(__file__).resolve().parents[1] / "evetimer"
TOOLKITS = ("tkinter", "PySide6", "PyQt5", "PyQt6")


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


class EngineIsToolkitFree(unittest.TestCase):
    def test_core_and_services_never_import_a_toolkit(self):
        offenders = []
        for folder in ("core", "services", "config"):
            for path in sorted((ROOT / folder).glob("*.py")):
                for name in _imports(path):
                    if name.split(".")[0] in TOOLKITS:
                        offenders.append(f"{path.relative_to(ROOT)}: {name}")
        self.assertEqual(offenders, [])

    def test_engine_never_imports_the_ui_package(self):
        offenders = []
        for folder in ("core", "services"):
            for path in sorted((ROOT / folder).glob("*.py")):
                for name in _imports(path):
                    if name.startswith("evetimer.ui"):
                        offenders.append(f"{path.relative_to(ROOT)}: {name}")
        self.assertEqual(offenders, [])


class FakeHostContract(unittest.TestCase):
    def test_after_and_cancel(self):
        host = FakeHost(); ran = []
        keep = host.after(100, lambda: ran.append("a"))
        drop = host.after(100, lambda: ran.append("b"))
        host.after_cancel(drop)
        self.assertEqual(host.run_due(), 1)
        self.assertEqual(ran, ["a"])
        self.assertNotIn(keep, host.jobs)

    def test_engine_status_goes_through_roles(self):
        from evetimer.services.synchronization import TimerSyncMixin

        class Engine(FakeHost, TimerSyncMixin):   # host antes: vence os padrões do mixin
            pass

        engine = Engine.__new__(Engine); FakeHost.__init__(engine)
        engine._status("payout recebido", "fg_sync")
        self.assertEqual(engine.statuses, [("payout recebido", "fg_sync")])


if __name__ == "__main__":
    unittest.main()
