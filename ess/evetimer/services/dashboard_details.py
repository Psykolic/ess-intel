"""Detalhes do dashboard sem toolkit (ESS-Intel F3b 4a).

As abas Economia / Wallet ESI / Combate do painel "Detalhes" do dashboard Tk
(``ess/evetimer/ui/dashboard.py``) viram aqui uma lista de seções prontas para
pintar, sem nenhuma dependência de toolkit. A ordem, os textos e os papéis de
cor são os mesmos do Tk; a tela Qt (tarefa 4b) só traduz cada papel para a sua
paleta.

Regra de negócio: a Wallet ESI é observacional. O crédito da Wallet aparece
apenas nas seções da Wallet; a cascata de Economia continua saindo só do
Gamelog (``calculate_ess_economy``).
"""

from __future__ import annotations

from evetimer.core.metrics import (_aggregate_fleet, _fmt_duration, _fmt_isk,
                                   character_ranking, wallet_age_line)
from evetimer.services.dashboard_model import _net
from evetimer.services.dashboard_text import damage_items, detail_tab_for
from evetimer.services.economy import ESS_WITHDRAWAL_RATE, calculate_ess_economy
from evetimer.services.esi_fleet_wallet import summarize_fleet_wallet

# Papéis de cor aceitos pela tela (nunca uma cor literal).
ROLES = ("text", "live", "sync", "warn", "orange", "alert", "hint", "normal")

# O antigo gráfico de barras usava esta paleta; aqui os mesmos papéis marcam as
# linhas de dano por personagem.
DAMAGE_ROLES = ("live", "sync", "orange", "normal", "alert", "warn")

DEFAULT_WITHDRAWAL_RATE = float(ESS_WITHDRAWAL_RATE)


def _line(label, value, role="text"):
    return (str(label), str(value), role)


def _detail_section(title, lines, metrics=None, subtitle=None):
    """Seção pronta para pintar; a aba sai do próprio título, como no Tk."""
    return {"tab": detail_tab_for(title), "title": title, "subtitle": subtitle,
            "lines": list(lines or []), "metrics": list(metrics or [])}


def _economy_lines(eco, withdrawal_rate, extra=()):
    """Cascata bruto → ESS → payout → desconto → recebido, igual ao Tk."""
    lines = [
        _line("Bounty bruto · 100%", _fmt_isk(eco["bounty_gross"]) + " ISK"),
        _line("− ESS · 40% (fora do total)", _fmt_isk(eco["ess_accrued"]) + " ISK", "sync"),
        _line("= Payout bruto · 60%", _fmt_isk(eco["payout_gross"]) + " ISK"),
        _line("− Desconto · 10% do payout", _fmt_isk(eco["payout_tax"]) + " ISK", "warn"),
        _line("= RECEBIDO LÍQUIDO · 54%", _fmt_isk(eco["payout_net"]) + " ISK", "live"),
        _line(f"Saque do ESS · {withdrawal_rate * 100:g}%",
              _fmt_isk(eco["ess_withdrawal"]) + " ISK", "sync"),
    ]
    lines.extend(extra)
    return lines


def _wallet_info(wallets, character_id):
    info = (wallets or {}).get(character_id)
    return info if isinstance(info, dict) else {}


def _member_log_status(member):
    status = member.get("log_status")
    if status:
        return status
    return "sem Gamelog" if member.get("missing") else "encontrado"


def _wallet_status(info):
    return info.get("status", "indisponível")


