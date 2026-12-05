"""Verify preservation against main@34a3b99, ignoring whitespace and locations."""
import ast
import builtins
import hashlib
import importlib
import json
from pathlib import Path
import symtable
import unittest

ROOT = Path(__file__).resolve().parents[1]


# Campos que carregam metadados ou novidades da linguagem: o AST do 3.10 nao
# tem ``type_params`` (entrou no 3.12) e ``type_comment`` so aparece quando o
# parse pede. Ignorar os dois deixa o hash igual nas tres versoes.
_IGNORED_AST_FIELDS = frozenset({"type_comment", "type_params"})


def canonical_dump(node):
    """Serializacao do AST independente da versao do Python.

    ``ast.dump`` nao serve para fingerprint: o 3.13 passou a omitir campos
    vazios e o 3.12 ganhou ``type_params``, entao o mesmo codigo gerava hashes
    diferentes em cada versao. Aqui cada no e escrito como
    ``Tipo(campo=valor, ...)`` sobre ``_fields``, sem os campos de metadados.
    """
    def walk(value):
        if isinstance(value, ast.AST):
            fields = ", ".join(
                f"{name}={walk(getattr(value, name, None))}"
                for name in value._fields if name not in _IGNORED_AST_FIELDS)
            return f"{type(value).__name__}({fields})"
        if isinstance(value, list):
            return "[" + ",".join(walk(item) for item in value) + "]"
        return repr(value)
    return walk(node)


def symbols_in_source(text):
    """Funções de topo e métodos (``TimerFrame`` agrega cycle/sync mixins)."""
    found = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef):
            found[node.name] = node
        elif isinstance(node, ast.ClassDef):
            owner = ('TimerFrame'
                     if node.name in ('TimerCycleMixin', 'TimerSyncMixin', 'TimerEngineMixin')
                     else node.name)
            for method in node.body:
                if isinstance(method, ast.FunctionDef):
                    found[owner + '.' + method.name] = method
    return found


def collect_symbols(root):
    """Todos os símbolos versionados, lidos de ``root/evetimer``."""
    found = {}
    for path in (Path(root) / 'evetimer').rglob('*.py'):
        found.update(symbols_in_source(path.read_text(encoding='utf-8')))
    return found


# Dashboard 2.0 adds a minute-bucket accumulator to the original parser
# and extends the dashboard renderer. All unrelated extraction fingerprints
# stay locked; the two evolved functions have dedicated behavior tests.
DELIBERATELY_EVOLVED = {"build_dashboard", "show_dashboard_dialog",
                        "_assess_sync_confidence", "TimerFrame.__init__",
                        "TimerFrame._initial_status_text", "TimerFrame._create_control_buttons",
                        "TimerFrame._initial_status_color", "TimerFrame._build_ultra",
                        "TimerFrame._build_ui", "TimerFrame._build_full",
                        "TimerFrame._build_compact", "TimerFrame._build_buttons",
                        "TimerFrame._show_menu", "TimerFrame.destroy",
                        "TimerFrame._apply_anchor",
                        "TimerFrame._register_irregular_payout", "TimerFrame._new_cycle_payout",
                        "TimerFrame._render", "TimerFrame.start", "TimerFrame._tick",
                        "TimerFrame._update_confidence_indicator",
                        # Endurecimento: prioridade de status e Δ log×PC no
                        # tooltip em vez de sobrescrever a mensagem do ciclo.
                        "TimerFrame._update_status", "TimerFrame._update_time_diag",
                        "TimerFrame._confidence_details",
                        "TimerFrame.pause", "TimerFrame._schedule",
                        "TimerFrame._poll_log_watch",
                        # Fase 2: a frota conta eventos por ``kill_events``
                        # (o histórico não guarda cada evento) e o heatmap
                        # aceita buckets horários do índice.
                        "_aggregate_fleet", "_HeatmapChart._redraw",
                        "_estimate_now", "_sane_now_eve", "_load_config",
                        "_save_config", "_save_payouts",
                        # F2: a descoberta de Gamelogs e os cantos arredondados
                        # saíram para evetimer/platform/ (fronteira com o SO).
                        "find_gamelog_dir", "apply_round_corners",
                        # ``_log`` deixou de duplicar a linha quando o
                        # stdout é o próprio arquivo (execução via .pyw).
                        "_log"}

DISCONTINUED = {"TimerFrame._open_time_dialog", "TimerFrame._on_time_input",
                "TimerFrame._open_payout_dialog", "TimerFrame._on_register_payout",
                "TimerFrame._detect_from_log", "parse_eve_time",
                "_resolve_eve_payout_time", "EveTimeDialog.__init__",
                "EveTimeDialog._confirm"}

class MigrationIntegrity(unittest.TestCase):
    def test_original_function_and_method_bodies_preserved(self):
        expected = json.loads(Path(__file__).with_name('migration_fingerprints.json').read_text())
        actual = collect_symbols(ROOT)
        deliberately_evolved = DELIBERATELY_EVOLVED
        discontinued = DISCONTINUED
        for name, digest in expected.items():
            if name in discontinued:
                self.assertNotIn(name, actual)
                continue
            if name in deliberately_evolved:
                self.assertIn(name, actual)
                continue
            with self.subTest(symbol=name):
                self.assertIn(name, actual)
                self.assertEqual(
                    hashlib.sha256(canonical_dump(actual[name]).encode()).hexdigest(),
                    digest)

    def test_all_referenced_globals_are_available(self):
        # Finds missing dependencies even in callbacks not executed by headless tests.
        def check(table, namespace, path):
            for symbol in table.get_symbols():
                if symbol.is_global() and symbol.is_referenced():
                    if path.name == "platform.py" and table.get_type() == "module" and symbol.get_name() == "ctypes":
                        continue  # Windows-only guarded DPI initialization.
                    self.assertTrue(symbol.get_name() in namespace or hasattr(builtins, symbol.get_name()),
                                    f'{path}: missing {symbol.get_name()}')
            for child in table.get_children(): check(child, namespace, path)
        for path in (ROOT / 'evetimer').rglob('*.py'):
            if path.name in ('__main__.py', '__init__.py'): continue
            module = importlib.import_module('.'.join(path.relative_to(ROOT).with_suffix('').parts))
            check(symtable.symtable(path.read_text(encoding='utf-8'), str(path), 'exec'), vars(module), path)

    def test_core_has_no_ui_or_service_imports(self):
        for path in (ROOT / 'evetimer/core').glob('*.py'):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse((node.module or '').startswith(('tkinter', 'evetimer.ui', 'evetimer.services')))

    def test_visuals_and_supported_keyboard_bindings(self):
        from evetimer.ui.timer import TimerFrame
        for name in ('_build_full', '_build_compact', '_build_ultra'):
            self.assertTrue(callable(getattr(TimerFrame, name)))
        source = (ROOT / 'evetimer/ui/timer.py').read_text(encoding='utf-8')
        for key in ('<F8>', '<F9>'): self.assertIn(key, source)
        for key in ('<F6>', '<F7>', '<F10>', '<F11>', '<F12>'):
            self.assertNotIn(key, source)
