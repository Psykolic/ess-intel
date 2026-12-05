"""Bootstrap do aplicativo.

Fluxo (especificacao, secao 3, passo 1 — por enquanto apenas o caroco):

1. parse da CLI;
2. logging (arquivo rotativo + console);
3. preferencias: load tolerante; primeira execucao cria `prefs.json`;
4. banco: aplica o schema idempotente;
5. modo CLI (`--print-config` / `--init-db`) encerra sem tocar no Qt;
6. modo grafico: importa PySide6 e abre a janela principal.

Codigos de saida:
- 0  ok
- 2  erro de argumentos (argparse)
- 3  PySide6 ausente (modo grafico pedido sem dependencia de interface)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .config import Preferences
from .db import Database
from .utils import db_path, logs_dir, prefs_path
from .utils.logging import get_logger, reset_logging, setup_logging

EXIT_OK = 0
EXIT_ARGS = 2
EXIT_QT_MISSING = 3
EXIT_NOT_FOUND = 4
EXIT_DATA = 5

log = get_logger("app")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eve_intel",
        description="Painel pessoal de intel para EVE Online.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="mostra paths, preferencias e tabelas do banco; nao abre a GUI",
    )
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="cria/atualiza o schema do banco e sai (nao abre a GUI)",
    )
    parser.add_argument(
        "--reset-config",
        action="store_true",
        help="apaga o prefs.json (backup) e recria com os defaults",
    )
    parser.add_argument(
        "--import-sde",
        metavar="PATH_OU_URL",
        help="importa o SDE (zip/pasta extraida ou URL) e recalcula distâncias do home",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="com --import-sde: substitui a topologia mesmo com dados derivados "
        "(menções, kills, alertas, DOTLAN) no banco",
    )
    parser.add_argument(
        "--set-home",
        metavar="SISTEMA",
        help="define o home (validado contra o SDE), salva prefs e recalcula distâncias",
    )
    parser.add_argument(
        "--distance",
        metavar="SISTEMA",
        help="mostra a distância por gates do sistema até o home atual",
    )
    parser.add_argument(
        "--scan-logs",
        metavar="PASTA",
        nargs="?",
        const="__auto__",
        help="relata os chatlogs encontrados (canal, ouvinte, sessão, encoding) "
        "sem alterar o banco; sem argumento usa a pasta das preferências",
    )
    parser.add_argument(
        "--process-logs",
        metavar="PASTA",
        nargs="?",
        const="__auto__",
        help="processa uma rodada dos chatlogs (watcher + parser/classificador) "
        "e grava eventos, observações e menções no banco; sem argumento usa a "
        "pasta das preferências",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="com --process-logs: analisa as linhas sem gravar eventos e sem "
        "avançar offsets (é seguro rodar em qualquer momento)",
    )
    parser.add_argument(
        "--poll-killboard",
        action="store_true",
        help="uma rodada do feed R2Z2 do zKillboard: busca pacotes novos, "
        "grava kills do escopo local e avança o cursor (requer httpx)",
    )
    parser.add_argument(
        "--kills",
        metavar="SISTEMA",
        nargs="?",
        const="__all__",
        help="lista kills recentes por horário do combate; sem argumento "
        "lista todas, com o nome filtra por sistema",
    )
    parser.add_argument(
        "--dotlan-check",
        metavar="SISTEMA",
        nargs="?",
        const="__home__",
        help="baixa o RSS do DOTLAN do sistema (padrão: o home), interpreta e "
        "mostra a associação a sistema/região SEM gravar (validação)",
    )
    parser.add_argument(
        "--dotlan-import",
        metavar="SISTEMA",
        nargs="?",
        const="__home__",
        help="como --dotlan-check, mas grava os itens (dedupe por item do feed) "
        "e o estado da fonte",
    )
    parser.add_argument(
        "--dotlan-file",
        metavar="ARQUIVO",
        help="com --dotlan-check/--dotlan-import: lê o RSS de um arquivo local "
        "em vez da rede (reprodução de um item capturado)",
    )
    parser.add_argument(
        "--dotlan",
        metavar="SISTEMA",
        nargs="?",
        const="__all__",
        help="lista os itens DOTLAN gravados (sistema + região do sistema)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    # --- preferencias (antes do logging: log_level vem das prefs) --------- #
    p_file = prefs_path(create=True)
    if args.reset_config:
        prefs = Preferences()
        stamp_file = p_file.with_suffix(".json.bak")
        if p_file.exists():
            p_file.replace(stamp_file)
            print(f"prefs antigo movido para {stamp_file}")
        prefs.save(p_file)
    else:
        prefs = Preferences.load(p_file)

    log_file = setup_logging(logs_dir(), level=prefs.log_level)
    log.debug("bootstrap iniciado (log: %s)", log_file)

    db_file = db_path(create=True)
    log.info("prefs: %s (home=%s, faixa=%s-%s jumps)",
             p_file, prefs.home_system, prefs.min_jumps, prefs.max_jumps)

    # --- banco ------------------------------------------------------------ #
    database = Database(db_file)
    conn = database.connect()
    tables = database.init_schema(conn)
    log.info("banco: %s (%d tabelas)", db_file, len(tables))

    # Todo caminho fecha o banco (no Windows um arquivo SQLite aberto impede
    # apagar a pasta; vários _cmd_* retornavam sem fechar).
    gui_mode = False
    try:
        # --- modos de manutencao ---------------------------------------------- #
        if args.import_sde:
            return _cmd_import_sde(conn, database, prefs, p_file, args)

        if args.set_home:
            return _cmd_set_home(conn, database, prefs, p_file, args.set_home)

        if args.distance:
            return _cmd_distance(conn, args.distance, prefs)

        if args.scan_logs:
            return _cmd_scan_logs(conn, args.scan_logs, prefs)

        if args.process_logs:
            return _cmd_process_logs(conn, database, prefs, args.process_logs, args.dry_run)

        if args.poll_killboard:
            return _cmd_poll_killboard(conn, database)

        if args.kills:
            return _cmd_kills(conn, database, args.kills)

        if args.dotlan_check or args.dotlan_import:
            write = bool(args.dotlan_import)
            target = args.dotlan_import if write else args.dotlan_check
            return _cmd_dotlan_feed(conn, database, prefs, target, args.dotlan_file, write=write)

        if args.dotlan:
            return _cmd_dotlan_list(conn, database, args.dotlan)

        if args.print_config:
            report = {
                "version": __version__,
                "paths": {
                    "prefs": str(p_file),
                    "db": str(db_file),
                    "logs_dir": str(logs_dir(create=False)),
                    "app_log": str(log_file) if log_file else None,
                },
                "prefs": prefs.to_json_dict(),
                "sde": _sde_summary(conn),
                "tables": tables,
            }
            print(json.dumps(report, indent=2, ensure_ascii=False))
            database.close()
            return EXIT_OK

        if args.init_db:
            print(f"banco inicializado: {db_file} ({len(tables)} tabelas)")
            database.close()
            return EXIT_OK
        gui_mode = True
    finally:
        database.close()
        if not gui_mode:
            reset_logging()   # CLI encerra: solta o arquivo de log também

    # --- modo grafico ------------------------------------------------------ #
    return _run_gui(prefs, db_file)


# ---------------------------------------------------------------------- #
# Comandos SDE/home                                                       #
# ---------------------------------------------------------------------- #


def _cmd_import_sde(conn, database, prefs, p_file, args) -> int:
    from .db.repositories.sde import SdeImportBlocked
    from .sde import SdeReadError, import_sde
    from .sde.service import (
        HomeNotFound,
        SdeNotImported,
        recompute_distances_for_prefs,
    )

    try:
        version = import_sde(conn, args.import_sde, force=args.force)
    except SdeImportBlocked as exc:
        log.error("%s", exc)
        print(f"erro: {exc}", file=sys.stderr)
        return EXIT_DATA
    except SdeReadError as exc:
        log.error("%s", exc)
        print(f"erro: {exc}", file=sys.stderr)
        return EXIT_NOT_FOUND

    summary = (
        f"SDE {version.build} importado: {version.systems} sistemas, "
        f"{version.regions} regioes, {version.gates} gates"
    )
    print(summary)

    try:
        home_distances = recompute_distances_for_prefs(conn, prefs)
    except (SdeNotImported, HomeNotFound) as exc:
        print(f"aviso: {exc}", file=sys.stderr)
        database.close()
        return EXIT_OK

    prefs.save(p_file)
    print(
        f"home {home_distances.home.name}: distâncias de "
        f"{len(home_distances.distances)} sistemas recalculadas"
    )
    database.close()
    return EXIT_OK


def _cmd_set_home(conn, database, prefs, p_file, name: str) -> int:
    from .sde import SdeReadError
    from .sde.service import set_home

    try:
        set_home(conn, prefs, name)
    except SdeReadError as exc:
        log.error("%s", exc)
        print(f"erro: {exc}", file=sys.stderr)
        return EXIT_NOT_FOUND

    prefs.save(p_file)
    print(f"home definido: {prefs.home_system} (distancias recalculadas)")
    database.close()
    return EXIT_OK


def _cmd_distance(conn, name: str, prefs) -> int:
    from .sde import SdeReadError
    from .sde.service import HomeNotFound, SdeNotImported, distance_to

    try:
        system, distance = distance_to(conn, prefs, name)
    except SdeReadError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return EXIT_NOT_FOUND
    except (HomeNotFound, SdeNotImported) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return EXIT_DATA

    if distance is None:
        print(f"{system.name}: sem rota por gates")
    else:
        print(f"{system.name}: {distance} jumps do home {prefs.home_system}")
    return EXIT_OK


def _sde_summary(conn) -> dict[str, str] | None:
    from .db.repositories.sde import current_version

    return current_version(conn)


# ---------------------------------------------------------------------- #
# Chatlogs                                                               #
# ---------------------------------------------------------------------- #


def _cmd_scan_logs(conn, argument: str, prefs) -> int:
    """Relata os chatlogs da pasta (sem tocar no banco)."""
    from datetime import datetime

    from .logs.discover import (
        default_chatlogs_dir,
        describe_file,
        iter_log_files,
    )

    folder = argument
    if folder == "__auto__":
        folder = prefs.log_folder or default_chatlogs_dir()
    if not folder:
        print("erro: pasta de chatlogs desconhecida; use --scan-logs <pasta>", file=sys.stderr)
        return EXIT_NOT_FOUND

    target = Path(folder)
    if not target.is_dir():
        print(f"erro: pasta nao encontrada: {target}", file=sys.stderr)
        return EXIT_NOT_FOUND

    now = datetime.now()
    known = {row["path"]: row for row in conn.execute("SELECT * FROM log_files")}

    print(f"pasta: {target}")
    files = iter_log_files(target)
    if not files:
        print("nenhum arquivo .txt encontrado")
        return EXIT_OK

    print(f"{'canal':<22} {'ouvinte':<20} {'sessão':<20} {'enc.':<10} {'bytes':>8}  política")
    total = 0
    for path in files:
        try:
            meta = describe_file(path)
        except OSError as exc:
            print(f"erro lendo {path.name}: {exc}", file=sys.stderr)
            continue

        if str(meta.path) in known:
            row = known[str(meta.path)]
            policy = f"retomada em {row['offset']}"
        elif meta.started_at is not None and meta.started_at > now:
            policy = "do cabeçalho (sessão nova)"
        else:
            policy = f"do fim (histórico, {meta.size_bytes} bytes)"

        print(
            f"{meta.channel[:22]:<22} {meta.listener[:20]:<20} "
            f"{meta.session_started_raw[:20]:<20} {meta.encoding[:10]:<10} "
            f"{meta.size_bytes:>8}  {policy}"
        )
        total += 1

    print(f"\n{total} arquivo(s) encontrado(s)")
    return EXIT_OK


def _cmd_process_logs(conn, database, prefs, argument: str, dry_run: bool) -> int:
    """Uma rodada do pipeline de intel (2B) sobre a pasta de chatlogs.

    Watcher → parser → classificador → resolução (SDE + vocabulário) →
    persistência em transação única. Sem Qt e sem som (fases 2C/2D).
    """

    from .intel import AlertPolicy
    from .intel.processor import IntelProcessor
    from .intel.vocabulary import Vocabulary
    from .logs.discover import default_chatlogs_dir, eve_clock_now
    from .logs.watcher import ChatlogWatcher
    from .utils import vocabulary_path

    folder = argument
    if folder == "__auto__":
        folder = prefs.log_folder or default_chatlogs_dir()
    if not folder:
        print(
            "erro: pasta de chatlogs desconhecida; use --process-logs <pasta>",
            file=sys.stderr,
        )
        return EXIT_NOT_FOUND

    target = Path(folder)
    if not target.is_dir():
        print(f"erro: pasta nao encontrada: {target}", file=sys.stderr)
        return EXIT_NOT_FOUND

    vocabulary = Vocabulary.load_or_seed(vocabulary_path(), seed=prefs.vocabulary)
    player = _null_player()  # a GUI toca de verdade; na CLI só registramos
    policy = AlertPolicy.from_prefs(prefs) if not dry_run else None
    processor = IntelProcessor(
        conn,
        vocabulary=vocabulary,
        persist=not dry_run,
        # canais escolhidos na configuração; lista vazia = todos os canais
        channels=prefs.channels or None,
        policy=policy,
        player=player,
        on_alert=_print_alert,
    )

    pending_alerts: list = []
    processor.on_alert = lambda event_id, plan: pending_alerts.append((event_id, plan))

    def handle(line) -> None:
        if dry_run:
            event = processor.analyze_line(line)
            if event is not None:
                _print_event_line(event, marker="NOVO")
            return
        result = processor.process_line(line)
        if result is not None:
            _print_event_line(
                result.event, marker="NOVO" if result.new_event else "dup "
            )
        # o som vem depois do evento, na ordem em que foi registrado
        for event_id, plan in pending_alerts:
            _print_alert(event_id, plan)
        pending_alerts.clear()

    watcher = ChatlogWatcher(
        folder=target,
        conn=conn,
        app_started_at=eve_clock_now(),
        on_line=handle,
        persist_offsets=not dry_run,
    )
    watcher.poll_once()

    stats = processor.stats
    mode = "dry-run: nada gravado" if dry_run else "gravado no banco"
    print(f"\nrodada {mode}")
    print(
        f"linhas: {stats.lines_seen} vistas, {stats.messages} mensagens, "
        f"{stats.noise} sem intel"
        + (f", {stats.other_channel} de canais não escolhidos" if stats.other_channel else "")
    )
    print(
        f"eventos: {stats.events_new} novos, {stats.events_duplicate} duplicados; "
        f"{stats.observations} observacoes, {stats.mentions} mencoes"
    )
    if stats.alerts_recorded:
        print(
            f"alertas: {stats.alerts_recorded} som(ns) — um por evento "
            f"(faixa {prefs.min_jumps}-{prefs.max_jumps} jumps do home "
            f"{prefs.home_system})"
        )
    if stats.ambiguous_mentions:
        print(
            f"mencoes ambiguas: {stats.ambiguous_mentions} "
            "(som suprimido, evidencia mantida)"
        )
    if stats.unresolved_tokens:
        joined = ", ".join(stats.unresolved_tokens)
        print(f"tokens nao resolvidos (revisar vocabulary.yaml): {joined}")
    if stats.sde_missing:
        print(
            f"aviso: {stats.sde_missing} mensagem(ns) com SDE nao importado "
            "(nenhum evento criado)",
            file=sys.stderr,
        )
    database.close()
    return EXIT_OK


def _cmd_poll_killboard(conn, database) -> int:
    """Uma rodada do feed R2Z2 (especificação, seção 2)."""
    from .zkill import ZKillClient, ZKillProcessor

    processor = ZKillProcessor(conn, client=ZKillClient())
    report = processor.poll_once()
    stats = report.stats

    if report.started_at_tip:
        print(f"zkillboard: cursor iniciado na ponta {stats.cursor_after}")
        database.close()
        return EXIT_OK

    if report.up_to_date:
        print(f"zkillboard: nada novo (cursor em {stats.cursor_after})")
        database.close()
        return EXIT_OK

    if report.error:
        log.error("zkillboard: %s", report.error)
        print(f"erro: {report.error}", file=sys.stderr)
        database.close()
        return EXIT_DATA

    print(
        f"zkillboard: {stats.packages} pacote(s), {stats.kills_new} kill(s) nova(s), "
        f"{stats.kills_duplicate} duplicada(s), {stats.out_of_scope} fora do escopo"
    )
    if stats.gap_detected:
        print(
            f"  lacuna detectada; retomando em {stats.cursor_after} "
            f"({stats.recovered_kills} kill(s) de recuperação sem destaque)"
        )
    if stats.not_found_at_tip:
        print("  ponta ainda não publicada; cursor mantido")
    database.close()
    return EXIT_OK


def _cmd_kills(conn, database, argument: str) -> int:
    """Kills recentes por horário do combate (opcionalmente de um sistema)."""
    from .db.repositories.kills import list_kills
    from .db.repositories.systems import find_system
    from .utils.links import zkill_kill_url

    system_id = None
    if argument != "__all__":
        system = find_system(conn, argument)
        if system is None:
            print(f"erro: sistema nao encontrado: {argument}", file=sys.stderr)
            database.close()
            return EXIT_NOT_FOUND
        system_id = system.system_id

    rows = list_kills(conn, system_id=system_id, limit=20)
    if not rows:
        print("nenhuma kill no banco" + ("" if system_id is None else " para este sistema"))
        database.close()
        return EXIT_OK

    print(f"{'combate (EVE)':<20} {'sistema':<14} {'killmail':>10}  origem")
    for row in rows:
        url = row["zkill_url"] or zkill_kill_url(row["killmail_id"])
        print(f"{row['combat_at'][:19]:<20} {row['system_name'][:14]:<14} "
              f"{row['killmail_id']:>10}  {url}")
    database.close()
    return EXIT_OK


def _cmd_dotlan_feed(conn, database, prefs, target: str, file_arg, *, write: bool) -> int:
    """RSS do DOTLAN: validação (`--dotlan-check`) ou importação."""
    from .dotlan import check_feed, import_feed, kind_of

    feed_key = prefs.home_system if target == "__home__" else target
    body = None
    source = None
    if file_arg:
        path = Path(file_arg)
        if not path.is_file():
            print(f"erro: arquivo nao encontrado: {path}", file=sys.stderr)
            database.close()
            return EXIT_NOT_FOUND
        body = path.read_bytes()
        source = str(path)

    run = import_feed if write else check_feed
    report = run(conn, feed_key, body=body, source=source)
    print(f"dotlan: feed {feed_key} ({report.source})")
    if report.error:
        log.error("dotlan: %s", report.error)
        print(f"erro: {report.error}", file=sys.stderr)
        database.close()
        return EXIT_DATA

    if not report.title_matches:
        print(f"  atenção: título do feed '{report.feed_title}' não cita {feed_key}")
    for item, assoc in report.entries:
        target_text = f"{assoc.kind}: {assoc.label}" if assoc.is_linked else (
            f"nenhuma ({assoc.reason})"
        )
        print(f"  {item.published_at[:16]}  [{kind_of(item.category)}] {item.category}")
        print(f"      {item.title}")
        print(f"      associação {target_text} · fonte {item.link}")
    summary = (
        f"dotlan: {len(report.entries)} item(ns), {report.linked} associado(s), "
        f"{report.skipped} ignorado(s)"
    )
    if write:
        summary += f", {report.new} novo(s), {report.duplicates} duplicado(s)"
        if report.promoted:
            summary += f" ({report.promoted} ganharam associação)"
    else:
        summary += " · nada gravado (validação)"
    print(summary)
    if report.entries and report.linked == 0:
        print("  sem associação confiável: importe o SDE ou confira o sistema do feed")
    database.close()
    return EXIT_OK


def _cmd_dotlan_list(conn, database, argument: str) -> int:
    from .db.repositories.dotlan import list_dotlan_events
    from .db.repositories.systems import find_system

    if argument == "__all__":
        rows = list_dotlan_events(conn, limit=30)
    else:
        system = find_system(conn, argument)
        if system is None:
            print(f"erro: sistema nao encontrado: {argument}", file=sys.stderr)
            database.close()
            return EXIT_NOT_FOUND
        rows = list_dotlan_events(
            conn, system_id=system.system_id, region_id=system.region_id, limit=30
        )
    if not rows:
        print("nenhum item DOTLAN no banco")
        database.close()
        return EXIT_OK
    print(f"{'publicação (UTC)':<17} {'alvo':<22} título · fonte")
    for row in rows:
        target = row["system_name"] or row["region_name"] or "—"
        print(f"{row['published_at'][:16]:<17} {target[:22]:<22} {row['title']} · {row['link']}")
    database.close()
    return EXIT_OK


def _null_player():
    """Player mudo: na CLI o som é apenas registrado (a GUI toca de verdade)."""
    from .audio import NullSoundPlayer

    return NullSoundPlayer()


def _print_alert(event_id: int, plan) -> None:
    print(f"        SOM: {plan.reason}")


def _print_event_line(event, *, marker: str) -> None:
    from .intel import DIRECTION

    parts = []
    for mention in event.mentions:
        label = mention.system_name or ("ambiguo" if mention.ambiguous else "?")
        detail = f"{mention.mention_class}:{label}"
        if mention.mention_class == DIRECTION and mention.direction_to_id is not None:
            detail = (
                f"{mention.mention_class}:"
                f"{mention.direction_from_id}->{mention.direction_to_id}"
            )
        elif mention.quantity:
            sign = "+" if mention.quantity > 0 else ""
            detail = f"{detail} {sign}{mention.quantity}"
        parts.append(detail)
    print(
        f"[{marker}] {event.channel} | {event.author} | {event.eve_time_raw} | "
        f"{event.original_text.strip()}"
    )
    print(f"        -> {'; '.join(parts)}")


def _run_gui(prefs: Preferences, db_file: Path) -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:  # PySide6 ausente: CLI ainda funciona
        log.error("PySide6 nao disponivel (%s); instale com: pip install PySide6", exc)
        print(
            "PySide6 nao encontrado. A interface grafica precisa de:\n"
            "    pip install PySide6\n"
            "As tarefas de manutencao continuam disponiveis via --print-config/--init-db.",
            file=sys.stderr,
        )
        return EXIT_QT_MISSING

    from .ui.main_window import MainWindow
    from .ui.theme import apply_theme

    qt_app = QApplication(sys.argv[:1])
    qt_app.setApplicationName("EVE Intel")
    qt_app.setApplicationVersion(__version__)
    apply_theme(qt_app, prefs.theme)

    window = MainWindow(prefs=prefs, db_path=db_file, live=True)
    window.show()
    return int(qt_app.exec())
