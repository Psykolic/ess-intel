"""EVE Timer: config.storage.

Arquivos locais em ``~/.evetimer/``. Estado e configuração usam escrita
atômica (arquivo temporário + ``os.replace``) para não corromper em queda.

O log do aplicativo fica em ``evetimer/log.py``; aqui só se decide **onde** os
arquivos moram.
"""

import json
import os
import shutil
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


def backup_json(path, keep=5):
    """Rotaciona copias do arquivo: .1.bak ate .keep.bak.

    Devolve a lista dos caminhos existentes (.1.bak ... .keep.bak).
    Arquivo inexistente ou path vazio devolve [] e nao cria nada.
    """
    if not path or not os.path.isfile(path):
        return []
    # Deslocar backups existentes para baixo: .{N-1}.bak -> .{N}.bak,
    # de N = keep ate 2 (ordem decrescente para nao sobrepor antes da hora)
    for n in range(keep, 1, -1):
        src = f"{path}.{n - 1}.bak"
        dst = f"{path}.{n}.bak"
        if os.path.isfile(src):
            shutil.copy2(src, dst)
    # Copiar arquivo atual para .1.bak
    shutil.copy2(path, f"{path}.1.bak")
    # Apagar .{keep+1}.bak e acima (sobras de execucoes antigas)
    for n in range(keep + 1, keep * 2 + 1):
        old = f"{path}.{n}.bak"
        if os.path.isfile(old):
            os.unlink(old)
    # Devolver caminhos .1.bak ... .keep.bak que existam
    result = []
    for n in range(1, keep + 1):
        p = f"{path}.{n}.bak"
        if os.path.isfile(p):
            result.append(p)
    return result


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
        backup_json(_CONFIG_PATH, keep=5)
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
