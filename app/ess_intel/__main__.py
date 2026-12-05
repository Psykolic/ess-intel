"""``python -m ess_intel [--char NOME] [--sem-personagem]``: abre o ESS-Intel.

Sem ``--char``/``--sem-personagem``, abre primeiro a tela de escolha de
personagem (Gamelogs lidos em thread) e só depois o cronômetro; o escolhido
alimenta o cronômetro e o Dashboard. ``--char NOME`` e ``--sem-personagem``
pulam a tela. F4 no cronômetro abre a janela principal (Dashboard). Fechar a
tela de escolha (X/Esc) encerra o app e desliga o intel; fechá-la para abrir o
cronômetro não encerra nada.
"""

from __future__ import annotations

import argparse
import sys

from ess_intel.paths import add_repo_paths

add_repo_paths()


def pick_character(name: str | None):
    from evetimer.services.gamelogs import scan_listeners

    listeners = scan_listeners()
    if name:
        for item in listeners:
            if item["name"].lower() == name.lower():
                return item
        raise SystemExit(f"personagem não encontrado nos Gamelogs: {name}")
    if not listeners:
        return None
    return max(listeners, key=lambda item: item.get("mtime") or 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ess_intel")
    parser.add_argument("--char", help="personagem (padrão: escolha na tela de início)")
    parser.add_argument("--sem-personagem", action="store_true",
                        help="cronômetro manual, sem Gamelog nem Wallet")
    args = parser.parse_args(argv)

    from PySide6.QtWidgets import QApplication

    from ess_intel import palette
    from ess_intel.intel_service import IntelService
    from ess_intel.main_window import MainWindow
    from ess_intel.timer_window import TimerWindow
    from evetimer.config.storage import _load_config

    app = QApplication(sys.argv[:1])
    app.setApplicationName("ESS-Intel")
    # Fechar a escolha para abrir o cronômetro não pode encerrar o app: o fim
    # é decidido por quit_all (X/Esc na escolha ou fechar o cronômetro).
    app.setQuitOnLastWindowClosed(False)
    palette.load_fonts()
    palette.apply_theme(palette.theme_from_config(_load_config()))
    # ``--char`` lê o Gamelog antes de o intel subir: nome inválido sai sem
    # deixar a thread do intel para trás (comportamento anterior à tela).
    cli_sync = pick_character(args.char) if args.char else None
    # F4b: o intel nasce com a abertura do app (não espera a escolha do
    # personagem). Ele pode não subir (avulso aberto, outra instância, falha no
    # bootstrap); nesse caso a fonte lê a ponte em disco e o cronômetro segue.
    intel = IntelService()

    state: dict = {"sync": None, "timer": None, "main": [], "picker": None}

    def open_dashboard() -> None:
        # Uma janela principal só, criada no primeiro F4 e reaproveitada depois.
        if not state["main"]:
            sync = state["sync"] or {}
            main_window = MainWindow(sync.get("name"), sync.get("path"),
                                     intel_source=intel.source, intel_service=intel)
            state["main"].append(main_window)
            if state["timer"] is not None:
                state["timer"].theme_changed.connect(
                    lambda _n: main_window.apply_theme())
        state["main"][0].open()

    def quit_all() -> None:
        if state["main"]:
            state["main"][0].shutdown()
        intel.shutdown()
        app.quit()

    def start_timer(sync: dict | None) -> None:
        state["sync"] = sync
        window = TimerWindow(sync, intel_source=intel.source,
                             intel_beep=False if intel.owns_sound else None)
        window.dashboard_requested.connect(open_dashboard)
        # A janela principal só esconde ao fechar; o app termina com o cronômetro.
        window.closed.connect(quit_all)
        state["timer"] = window
        window.show()

    def close_picker() -> None:
        picker, state["picker"] = state["picker"], None
        if picker is not None:
            picker.close()

    def choose(sync: dict | None) -> None:
        close_picker()
        start_timer(sync)

    def picker_cancelled() -> None:
        # X/Esc na escolha: encerra tudo (o intel desliga em quit_all).
        state["picker"] = None
        quit_all()

    def open_picker() -> None:
        from ess_intel.character_picker import CharacterPicker

        picker = CharacterPicker()
        state["picker"] = picker
        picker.chosen.connect(lambda item: choose(item))
        picker.manual_requested.connect(lambda: choose(None))
        picker.cancelled.connect(picker_cancelled)
        picker.show()

    if args.sem_personagem:
        start_timer(None)
    elif args.char:
        start_timer(cli_sync)
    else:
        open_picker()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
