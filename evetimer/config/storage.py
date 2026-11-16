"""EVE Timer: config.storage.

Arquivos locais em ``~/.evetimer/``. Estado e configuração usam escrita
atômica (arquivo temporário + ``os.replace``) para não corromper em queda.
"""

from datetime import datetime
import json
import os
import sys
import tempfile
import threading


_LOG_DIR = os.path.join(os.path.expanduser("~"), ".evetimer")

# A suíte de testes nunca deve gravar nos dados reais do usuário: o app.log é
# o arquivo enviado junto com os relatos e config/payouts/estado são do app.
_RUNNING_TESTS = "unittest" in sys.modules


try:
    os.makedirs(_LOG_DIR, exist_ok=True)
    _DATA_DIR = (tempfile.mkdtemp(prefix="evetimer-tests-") if _RUNNING_TESTS
                 else _LOG_DIR)
    _LOG_PATH = None if _RUNNING_TESTS else os.path.join(_DATA_DIR, "app.log")
    _CONFIG_PATH = os.path.join(_DATA_DIR, "config.json")
    _PAYOUTS_PATH = os.path.join(_DATA_DIR, "payouts.json")
    _STATE_PATH = os.path.join(_DATA_DIR, "timer_state.json")
    _INDEX_PATH = os.path.join(_DATA_DIR, "log_index.json")
except OSError:
    _LOG_PATH = _CONFIG_PATH = _PAYOUTS_PATH = _STATE_PATH = None
    _INDEX_PATH = None


class _FileWriter:
    """stdout/stderr do ``.pyw``, que não tem console e cai no ``app.log``.

    O ``print()`` entrega o texto em **dois pedaços** (a mensagem e o ``"\\n"``),
    por isso o prefixo de hora precisa ser aplicado por **linha concluída**, não
    por pedaço. Prefixar cada pedaço escrevia ``[hora] msg[hora] `` no arquivo.
    """

    def __init__(self, path):
        self.path = path
        self._pending = ""
        self._lock = threading.Lock()

    def write(self, s):
        if not self.path or not s:
            return
        with self._lock:
            self._pending += s
            if "\n" not in self._pending:
                return
            *complete, self._pending = self._pending.split("\n")
        for line in complete:
            self._write_line(line.rstrip("\r"))

    def _write_line(self, line):
        stamp = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] "
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(f"{stamp}{line}\n")
        except OSError:
            pass

    def flush(self):
        with self._lock:
            pending, self._pending = self._pending, ""
        if pending:
            self._write_line(pending)


def _write_log_lines(msg):
    """Grava ``msg`` no ``app.log`` com um prefixo de hora por linha."""
    if not _LOG_PATH:
        return
    stamp = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] "
    try:
        with open(_LOG_PATH, "a", encoding="utf-8") as f:
            for line in (str(msg).splitlines() or [""]):
                f.write(f"{stamp}{line}\n")
    except OSError:
        pass


def _log(msg):
    written = False
    try:
        if sys.stdout is not None:
            print(msg)
            # No .pyw o stdout é o próprio arquivo de log: gravar de novo aqui
            # duplicaria cada linha (uma com prefixo de hora, outra sem).
            written = (isinstance(sys.stdout, _FileWriter)
                       and sys.stdout.path == _LOG_PATH)
    except Exception: pass
    if written: return
    _write_log_lines(msg)

if sys.stdout is None: sys.stdout = _FileWriter(_LOG_PATH)


if sys.stderr is None: sys.stderr = _FileWriter(_LOG_PATH)


def _atomic_write_json(path, payload):
    """Grava JSON de forma atômica; devolve ``True`` em caso de sucesso."""
    if not path: return False
    directory = os.path.dirname(path) or "."
    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(prefix=".evetimer-", suffix=".tmp",
                                         dir=directory)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
            f.flush(); os.fsync(f.fileno())
        os.replace(temp_path, path)
        temp_path = None
        return True
    except (OSError, TypeError, ValueError):
        return False
    finally:
        if temp_path and os.path.exists(temp_path):
            try: os.unlink(temp_path)
            except OSError: pass


_config_cache = {'signature': None, 'data': {}}
_config_lock = threading.RLock()


def _config_signature():
    try:
        st = os.stat(_CONFIG_PATH)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _load_config():
    if not _CONFIG_PATH: return {}
    signature = _config_signature()
    if signature is None: return {}
    if _config_cache['signature'] == signature:
        return dict(_config_cache['data'])
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
        if not isinstance(data, dict): data = {}
    except Exception:
        return {}
    _config_cache['signature'] = signature
    _config_cache['data'] = data
    return dict(data)


def _save_config(cfg):
    if not _CONFIG_PATH or not isinstance(cfg, dict): return
    with _config_lock:
        if _atomic_write_json(_CONFIG_PATH, cfg):
            _config_cache['signature'] = _config_signature()
            _config_cache['data'] = dict(cfg)


def update_config(**changes):
    """Aplica chaves sem perder escritas concorrentes.

    ``_load_config`` + ``_save_config`` é um lê-modifica-grava: duas telas
    salvando ao mesmo tempo (painel, visual, calibração) perderiam uma chave.
    """
    with _config_lock:
        cfg = _load_config()
        cfg.update(changes)
        _save_config(cfg)
        return dict(cfg)


def mutate_config(mutator):
    """Versão de ``update_config`` para mudanças estruturais (listas etc.).

    ``mutator`` recebe a cópia da configuração e pode alterá-la no lugar ou
    devolver um dicionário novo. Devolve a configuração gravada.
    """
    with _config_lock:
        cfg = _load_config()
        result = mutator(cfg)
        if isinstance(result, dict): cfg = result
        _save_config(cfg)
        return dict(cfg)
