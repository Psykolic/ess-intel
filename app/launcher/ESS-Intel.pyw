"""ESS-Intel — lançador da prévia sem console (duplo clique no Windows).

1ª vez (ou quando o requisito muda): cria ``.venv`` ao lado deste arquivo,
atualiza o pip e instala ``PySide6>=6.7`` mais as dependências de runtime do
intel (``watchdog``, ``httpx``, ``PyYAML``) e do login ESI
(``PyJWT[crypto]>=2.8,<3``, ``keyring>=25,<27`` — as mesmas de
``ess/requirements-esi.txt``), mostrando o progresso numa janelinha. Depois
reabre este mesmo arquivo com o pythonw do ``.venv`` e roda ``ess_intel``
(com ``ROOT/app`` no ``sys.path``).

Sem console, erro só aparece em caixa de diálogo; o detalhe fica em
``instalacao.log`` (instalação) ou ``erro_ao_abrir.log`` (abertura), nesta pasta.

Uso por terminal: ``python ESS-Intel.pyw --verificar`` só diz o que faria.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
# Runtime do app: PySide6 + as dependências de intel/pyproject.toml + as do
# login ESI (ess/requirements-esi.txt, importadas por esi_auth.py). A lista
# fica aqui (o lançador é autossuficiente dentro do pacote); o teste do app
# falha se ela divergir da do pyproject.toml do intel ou perder uma linha de
# ess/requirements-esi.txt.
REQUIREMENTS = [
    "PySide6>=6.7",
    "watchdog>=4.0",
    "httpx>=0.27",
    "PyYAML>=6.0",
    "PyJWT[crypto]>=2.8,<3",
    "keyring>=25,<27",
]
MIN_PYTHON = (3, 10)
WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if WINDOWS else 0   # CREATE_NO_WINDOW: pip sem console piscando


def marker_path() -> Path:
    return VENV / "ess-intel-instalado.txt"


def install_log_path() -> Path:
    return ROOT / "instalacao.log"


def crash_log_path() -> Path:
    return ROOT / "erro_ao_abrir.log"


def venv_python(gui: bool = False) -> Path:
    if WINDOWS:
        return VENV / "Scripts" / ("pythonw.exe" if gui else "python.exe")
    return VENV / "bin" / "python"


def running_in_venv() -> bool:
    return Path(sys.prefix).resolve() == VENV.resolve()


def requirement_hash() -> str:
    """Hash da lista inteira: mudar qualquer requisito refaz o ``.venv``."""
    payload = "\n".join(REQUIREMENTS)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def venv_ready() -> bool:
    """``.venv`` completo: Python e pip (uma criação interrompida deixa sem pip)."""
    if not venv_python().exists():
        return False
    return any(VENV.glob("Lib/site-packages/pip")) or any(
        VENV.glob("lib/python*/site-packages/pip"))


def needs_install() -> bool:
    if not venv_ready():
        return True
    try:
        return marker_path().read_text(encoding="utf-8").strip() != requirement_hash()
    except OSError:
        return True


def base_python() -> str:
    """Python que cria o venv: o que roda este arquivo, trocando pythonw → python."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def python_ok() -> bool:
    return sys.version_info[:2] >= MIN_PYTHON and struct.calcsize("P") == 8


def old_python_message() -> str:
    bits = struct.calcsize("P") * 8
    return (
        "O ESS-Intel precisa de Python 3.10+ 64-bit.\n"
        f"Este Python é {sys.version.split()[0]} ({bits}-bit).\n\n"
        "Instale o Python 3.10 ou mais novo (64-bit) em python.org e abra este arquivo de novo."
    )


# ---------------------------------------------------------------------- #
# Pasta e pacote (recusa antes de criar o .venv)                          #
# ---------------------------------------------------------------------- #


def _normalized(path: str | Path) -> Path:
    """Caminho absoluto com a caixa do sistema (comparação no Windows)."""
    return Path(os.path.normcase(os.path.abspath(str(path))))


def _zip_from_explorer_problem() -> str | None:
    """Pasta temporária do Explorer (``x.zip.8bf``, ``Temp1_x.zip``) não serve."""
    root = _normalized(ROOT)
    temp = _normalized(tempfile.gettempdir())
    try:
        relative = root.relative_to(temp)
    except ValueError:   # fora do temporário (ou outro disco no Windows)
        return None
    if any(".zip" in part.lower() for part in relative.parts):
        return (
            "O ESS-Intel foi aberto de dentro de um arquivo .zip.\n\n"
            "No Explorer, clique com o botão direito no .zip e escolha "
            "\"Extrair tudo\" para uma pasta curta, por exemplo C:\\ESS-Intel, "
            "e abra o ESS-Intel.pyw de lá."
        )
    return None


def _incomplete_package_problem() -> str | None:
    """O pacote tem de trazer ``app/ess_intel`` ao lado deste lançador."""
    if (ROOT / "app" / "ess_intel").is_dir():
        return None
    return (
        "O pacote do ESS-Intel está incompleto (falta a pasta app/ess_intel).\n\n"
        "Use \"Extrair tudo\" no .zip para uma pasta curta, "
        "por exemplo C:\\ESS-Intel, e abra o ESS-Intel.pyw de lá."
    )


def _long_path_problem() -> str | None:
    """No Windows, instalar num caminho muito longo quebra o pip."""
    if not WINDOWS or not needs_install() or len(str(ROOT)) <= 100:
        return None
    return (
        "O caminho da pasta do ESS-Intel é longo demais para instalar.\n\n"
        "Mova ou extraia o pacote para uma pasta curta, "
        "por exemplo C:\\ESS-Intel, e abra o ESS-Intel.pyw de lá."
    )


