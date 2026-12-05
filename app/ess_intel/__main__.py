"""``python -m ess_intel [--char NOME] [--sem-personagem]``: abre o cronômetro Qt.

Ponto de entrada provisório (o shell único com escolha de personagem é a F4).
F4 no cronômetro abre a janela principal (Dashboard).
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
    parser.add_argument("--char", help="personagem (padrão: Gamelog mais recente)")
    parser.add_argument("--sem-personagem", action="store_true",
                        help="cronômetro manual, sem Gamelog nem Wallet")
    args = parser.parse_args(argv)

    from PySide6.QtWidgets import QApplication

    from ess_intel import palette
    from ess_intel.intel_service import IntelService
    from ess_intel.main_window import MainWindow
    from ess_intel.timer_window import TimerWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("ESS-Intel")
    palette.load_fonts()
    sync = None if args.sem_personagem else pick_character(args.char)
    # F4b: o intel nasce com a abertura do app (não no primeiro F4). Ele pode
    # não subir (avulso aberto, outra instância, falha no bootstrap); nesse
    # caso a fonte lê a ponte em disco e o cronômetro segue como sempre.
    intel = IntelService()
    window = TimerWindow(sync, intel_source=intel.source,
                         intel_beep=False if intel.owns_sound else None)
    main_window: list[MainWindow] = []

    def open_dashboard() -> None:
        # Uma janela principal só, criada no primeiro F4 e reaproveitada depois.
        if not main_window:
            name, log = (sync or {}).get("name"), (sync or {}).get("path")
            main_window.append(MainWindow(name, log, intel_source=intel.source,
                                          intel_service=intel))
            window.theme_changed.connect(lambda _n: main_window[0].apply_theme())
        main_window[0].open()

    def quit_all() -> None:
        if main_window:
            main_window[0].shutdown()
        intel.shutdown()
        app.quit()

    window.dashboard_requested.connect(open_dashboard)
    # A janela principal só esconde ao fechar; o app termina com o cronômetro.
    app.setQuitOnLastWindowClosed(False)
    window.closed.connect(quit_all)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
