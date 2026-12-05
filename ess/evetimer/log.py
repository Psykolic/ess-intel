"""EVE Timer: log do aplicativo.

No ``.pyw`` nao existe console: ``sys.stdout`` e ``sys.stderr`` sao ``None`` e
todo ``print`` iria para lugar nenhum. Aqui eles viram um escritor que
acrescenta em ``~/.evetimer/app.log``, com um prefixo de hora por linha.
"""

from datetime import datetime
import sys
import threading

from evetimer.config.storage import _LOG_PATH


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