def package_problem() -> str | None:
    """Primeiro impedimento da pasta atual, ou ``None`` se pode seguir."""
    return (_zip_from_explorer_problem()
            or _incomplete_package_problem()
            or _long_path_problem())


# ---------------------------------------------------------------------- #
# Instalação (com janelinha de progresso)                                 #
# ---------------------------------------------------------------------- #


def install_steps() -> list[tuple[str, list[str]]]:
    steps = []
    if not venv_ready():
        steps.append(("Criando o ambiente Python (.venv)…",
                      [base_python(), "-m", "venv", "--clear", str(VENV)]))
    py = str(venv_python())
    steps.append(("Atualizando o pip…", [py, "-m", "pip", "install", "--upgrade", "pip"]))
    steps.append(("Instalando o ESS-Intel e dependências (PySide6 é grande; alguns minutos)…",
                  [py, "-m", "pip", "install", *REQUIREMENTS]))
    return steps


def run_install(report) -> str | None:
    """Executa os passos; devolve None se deu certo, senão a mensagem de erro."""
    log_path = install_log_path()
    with open(log_path, "w", encoding="utf-8") as log:
        for title, command in install_steps():
            report(title)
            log.write(f"$ {' '.join(command)}\n")
            log.flush()
            process = subprocess.Popen(
                command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
            )
            for line in process.stdout:
                log.write(line)
                report(None, line.strip())
            if process.wait() != 0:
                log.flush()
                if command[1:3] == ["-m", "venv"]:
                    shutil.rmtree(VENV, ignore_errors=True)   # nada de .venv pela metade
                return f"{title}\nfalhou (código {process.returncode}). Detalhes em:\n{log_path}"
    marker_path().parent.mkdir(parents=True, exist_ok=True)
    marker_path().write_text(requirement_hash(), encoding="utf-8")
    return None


def install_with_window() -> bool:
    try:
        import tkinter as tk
        from tkinter import messagebox
    except ImportError:   # sem tkinter: instala às cegas e confia no log
        return run_install(lambda *_: None) is None

    root = tk.Tk()
    root.title("ESS-Intel — primeira execução")
    root.geometry("560x150")
    root.configure(bg="#0a101a")
    title = tk.Label(root, text="Preparando…", fg="#4fd1ff", bg="#0a101a",
                     font=("Segoe UI", 11, "bold"), anchor="w", justify="left", wraplength=530)
    title.pack(fill="x", padx=14, pady=(16, 6))
    detail = tk.Label(root, text="", fg="#8facc4", bg="#0a101a", font=("Segoe UI", 9),
                      anchor="w", justify="left", wraplength=530)
    detail.pack(fill="x", padx=14)
    result: dict[str, str | None] = {}

    def report(step: str | None, line: str = "") -> None:
        root.after(0, lambda: (step and title.config(text=step),
                               line and detail.config(text=line[:160])))

    def work() -> None:
        try:
            result["error"] = run_install(report)
        except Exception as exc:   # ex.: Python sem o módulo venv
            result["error"] = f"{type(exc).__name__}: {exc}\nDetalhes em {install_log_path()}"
        root.after(0, root.quit)

    threading.Thread(target=work, daemon=True).start()
    root.mainloop()
    error = result.get("error")
    if error:
        messagebox.showerror("ESS-Intel — falha na instalação", error)
    root.destroy()
    return error is None


# ---------------------------------------------------------------------- #
# Abrir o app                                                             #
# ---------------------------------------------------------------------- #


def launch_from_venv() -> None:
    """Reabre este arquivo com o pythonw do .venv (processo separado)."""
    subprocess.Popen([str(venv_python(gui=True)), str(Path(__file__).resolve())],
                     cwd=ROOT, creationflags=NO_WINDOW)


def run_app() -> int:
    """Já dentro do .venv: roda a janela; erro vira caixa de diálogo + log."""
    app_path = str(ROOT / "app")
    sys.path.insert(0, app_path)
    try:
        runpy.run_module("ess_intel", run_name="__main__")
        return 0
    except SystemExit as exc:
        return int(exc.code or 0)
    except Exception:
        text = traceback.format_exc()
        log_path = crash_log_path()
        log_path.write_text(text, encoding="utf-8")
        _show_error("ESS-Intel — erro ao abrir",
                    f"{text.strip().splitlines()[-1]}\n\nDetalhes em:\n{log_path}")
        return 1
    finally:
        with contextlib.suppress(ValueError):
            sys.path.remove(app_path)


def _show_error(title: str, message: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(title, message)
        root.destroy()
    except Exception:
        pass   # sem tkinter: fica o arquivo de log


def describe() -> int:
    """``--verificar``: só imprime o que faria, sem criar nada."""
    print(f"pasta: {ROOT}")
    problem = package_problem()
    if problem:
        print(problem)
    print(f"dentro do .venv: {running_in_venv()}")
    print(f"precisa instalar: {needs_install()}")
    print(f"requisitos: {', '.join(REQUIREMENTS)}")
    if not python_ok():
        print(old_python_message())
    if needs_install():
        for title, command in install_steps():
            print(f"  {title}\n    {' '.join(command)}")
    else:
        print(f"abrir com: {venv_python(gui=True)} (ess_intel)")
    return 0


def main(argv: list[str]) -> int:
    if "--verificar" in argv:
        return describe()
    if not python_ok():
        _show_error("ESS-Intel — Python antigo", old_python_message())
        return 1
    problem = package_problem()
    if problem:
        _show_error("ESS-Intel — pasta não suportada", problem)
        return 1
    if running_in_venv():
        return run_app()
    if needs_install() and not install_with_window():
        return 1
    launch_from_venv()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
