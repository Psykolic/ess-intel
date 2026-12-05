"""Botao Reload so com icone (#85): lido da AST de ``evetimer/ui/timer.py``.

A UI Tk nao sobe em teste headless; o smoke de GUI (CI, Xvfb) confere o botao real.
Aqui se garante que o texto "Reload" nao volta ao botao, que o icone e a dica existem e
que os dois layouts (ultra e padrao/compacto) usam o mesmo auxiliar.
"""

import ast
import unittest
from pathlib import Path

TIMER = Path(__file__).resolve().parents[1] / "evetimer" / "ui" / "timer.py"


def _tree():
    return ast.parse(TIMER.read_text(encoding="utf-8"))


def _module_constants(tree):
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return out


def _calls(tree, method):
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute) and n.func.attr == method]


class ReloadButtonTest(unittest.TestCase):
    def setUp(self):
        self.tree = _tree()
        self.consts = _module_constants(self.tree)

    def test_icon_and_tip_exist(self):
        self.assertEqual(self.consts.get("RELOAD_ICON"), "🔄")
        tip = self.consts.get("RELOAD_TIP", "")
        self.assertIn("aviso de payout", tip)
        self.assertIn("2 a 3 min", tip)

    def test_reload_text_is_not_used_as_button_label(self):
        for call in _calls(self.tree, "_mk_btn"):
            for arg in call.args[:2]:
                if isinstance(arg, ast.Constant):
                    self.assertNotEqual(arg.value, "Reload")

    def test_both_layouts_use_the_same_helper(self):
        self.assertEqual(len(_calls(self.tree, "_mk_reload_btn")), 2)

    def test_helper_attaches_the_tip(self):
        helper = next(n for n in ast.walk(self.tree)
                      if isinstance(n, ast.FunctionDef) and n.name == "_mk_reload_btn")
        names = {n.id for n in ast.walk(helper) if isinstance(n, ast.Name)}
        self.assertIn("RELOAD_ICON", names)
        self.assertIn("RELOAD_TIP", names)
        self.assertIn("_DashboardTooltip", names)


if __name__ == "__main__":
    unittest.main()