def _fleet_wallet_sections(members, wallets, valid_stats, total_isk, withdrawal_rate):
    observed = summarize_fleet_wallet(members, wallets)
    metrics = [
        _line("Payout confirmado (ESI)", f"{observed['wallet_credit']:,.2f} ISK", "live"),
        _line("Personagens ESI", observed["members"], "sync"),
        _line("Wallet disponível", observed["available"], "normal"),
        _line("Wallet parcial / indisponível",
              f"{observed['partial']} / {observed['unavailable']}", "warn"),
    ]
    lines = []
    if not observed["complete"]:
        lines.append(_line("Abrangência", "Parcial · não é total completo", "warn"))
    age = wallet_age_line(observed.get("data_at"), observed.get("refresh_at"))
    if age:
        lines.append(_line("Idade do dado", age, "hint"))
    sections = [_detail_section(
        "💳 WALLET ESI · TOTAL DA FLEET", lines, metrics,
        "Créditos líquidos de personagens autorizados; não se somam às estimativas Gamelog.")]

    # A comparação só existe com crédito observado e pelo menos um log válido.
    if observed["wallet_credit"] and valid_stats:
        eco_now = calculate_ess_economy(total_isk, withdrawal_rate)
        projection = float(eco_now["payout_net"])
        paid = float(observed["wallet_credit"])
        ratio = paid / projection * 100 if projection else 0.0
        gap = (paid - projection) / projection * 100 if projection else 0.0
        difference = paid - projection
        comparison = [
            _line("Recebido projetado · 54%", _fmt_isk(projection) + " ISK"),
            _line("Pago na Wallet", _fmt_isk(paid) + " ISK", "live"),
            _line("Razão pago/recebido", f"{ratio:.2f}%",
                  "sync" if 90 <= ratio <= 110 else "warn"),
            _line("Diferença",
                  ("+" if difference >= 0 else "-") + _fmt_isk(abs(difference)) + " ISK",
                  "normal"),
        ]
        sections.append(_detail_section(
            "⚖ RECEBIDO (54%) × PAGO (WALLET)", [
                _line("Pago × projetado", f"{gap:+.1f}%",
                      "live" if abs(gap) <= 10 else "warn")],
            comparison,
            "Payout líquido projetado comparado ao crédito líquido da ESI. "
            "A Wallet cobre ~30 dias."))
    return sections


def fleet_details(raw, withdrawal_rate=DEFAULT_WITHDRAWAL_RATE):
    """Seções do painel Detalhes na visão da Fleet (abas Economia/Wallet ESI/Combate).

    ``raw`` é o dict devolvido por ``services.dashboard_model.collect``. Campos
    ausentes nos stats viram 0 ou "—" — esta função nunca levanta exceção por
    dados incompletos.
    """
    raw = raw or {}
    stats = raw.get("stats") or []
    members = raw.get("members") or []
    wallets = raw.get("wallets") or {}
    valid_stats = [s for s in stats if not s.get("error")]
    total_isk = _aggregate_fleet(valid_stats)["total_isk"]

    sections = _fleet_wallet_sections(
        members, wallets, valid_stats, total_isk, withdrawal_rate)

    status_lines = []
    for member in members:
        character_id = member.get("character_id")
        wallet_status = _wallet_status(_wallet_info(wallets, character_id))
        role = ("warn" if wallet_status != "disponível" or member.get("missing")
                else "text")
        status_lines.append(_line(
            member.get("name", "?"),
            f"ID {character_id} · {_member_log_status(member)} · ESI {wallet_status}",
            role))
    sections.append(_detail_section("👥 STATUS DOS PERSONAGENS ESI", status_lines))

    if not valid_stats:
        sections.append(_detail_section("⚠ SEM DADOS", [
            _line("Status", "Nenhum personagem com log válido", "warn")]))
        return sections

    agg = _aggregate_fleet(valid_stats)
    eco = calculate_ess_economy(agg["total_isk"], withdrawal_rate)
    sections.append(_detail_section("💰 ECONOMIA DA FLEET", _economy_lines(eco, withdrawal_rate, [
        _line("Recebido por hora", _fmt_isk(_net(agg["isk_per_hour"])) + " ISK"),
        _line("Eventos bounty", agg["kills"]),
    ])))

    cycles = {row["name"]: row["cycles"] for row in character_ranking(valid_stats)}
    net_total = float(eco["payout_net"]) or 1.0
    member_lines = []
    for member in sorted(valid_stats, key=lambda x: -int(x.get("total_isk", 0) or 0)):
        amount = _net(member.get("total_isk", 0))
        member_lines.append(_line(
            member.get("name", "?"),
            f"{_fmt_isk(amount)} ISK · {_fmt_isk(_net(member.get('isk_per_hour', 0)))}/h · "
            f"{amount / net_total * 100:.1f}% · {cycles.get(member.get('name'), 0)} ciclos"))
    sections.append(_detail_section(
        "👥 POR PERSONAGEM", member_lines, None,
        "Líquido · ISK/h · % da fleet · ciclos"))

    combat_lines = [
        _line(name, _fmt_isk(damage), role)
        for name, damage, role in damage_items(valid_stats, DAMAGE_ROLES)
    ]
    combat_lines.extend([
        _line("Dano causado", f"{agg['damage_dealt']:,}".replace(",", "."), "orange"),
        _line("Dano recebido", f"{agg['damage_taken']:,}".replace(",", "."), "warn"),
        _line("Acertos causados", agg["hits_dealt"]),
        _line("Acertos recebidos", agg["hits_taken"]),
    ])
    sections.append(_detail_section("⚔ COMBATE CONSOLIDADO", combat_lines))

    missing = [m.get("name") for m in members if m.get("missing")]
    if missing:
        sections.append(_detail_section("⚠ LOGS NÃO ENCONTRADOS", [
            _line("Personagem", name, "alert") for name in missing]))
    return sections


