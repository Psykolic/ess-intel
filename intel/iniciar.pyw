"""EVE Intel — inicializador sem console (duplo clique no Windows).

1ª vez (ou quando o pyproject.toml muda): cria `.venv` ao lado deste arquivo e
instala o app com `pip install -e .`, mostrando o progresso numa janelinha.
Depois abre o app com o Python do `.venv` (pythonw: sem console).

Dados iniciais: se o pacote traz a pasta `dados` (intel.db com o SDE, prefs.json)
ao lado do programa, cada arquivo é copiado para `%APPDATA%\\EVE-Intel` na
abertura — só se ainda não existir lá (nunca sobrescreve o banco do usuário).

Sem console, erro só aparece em caixa de diálogo; o detalhe fica em
`instalacao.log` (instalação) ou `erro_ao_abrir.log` (abertura), nesta pasta.

Uso por terminal: `python iniciar.pyw --verificar` só diz o que faria.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
MARKER = VENV / "eve-intel-instalado.txt"
INSTALL_LOG = ROOT / "instalacao.log"
CRASH_LOG = ROOT / "erro_ao_abrir.log"
WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if WINDOWS else 0   # CREATE_NO_WINDOW: pip sem console piscando


def venv_python(gui: bool = False) -> Path:
    if WINDOWS:
        return VENV / "Scripts" / ("pythonw.exe" if gui else "python.exe")
    return VENV / "bin" / "python"


def running_in_venv() -> bool:
    return Path(sys.prefix).resolve() == VENV.resolve()


def project_hash() -> str:
    return hashlib.sha256((ROOT / "pyproject.toml").read_bytes()).hexdigest()


def venv_ready() -> bool:
    """`.venv` completo: Python e pip (uma criação interrompida deixa sem pip)."""
    if not venv_python().exists():
        return False
    return any(VENV.glob("Lib/site-packages/pip")) or any(
        VENV.glob("lib/python*/site-packages/pip"))


def needs_install() -> bool:
    if not venv_ready():
        return True
    try:
        return MARKER.read_text(encoding="utf-8").strip() != project_hash()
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
    steps.append(("Instalando o EVE Intel e dependências (PySide6 é grande; alguns minutos)…",
                  [py, "-m", "pip", "install", "-e", str(ROOT)]))
    return steps


def run_install(report) -> str | None:
    """Executa os passos; devolve None se deu certo, senão a mensagem de erro."""
    with open(INSTALL_LOG, "w", encoding="utf-8") as log:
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
                return f"{title}\nfalhou (código {process.returncode}). Detalhes em:\n{INSTALL_LOG}"
    MARKER.write_text(project_hash(), encoding="utf-8")
    return None


def install_with_window() -> bool:
    try:
        import tkinter as tk
        from tkinter import messagebox
    except ImportError:   # sem tkinter: instala às cegas e confia no log
        return run_install(lambda *_: None) is None

    root = tk.Tk()
    root.title("EVE Intel — primeira execução")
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
            result["error"] = f"{type(exc).__name__}: {exc}\nDetalhes em {INSTALL_LOG}"
        root.after(0, root.quit)

    threading.Thread(target=work, daemon=True).start()
    root.mainloop()
    error = result.get("error")
    if error:
        messagebox.showerror("EVE Intel — falha na instalação", error)
    root.destroy()
    return error is None


# ---------------------------------------------------------------------- #
# Abrir o app                                                             #
# ---------------------------------------------------------------------- #


def launch_from_venv() -> None:
    """Reabre este arquivo com o pythonw do .venv (processo separado)."""
    subprocess.Popen([str(venv_python(gui=True)), str(Path(__file__).resolve())],
                     cwd=ROOT, creationflags=NO_WINDOW)


SEED_FILES = ("intel.db", "prefs.json")


def seed_source() -> Path | None:
    """Pasta `dados` do pacote: ao lado do programa (`EVE-Intel/dados`) ou dentro dele."""
    for folder in (ROOT.parent / "dados", ROOT / "dados"):
        if any((folder / name).is_file() for name in SEED_FILES):
            return folder
    return None


def seed_data(target: Path, source: Path | None = None) -> list[str]:
    """Copia os dados iniciais do pacote para a pasta de dados do usuário.

    Só copia o arquivo que ainda **não existe** no destino — nunca sobrescreve
    banco ou preferências de quem já usa o app. Devolve os nomes copiados.
    """
    source = source if source is not None else seed_source()
    if source is None:
        return []
    copied = []
    for name in SEED_FILES:
        origin, destination = source / name, target / name
        if not origin.is_file() or destination.exists():
            continue
        if name == "intel.db" and any(target.glob("intel.db-*")):
            continue   # sobra de WAL de outro banco: não mistura
        target.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".copiando")
        shutil.copyfile(origin, partial)
        os.replace(partial, destination)   # nada de arquivo pela metade
        copied.append(name)
    return copied


def run_app() -> int:
    """Já dentro do .venv: roda a janela; erro vira caixa de diálogo + log."""
    sys.path.insert(0, str(ROOT))
    try:
        from eve_intel.utils.paths import user_data_dir

        seed_data(user_data_dir(create=True))
        from eve_intel.app import main

        return int(main([]) or 0)
    except SystemExit as exc:
        return int(exc.code or 0)
    except Exception:
        text = traceback.format_exc()
        CRASH_LOG.write_text(text, encoding="utf-8")
        _show_error("EVE Intel — erro ao abrir",
                    f"{text.strip().splitlines()[-1]}\n\nDetalhes em:\n{CRASH_LOG}")
        return 1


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


def main(argv: list[str]) -> int:
    if "--verificar" in argv:
        print(f"pasta: {ROOT}")
        print(f"dentro do .venv: {running_in_venv()}")
        print(f"precisa instalar: {needs_install()}")
        print(f"dados iniciais: {seed_source() or 'nenhum (pasta dados ausente)'}")
        for title, command in install_steps() if needs_install() else []:
            print(f"  {title}\n    {' '.join(command)}")
        return 0
    if running_in_venv():
        return run_app()
    if needs_install() and not install_with_window():
        return 1
    launch_from_venv()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
