"""Smoke local (sem rede): ZKillClient real (httpx) contra http.server.

Escreve pacotes no formato R2Z2 em um diretório servido por um servidor HTTP
de teste, aponta o cliente para ele e roda o processor completo (cursor,
pacotes, kills) — verificando o transporte httpx que os testes com fetcher
injetado não exercitam. Duas rodadas: alcançar a ponta e 404 na ponta.
Não toca a internet.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from eve_intel.db import Database
from eve_intel.db.repositories.kills import get_cursor, list_kills, save_cursor
from eve_intel.sde import import_sde
from eve_intel.zkill import ZKillClient
from eve_intel.zkill.processor import ZKillProcessor
from tests.factories import make_sde_dir
from tests.zkill_factories import kill_item, package

TIP = 500


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:  # silencia o acesso do servidor local
        return


def write_sequence(feed: Path, sequence: int) -> None:
    (feed / "sequence.json").write_text(
        json.dumps({"sequence": sequence}), encoding="utf-8"
    )


def write_feed(feed: Path) -> None:
    feed.mkdir(parents=True, exist_ok=True)
    write_sequence(feed, TIP)
    # 498: kill válida + item lixo (descartado pelo parser) + kill de sistema
    # fora do SDE local (descartada pelo escopo, mas o cursor avança)
    (feed / "498.json").write_text(
        json.dumps(
            package(
                kill_item(killmail_id=900001, solar_system_id=101),
                {"killmail_id": "lixo"},
                kill_item(killmail_id=900004, solar_system_id=999999),
            )
        ),
        encoding="utf-8",
    )
    (feed / "499.json").write_text(
        json.dumps(package(kill_item(killmail_id=900002, solar_system_id=102))),
        encoding="utf-8",
    )
    (feed / "500.json").write_text(
        json.dumps(package(kill_item(killmail_id=900003, solar_system_id=101))),
        encoding="utf-8",
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        feed = base / "feed"
        write_feed(feed)
        handler = partial(QuietHandler, directory=str(feed))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{port}"

        database = Database(base / "intel.db")
        conn = database.connect()
        database.init_schema(conn)
        import_sde(conn, make_sde_dir(base))
        # cursor em 497: a rodada varre 498, 499 e 500 (a ponta do momento)
        save_cursor(conn, TIP - 3)

        client = ZKillClient(
            sequence_url=f"{origin}/sequence.json",
            package_url=f"{origin}/{{sequence}}.json",
            min_interval_s=0.0,
        )
        processor = ZKillProcessor(conn, client=client, max_packages=10)
        first = processor.poll_once()
        kills_after_first = [row["killmail_id"] for row in list_kills(conn)]
        cursor = get_cursor(conn)

        print("--- rodada 1: 498, 499, 500 ---")
        print(f"pacotes lidos  : {first.stats.packages}")
        print(f"kills novas    : {first.stats.kills_new}")
        print(f"fora do escopo : {first.stats.out_of_scope}")
        print(f"kills no banco : {kills_after_first}")
        print(f"cursor         : {cursor.sequence if cursor else None}")
        print(f"gap detectado  : {first.stats.gap_detected}")

        # rodada 2: ponta adianta sem pacote publicado (404 na ponta)
        write_sequence(feed, TIP + 1)
        second = processor.poll_once()
        kills_after_second = [row["killmail_id"] for row in list_kills(conn)]
        cursor2 = get_cursor(conn)

        print("--- rodada 2: ponta adianta (404) ---")
        print(f"pacotes lidos  : {second.stats.packages}")
        print(f"kills novas    : {second.stats.kills_new}")
        print(f"404 na ponta   : {second.stats.not_found_at_tip}")
        print(f"cursor         : {cursor2.sequence if cursor2 else None}")
        print(f"kills no banco : {kills_after_second}")

        server.shutdown()
        database.close()

        problems = []
        if first.stats.packages != 3:
            problems.append(f"pacotes lidos: {first.stats.packages} != 3")
        if kills_after_first != [900003, 900002, 900001]:
            problems.append(f"kills: {kills_after_first}")
        if first.stats.kills_new != 3:
            problems.append(f"kills novas: {first.stats.kills_new} != 3")
        if first.stats.out_of_scope != 1:
            problems.append(f"fora do escopo: {first.stats.out_of_scope} != 1")
        if cursor is None or cursor.sequence != TIP or cursor.gap_detected:
            problems.append(f"cursor apos rodada 1: {cursor}")
        if first.stats.gap_detected:
            problems.append("gap detectado sem motivo")
        if second.stats.packages != 0 or second.stats.not_found_at_tip != 1:
            problems.append(
                f"rodada 2: pacotes={second.stats.packages} 404={second.stats.not_found_at_tip}"
            )
        if kills_after_second != kills_after_first:
            problems.append("rodada 2 gravou kills novas")
        if cursor2 is None or cursor2.sequence != TIP:
            problems.append(f"cursor nao ficou na ponta publicada: {cursor2}")

        if problems:
            print("FALHOU: " + "; ".join(problems))
            return 1
        print("SMOKE OK")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