def member_details(raw, character_id, withdrawal_rate=DEFAULT_WITHDRAWAL_RATE):
    """Seções do painel Detalhes de um personagem (ou ``[]`` se não estiver no raw)."""
    raw = raw or {}
    stats = raw.get("stats") or []
    wallets = raw.get("wallets") or {}
    stat = next((s for s in stats if s.get("character_id") == character_id), None)
    if stat is None:
        return []

    info = _wallet_info(wallets, character_id)
    sections = []

    summary = info.get("summary")
    if not isinstance(summary, dict):
        summary = None
    total_isk = stat.get("total_isk") or 0
    eco = calculate_ess_economy(total_isk, withdrawal_rate)

    wallet_lines = [_line("Character ID", stat.get("character_id", "—"))]
    status = _wallet_status(info)
    wallet_lines.append(_line("Estado da Wallet", status,
                              "live" if status == "disponível" else "warn"))
    if summary is not None:
        wallet_lines.append(_line(
            "Payout confirmado (ESI)",
            f"{float(summary.get('wallet_credit') or 0):,.2f} ISK", "live"))
        wallet_lines.append(_line("Bounties ESI", summary.get("payout_count", 0)))
        wallet_lines.append(_line(
            "Páginas ESI",
            f"{info.get('pages_read', 0)}/{info.get('pages_total', '?')}"))
        latest = summary.get("latest_payout")
        date = latest.get("date") if isinstance(latest, dict) else None
        if date is not None and hasattr(date, "strftime"):
            wallet_lines.append(_line("Último bounty UTC", date.strftime("%d/%m %H:%M:%S")))
    if info.get("error"):
        wallet_lines.append(_line("Observação ESI", str(info["error"])[:140], "warn"))
    if summary is not None and total_isk:
        paid = float(summary.get("wallet_credit") or 0)
        received = float(eco["payout_net"])
        ratio = paid / received * 100 if received else 0.0
        wallet_lines.append(_line(
            "Recebido (54%) × pago (Wallet)",
            f"{_fmt_isk(received)} × {_fmt_isk(paid)} ISK"))
        wallet_lines.append(_line("Razão pago/recebido", f"{ratio:.2f}%",
                                  "live" if 90 <= ratio <= 110 else "warn"))
    wallet_lines.append(_line(
        "Gamelog", "não encontrado" if stat.get("error") else "encontrado"))
    sections.append(_detail_section(
        "💳 WALLET ESI · POR PERSONAGEM", wallet_lines, None,
        "Por Character ID; crédito líquido não se soma às estimativas do Gamelog."))
    if stat.get("error"):
        sections.append(_detail_section("⚠ SEM DADOS", [
            _line("Status", stat["error"], "warn")]))
        return sections

    biggest = stat.get("biggest_bounty")
    sections.append(_detail_section("💰 ECONOMIA", _economy_lines(eco, withdrawal_rate, [
        _line("Recebido/h", _fmt_isk(_net(stat.get("isk_per_hour", 0))) + " ISK"),
        _line("Recebido/min", _fmt_isk(_net(stat.get("isk_per_min", 0))) + " ISK"),
        _line("Maior bounty (bruto)",
              _fmt_isk(biggest[0]) + " ISK" if biggest else "—"),
    ])))

    period = (f"{stat['session_start']:%d/%m %H:%M} – {stat['session_end']:%H:%M}"
              if stat.get("session_start") else "—")
    sections.append(_detail_section("📈 ATIVIDADE", [
        _line("Período", period),
        _line("Duração analisada", _fmt_duration(stat.get("duration_s", 0))),
        _line("Ciclos de 20 min", stat.get("cycle_count", 0)),
        _line("Eventos de bounty",
              stat.get("kill_events", len(stat.get("bounty_events") or []))),
    ]))

    sections.append(_detail_section("⚔ COMBATE", [
        _line("Tipos de NPC", len(stat.get("enemies") or {}))], [
        _line("Dano causado", f"{int(stat.get('damage_dealt', 0)):,}".replace(",", "."),
              "orange"),
        _line("Dano recebido", f"{int(stat.get('damage_taken', 0)):,}".replace(",", "."),
              "warn"),
        _line("Acertos causados", stat.get("hits_dealt", 0)),
        _line("Acertos recebidos", stat.get("hits_taken", 0)),
    ]))

    log_lines = []
    if stat.get("history"):
        log_lines.append(_line("Sessões no período", stat.get("sessions", 0)))
        log_lines.append(_line("Gamelogs agregados", stat.get("files", 0)))
    log_lines.append(_line("Entradas de bounty", stat.get("bounty_entries", 0)))
    log_lines.append(_line("Segundos com bounty", stat.get("bounty_seconds", 0)))
    sections.append(_detail_section("🗂 DADOS DOS LOGS", log_lines))

    enemies = sorted((stat.get("enemies") or {}).items(),
                     key=lambda kv: -kv[1].get("damage", 0))[:5]
    if enemies:
        target_lines = [
            _line(f"{i}. {enemy}",
                  f"{int(data.get('damage', 0)):,}".replace(",", ".")
                  + f" · {data.get('hits', 0)} acertos")
            for i, (enemy, data) in enumerate(enemies, 1)]
    else:
        target_lines = [_line("Alvos registrados", "Nenhum")]
    sections.append(_detail_section("🎯 TOP 5 ALVOS", target_lines, None,
                                    "Ordenados pelo dano causado"))

    alerts = stat.get("named_engaged") or []
    bursts = stat.get("bursts") or []
    if alerts or bursts:
        subtitle = (f"{stat['burst_count']} burst(s) no período"
                    if stat.get("burst_count") else None)
        event_lines = [_line("Oficial nomeado", enemy, "alert") for enemy in alerts]
        for burst in bursts[-5:]:
            event_lines.append(_line(
                f"Burst · {burst['start']:%H:%M:%S}",
                f"{burst['waves']} ondas / {burst['duration_s']}s", "orange"))
        sections.append(_detail_section("⚠ ALERTAS E EVENTOS", event_lines, None,
                                        subtitle))

    if stat.get("payouts_total"):
        payout_lines = [_line("Registros", stat.get("payouts_total", 0))]
        for payout in (stat.get("payouts_recent") or [])[-5:]:
            payout_lines.append(_line(
                str(payout.get("kind", "payout")).title(),
                payout.get("ts", "—").replace("T", " ")))
        sections.append(_detail_section("🧾 HISTÓRICO DE PAYOUTS", payout_lines))
    return sections
