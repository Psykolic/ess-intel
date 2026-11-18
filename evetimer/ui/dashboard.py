"""EVE Timer: ui.dashboard."""

import queue
import threading
from datetime import datetime, timedelta, timezone
import tkinter as tk
from tkinter import ttk
from evetimer.config.constants import WINDOW_OPTIONS
from evetimer.config.storage import _load_config, update_config
from evetimer.config.theme import TEMA
from evetimer.core.metrics import (_aggregate_fleet, _fmt_duration, _fmt_isk,
                                   character_ranking, wallet_age_line, daily_summary)
from evetimer.core.timekeeping import _utc_now
from evetimer.services.analytics import build_dashboard, dados_parados
from evetimer.services.economy import PAYOUT_NET_RATE, calculate_ess_economy
from evetimer.services.fleet import esi_fleet_members
from evetimer.services.esi_fleet_wallet import collect_fleet_wallet, summarize_fleet_wallet
from evetimer.services.gamelogs import find_gamelog_dir, scan_listeners
from evetimer.services import history
from evetimer.services.report import cycle_report
from evetimer.ui.widgets import _BarChart, _DashboardTooltip, _HeatmapChart, _TimelineChart, _ScrollFrame, _StatCard, _compact_number
from evetimer.ui.esi_accounts import show_esi_accounts


def _net(value):
    """Valor bruto do Gamelog convertido no payout líquido (54%) para exibição."""
    return float(value or 0) * float(PAYOUT_NET_RATE)


def show_dashboard_dialog(parent, log_file, char_name=None):
    state = {'fleet': [], 'window_hours': 24,
             'members': [], 'stats': [], 'wallet': {}, 'loading': False, 'pending': False, 'gen': 0,
             'index': None, 'index_info': None, 'progress': None, 'history': False}
    cfg = _load_config()
    saved_hours = cfg.get('dashboard_hours', 24)
    try:
        rate = float(cfg.get('ess_withdrawal_simulation_rate', 0.70))
        if not (0 <= rate <= 1): raise ValueError('taxa fora do intervalo')
    except (TypeError, ValueError):
        rate = 0.70
    state['withdrawal_rate'] = rate
    if saved_hours in [option[0] for option in WINDOW_OPTIONS]: state['window_hours'] = saved_hours
    q = queue.Queue()

    dlg = tk.Toplevel(parent)
    dlg.title("EVE Timer · Dashboard")
    dlg.configure(bg=TEMA["bg"])
    dlg.resizable(True, True)
    dlg.minsize(800, 560)
    parent.update_idletasks()
    pw, ph = parent.winfo_width(), parent.winfo_height()
    px, py = parent.winfo_x(), parent.winfo_y()
    w, h = min(1240, dlg.winfo_screenwidth() - 40), min(880, dlg.winfo_screenheight() - 80)
    dlg.geometry(f"{w}x{h}+{max(px + (pw - w) // 2, 0)}+{max(py + (ph - h) // 2, 0)}")

    # Header
    header = tk.Frame(dlg, bg=TEMA["bg_header"], height=54)
    header.pack(fill="x"); header.pack_propagate(False)
    tk.Label(header, text="  EVE TIMER  /  FLEET ANALYTICS", font=("Segoe UI", 10, "bold"),
             fg=TEMA["fg_text"], bg=TEMA["bg_header"]).pack(side="left", pady=5)

    close_btn = tk.Label(header, text="✕", font=("Segoe UI", 10, "bold"),
                         fg=TEMA["fg_hint"], bg=TEMA["bg_header"],
                         cursor="hand2", padx=10)
    close_btn.pack(side="right")
    close_btn.bind("<Button-1>", lambda _e: dlg.destroy())
    close_btn.bind("<Enter>", lambda _e: close_btn.config(fg=TEMA["btn_danger"]))
    close_btn.bind("<Leave>", lambda _e: close_btn.config(fg=TEMA["fg_hint"]))

    pinned = [True]
    pin = tk.Label(header, text="📌", font=("Segoe UI", 10),
                   fg=TEMA["fg_sync"], bg=TEMA["bg_header"], cursor="hand2", padx=8)
    pin.pack(side="right")
    def toggle_pin(_e=None):
        pinned[0] = not pinned[0]
        try: dlg.attributes("-topmost", pinned[0])
        except tk.TclError: pass
        pin.config(fg=TEMA["fg_sync"] if pinned[0] else TEMA["fg_hint"])
    pin.bind("<Button-1>", toggle_pin)
    try: dlg.attributes("-topmost", True)
    except tk.TclError: pass
    tk.Frame(dlg, bg=TEMA["accent_rating"], height=2).pack(fill="x")

    # Controls: window + fleet
    controls = tk.Frame(dlg, bg=TEMA["bg"])
    controls.pack(fill="x", padx=12, pady=(10, 4))

    daily_summary_label = tk.Label(dlg, text="Hoje: sem ciclos",
                                   bg=TEMA["bg"], fg=TEMA["fg_text"],
                                   font=("Segoe UI", 9), anchor="w", padx=12)
    daily_summary_label.pack(fill="x", padx=12, pady=(0, 4))

    parada_label = tk.Label(dlg, text="",
                            bg=TEMA["bg"], fg=TEMA["fg_hint"],
                            font=("Segoe UI", 9), anchor="w", padx=12)
    parada_label.pack(fill="x", padx=12, pady=(0, 4))

    window_box = tk.Frame(controls, bg=TEMA["bg"])
    window_box.pack(side="left")
    tk.Label(window_box, text="Janela:", font=("Segoe UI", 8, "bold"),
             fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="left", padx=(0, 6))
    window_btns = {}
    def set_window(hours):
        state['window_hours'] = hours
        update_config(dashboard_hours=hours)
        for k, b in window_btns.items():
            if k == hours:
                b.config(bg=TEMA["btn_sync"], fg="#ffffff")
            else:
                b.config(bg=TEMA["btn_reset"], fg=TEMA["fg_text"])
        refresh()
    for h_, label in WINDOW_OPTIONS:
        b = tk.Label(window_box, text=label, font=("Segoe UI", 8, "bold"),
                     bg=TEMA["btn_sync"] if h_ == state['window_hours'] else TEMA["btn_reset"],
                     fg="#ffffff" if h_ == state['window_hours'] else TEMA["fg_text"],
                     padx=10, pady=4, cursor="hand2")
        b.pack(side="left", padx=1)
        b.bind("<Button-1>", lambda _e, hh=h_: set_window(hh))
        window_btns[h_] = b

    esi_btn = tk.Button(controls, text="🔐 Contas ESI", 
                        command=lambda: show_esi_accounts(dlg, char_name, on_changed=refresh),
                        bg=TEMA["btn_reset"], fg=TEMA["fg_text"],
                        relief="flat", bd=0, font=("Segoe UI", 8, "bold"),
                        padx=10, pady=4, cursor="hand2")
    esi_btn.pack(side="right", padx=(8, 0))
    fleet_box = tk.Frame(controls, bg=TEMA["bg"])
    fleet_box.pack(side="right")
    add_btn = tk.Button(fleet_box, text="Gerenciar ESI", command=lambda: None,
                        bg=TEMA["btn_sync"], fg="#ffffff", relief="flat", bd=0,
                        font=("Segoe UI", 8, "bold"), padx=10, pady=4, cursor="hand2")
    add_btn.pack(side="right")
    add_btn._n, add_btn._h = TEMA["btn_sync"], TEMA["btn_sync_h"]
    add_btn.bind("<Enter>", lambda _e: add_btn.config(bg=add_btn._h))
    add_btn.bind("<Leave>", lambda _e: add_btn.config(bg=add_btn._n))
    chips_frame = tk.Frame(fleet_box, bg=TEMA["bg"])
    chips_frame.pack(side="right", padx=(0, 8))
    tk.Label(fleet_box, text="Fleet ESI:", font=("Segoe UI", 8, "bold"),
             fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="right", padx=(0, 4))

    # Simulação explícita — não altera Wallet, saldos ou cronômetro.
    simulation_row = tk.Frame(dlg, bg=TEMA["bg"])
    simulation_row.pack(fill="x", padx=12, pady=(0, 5))
    tk.Label(simulation_row, text="Simulação saque ESS (%):", bg=TEMA["bg"],
             fg=TEMA["fg_hint"], font=("Segoe UI", 8)).pack(side="left")
    withdrawal_var = tk.StringVar(value=f"{state['withdrawal_rate'] * 100:g}")
    withdrawal_entry = tk.Entry(simulation_row, width=6, textvariable=withdrawal_var,
                                bg=TEMA["bg_header"], fg=TEMA["fg_text"],
                                insertbackground=TEMA["fg_text"], justify="center")
    withdrawal_entry.pack(side="left", padx=(6, 5))
    simulation_feedback = tk.Label(simulation_row, text="Hipótese, não saldo real",
                                   bg=TEMA["bg"], fg=TEMA["fg_hint"], font=("Segoe UI", 8))
    simulation_feedback.pack(side="left", padx=8)

    def apply_withdrawal_simulation(_event=None):
        try:
            raw = withdrawal_var.get().strip().replace(",", ".")
            value = float(raw)
            new_rate = value / 100
            calculate_ess_economy(100, new_rate)  # valida 0..100 e finitude
        except (ValueError, TypeError):
            simulation_feedback.config(text="Informe de 0 a 100%.", fg=TEMA["fg_error"])
            return
        state["withdrawal_rate"] = new_rate
        update_config(ess_withdrawal_simulation_rate=new_rate)
        simulation_feedback.config(text="Simulação atualizada", fg=TEMA["fg_hint"])
        display(state.get("stats", []), state.get("since"))

    tk.Button(simulation_row, text="Aplicar", command=apply_withdrawal_simulation,
              bg=TEMA["btn_sync"], fg="#ffffff", relief="flat", bd=0,
              font=("Segoe UI", 8), padx=8).pack(side="left")
    withdrawal_entry.bind("<Return>", apply_withdrawal_simulation)

    # Cards
    cards_row = tk.Frame(dlg, bg=TEMA["bg"])
    cards_row.pack(fill="x", padx=12, pady=(6, 6))
    card_isk = _StatCard(cards_row, "RECEBIDO LÍQUIDO", TEMA["fg_normal"])
    card_isk.pack(side="left", expand=True, fill="x", padx=(0, 4))
    card_rate = _StatCard(cards_row, "ISK/HORA", TEMA["fg_live"])
    card_rate.pack(side="left", expand=True, fill="x", padx=4)
    card_kills = _StatCard(cards_row, "EVENTOS BOUNTY", TEMA["fg_sync"])
    card_kills.pack(side="left", expand=True, fill="x", padx=4)
    card_dmg = _StatCard(cards_row, "DANO", TEMA["fg_orange"])
    card_dmg.pack(side="left", expand=True, fill="x", padx=(4, 0))
    card_minute = _StatCard(cards_row, "ISK / MIN", TEMA["fg_reset"])
    card_peak = _StatCard(cards_row, "PICO POR MIN", TEMA["fg_warn"])

    card_payout = _StatCard(cards_row, "BOUNTY BRUTO", TEMA["fg_live"])
    card_tax = _StatCard(cards_row, "DESCONTO 10%", TEMA["fg_warn"])
    card_ess = _StatCard(cards_row, "ESS ACUMULADO", TEMA["fg_sync"])
    card_withdraw = _StatCard(cards_row, "SAQUE DO ESS", TEMA["fg_normal"])
    dashboard_cards = (card_isk, card_rate, card_kills, card_dmg, card_minute, card_peak,
                       card_payout, card_tax, card_ess, card_withdraw)
    for card in dashboard_cards: card.pack_forget()
    def layout_cards(event=None):
        width = cards_row.winfo_width()
        columns = 5 if width >= 1050 else 3 if width >= 750 else 2
        for column in range(5):
            cards_row.columnconfigure(column, weight=1 if column < columns else 0, uniform="kpi")
        for index, card in enumerate(dashboard_cards):
            card.grid(row=index // columns, column=index % columns, sticky="nsew", padx=4, pady=4)
    cards_row.bind("<Configure>", layout_cards)
    _DashboardTooltip(card_rate, "ISK/h líquido = payout líquido (54% do bounty bruto) / duração entre o primeiro e o último registro do log no período. Inclui pausas; não estima tempo ativo. Fleet usa a maior duração individual.")
    _DashboardTooltip(card_kills, "Eventos agrupam entradas de bounty em janelas de até 2 segundos. Não representam uma contagem confirmada de NPCs destruídos.")
    _DashboardTooltip(card_isk, lambda: "Payout líquido estimado: 54% do bounty bruto do Gamelog (" + _fmt_isk(_aggregate_fleet(state.get('stats', []))['total_isk']) + " ISK brutos). O ESS acumulado fica em cartão separado e NÃO entra neste total.")
    _DashboardTooltip(card_minute, "Payout líquido por minuto, estimado pela duração observada no Gamelog. Não mede apenas o tempo ativo de combate.")
    _DashboardTooltip(card_peak, "Maior soma de bounties registrada em um único minuto UTC da Fleet no período, já convertida em payout líquido (54%).")
    _DashboardTooltip(card_payout, "Bounty bruto registrado no Gamelog: base de todas as estimativas. Inclui os 40% que vão para o ESS — por isso não é o valor recebido.")
    _DashboardTooltip(card_tax, "Desconto estimado: 10% dos 60% destinados ao payout = 6% do bounty bruto.")
    _DashboardTooltip(card_ess, "Acumulado teórico no período filtrado: 40% do bounty bruto. Fica fora do total recebido. NÃO representa saldo atual da Main Bank ou Reserve Bank.")
    _DashboardTooltip(card_withdraw, "Hipótese de saque: percentual configurável (70% padrão) do ESS acumulado. Não confirma pagamento, saldo ou roubo.")

    # Wallet ESI observada fica em cartões separados das estimativas Gamelog.
    esi_row = tk.Frame(dlg, bg=TEMA["bg"])
    esi_row.pack(fill="x", padx=12, pady=(0, 5))
    esi_credit_card = _StatCard(esi_row, "WALLET ESI · LÍQUIDO", TEMA["fg_live"])
    esi_members_card = _StatCard(esi_row, "PERSONAGENS ESI", TEMA["fg_sync"])
    esi_health_card = _StatCard(esi_row, "COBERTURA ESI", TEMA["fg_warn"])
    for card in (esi_credit_card, esi_members_card, esi_health_card):
        card.pack(side="left", expand=True, fill="x", padx=3)
    _DashboardTooltip(esi_credit_card, "Soma de créditos líquidos observados nas Wallets ESI dos Character IDs registrados; não se soma às estimativas de Gamelog. Respeita a janela do dashboard e cache/paginação da CCP.")
    _DashboardTooltip(esi_health_card, "Parcial: mais páginas do que as consultadas ou falha após páginas recebidas. Indisponível: nenhuma página lida. Não interpretar como total completo.")

    # Área dividida: gráficos (esquerda) | detalhes (direita)
    paned = tk.PanedWindow(dlg, orient="horizontal", sashwidth=6,
                           bg=TEMA["bg"], bd=0, sashrelief="flat")
    paned.pack(fill="both", expand=True, padx=12, pady=(4, 4))

    charts_frame = tk.Frame(paned, bg=TEMA["bg"])
    paned.add(charts_frame, minsize=380, width=560)
    charts_scroll = _ScrollFrame(charts_frame, bg=TEMA["bg"])
    charts_scroll.pack(fill="both", expand=True)

    bar_isk = _BarChart(charts_scroll.inner, "💰 ISK por personagem")
    bar_isk.pack(fill="x", pady=(4, 8))
    timeline = _TimelineChart(charts_scroll.inner, "📈 EVOLUÇÃO DE ISK · FLEET")
    timeline.pack(fill="x", pady=(0, 8))
    heatmap = _HeatmapChart(charts_scroll.inner, "🔥 Atividade de bounty")
    heatmap.pack(fill="x", pady=(0, 8))
    bar_dmg = _BarChart(charts_scroll.inner, "⚔ Dano por personagem")
    bar_dmg.pack(fill="x", pady=(0, 8))

    detail_frame = tk.Frame(paned, bg=TEMA["bg"])
    paned.add(detail_frame, minsize=300, width=420)
    detail_header = tk.Frame(detail_frame, bg=TEMA["bg"])
    detail_header.pack(fill="x", pady=(4, 6))
    tk.Label(detail_header, text="📋 DETALHAMENTO", font=("Segoe UI", 9, "bold"),
             fg=TEMA["fg_text"], bg=TEMA["bg"], anchor="w").pack(side="left")
    selected_label = tk.Label(detail_header, text="Fleet", font=("Segoe UI", 8),
                              fg=TEMA["fg_hint"], bg=TEMA["bg"], anchor="e")
    selected_label.pack(side="right")
    selector_frame = tk.Frame(detail_frame, bg=TEMA["bg"])
    selector_frame.pack(fill="x", pady=(0, 6))
    style = ttk.Style(dlg)
    style.configure("Analytics.TNotebook", background=TEMA["bg"], borderwidth=0)
    style.configure("Analytics.TNotebook.Tab", padding=(10, 7), font=("Segoe UI", 9))
    notebook = ttk.Notebook(detail_frame, style="Analytics.TNotebook")
    notebook.pack(fill="both", expand=True)
    tab_bodies = {}
    for tab_name in ("Economia", "Combate", "NPCs", "Eventos"):
        page = _ScrollFrame(notebook, bg=TEMA["bg_header"])
        notebook.add(page, text=tab_name)
        tab_bodies[tab_name] = page.inner
    detail_body = tab_bodies["Economia"]
    detail_state = {'selected': '__fleet__', 'buttons': []}

    def clear_detail():
        nonlocal detail_body
        for body in tab_bodies.values():
            for widget in body.winfo_children(): widget.destroy()
        detail_body = tab_bodies["Economia"]

    def section_title(parent_, title, subtitle=None):
        nonlocal detail_body
        category = "Combate" if "COMBATE" in title else "NPCs" if "ALVOS" in title else "Eventos" if any(word in title for word in ("ALERTAS", "PAYOUTS", "LOGS")) else "Economia"
        detail_body = tab_bodies[category]
        parent_ = detail_body
        box = tk.Frame(parent_, bg=TEMA["bg_header"])
        box.pack(fill="x", padx=8, pady=(10, 4))
        tk.Label(box, text=title, font=("Segoe UI", 9, "bold"),
                 fg=TEMA["fg_sync"], bg=TEMA["bg_header"], anchor="w").pack(fill="x")
        if subtitle:
            tk.Label(box, text=subtitle, font=("Segoe UI", 7),
                     fg=TEMA["fg_hint"], bg=TEMA["bg_header"], anchor="w",
                     wraplength=340, justify="left").pack(fill="x", pady=(2, 0))
        return box

    def metric_grid(parent_, values):
        grid = tk.Frame(parent_, bg=TEMA["bg_header"])
        grid.pack(fill="x", padx=6, pady=2)
        for idx, (label, value, color) in enumerate(values):
            cell = tk.Frame(grid, bg=TEMA["card_bg"], padx=8, pady=7)
            cell.grid(row=idx // 2, column=idx % 2, sticky="nsew",
                      padx=2, pady=2)
            grid.grid_columnconfigure(idx % 2, weight=1, uniform="metric")
            tk.Label(cell, text=label.upper(), font=("Segoe UI", 7, "bold"),
                     fg=TEMA["fg_hint"], bg=TEMA["card_bg"], anchor="w").pack(fill="x")
            tk.Label(cell, text=str(value), font=("Segoe UI", 11, "bold"),
                     fg=color, bg=TEMA["card_bg"], anchor="w",
                     wraplength=155).pack(fill="x")

    def detail_line(parent_, label, value, color=None):
        row = tk.Frame(parent_, bg=TEMA["bg_header"])
        row.pack(fill="x", padx=12, pady=2)
        tk.Label(row, text=label, font=("Segoe UI", 8), fg=TEMA["fg_hint"],
                 bg=TEMA["bg_header"], anchor="w").pack(side="left")
        tk.Label(row, text=str(value), font=("Segoe UI", 8, "bold"),
                 fg=color or TEMA["fg_text"], bg=TEMA["bg_header"],
                 anchor="e", justify="right", wraplength=190).pack(side="right")

    def render_member_detail(st):
        clear_detail()
        name = st.get('name', 'Personagem')
        selected_label.config(text=name)
        section_title(detail_body, "💳 WALLET ESI · CRÉDITO OBSERVADO", "Por Character ID; crédito líquido não se soma às estimativas do Gamelog.")
        detail_line(detail_body, "Character ID", st.get("character_id", "—"))
        show_wallet_member(st.get("character_id"))
        summary = (state.get("wallet", {}).get(st.get("character_id")) or {}).get("summary")
        eco = calculate_ess_economy(st.get("total_isk", 0), state["withdrawal_rate"])
        if summary and st.get('total_isk'):
            paid = float(summary.get('wallet_credit') or 0)
            received = float(eco["payout_net"])
            ratio = paid / received * 100 if received else 0.0
            detail_line(detail_body, "Recebido (54%) × pago (Wallet)",
                        f"{_fmt_isk(received)} × {_fmt_isk(paid)} ISK")
            detail_line(detail_body, "Razão pago/recebido", f"{ratio:.2f}%",
                        TEMA["fg_live"] if 90 <= ratio <= 110 else TEMA["fg_warn"])
        detail_line(detail_body, "Gamelog", "não encontrado" if st.get("error") else "encontrado")
        if st.get('error'):
            section_title(detail_body, "⚠ SEM DADOS")
            detail_line(detail_body, "Status", st['error'], TEMA["fg_warn"])
            return
        section_title(detail_body, "💰 DIVISÃO BOUNTY / PAYOUT / ESS",
                      "O ESS fica fora do total. Só o payout líquido entra como recebido.")
        metric_grid(detail_body, [
            ("Bounty bruto · 100%", _fmt_isk(eco["bounty_gross"]) + " ISK", TEMA["fg_text"]),
            ("Payout bruto · 60%", _fmt_isk(eco["payout_gross"]) + " ISK", TEMA["fg_live"]),
            ("Desconto · 10% do payout", _fmt_isk(eco["payout_tax"]) + " ISK", TEMA["fg_warn"]),
            ("Payout líquido · 54%", _fmt_isk(eco["payout_net"]) + " ISK", TEMA["fg_normal"]),
            ("ESS acumulado · 40%", _fmt_isk(eco["ess_accrued"]) + " ISK", TEMA["fg_sync"]),
            (f"Saque do ESS · {state['withdrawal_rate'] * 100:g}%", _fmt_isk(eco["ess_withdrawal"]) + " ISK", TEMA["fg_live"]),
        ])
        section_title(detail_body, "💰 DESEMPENHO ECONÔMICO")
        metric_grid(detail_body, [
            ("Recebido líquido · 54%", _fmt_isk(eco["payout_net"]) + " ISK", TEMA["fg_normal"]),
            ("Recebido/h", _fmt_isk(_net(st.get('isk_per_hour', 0))) + " ISK", TEMA["fg_live"]),
            ("Recebido/min", _fmt_isk(_net(st.get('isk_per_min', 0))) + " ISK", TEMA["fg_text"]),
            ("Maior bounty (bruto)", _fmt_isk(st.get('biggest_bounty', (0,))[0]) + " ISK" if st.get('biggest_bounty') else "—", TEMA["fg_sync"]),
        ])
        section_title(detail_body, "📈 ATIVIDADE")
        detail_line(detail_body, "Período", (f"{st['session_start']:%d/%m %H:%M} – {st['session_end']:%H:%M}" if st.get('session_start') else "—"))
        detail_line(detail_body, "Duração analisada", _fmt_duration(st.get('duration_s', 0)))
        detail_line(detail_body, "Ciclos de 20 min", st.get('cycle_count', 0))
        if st.get('history'):
            detail_line(detail_body, "Sessões no período", st.get('sessions', 0))
            detail_line(detail_body, "Gamelogs agregados", st.get('files', 0))
        detail_line(detail_body, "Entradas de bounty", st.get('bounty_entries', 0))
        detail_line(detail_body, "Eventos de bounty",
                    st.get('kill_events', len(st.get('bounty_events', []))))
        detail_line(detail_body, "Segundos com bounty", st.get('bounty_seconds', 0))
        section_title(detail_body, "⚔ COMBATE")
        metric_grid(detail_body, [
            ("Dano causado", f"{int(st.get('damage_dealt', 0)):,}".replace(',', '.'), TEMA["fg_orange"]),
            ("Dano recebido", f"{int(st.get('damage_taken', 0)):,}".replace(',', '.'), TEMA["fg_warn"]),
            ("Acertos causados", st.get('hits_dealt', 0), TEMA["fg_text"]),
            ("Acertos recebidos", st.get('hits_taken', 0), TEMA["fg_text"]),
        ])
        detail_line(detail_body, "Tipos de NPC", len(st.get('enemies', {})))
        section_title(detail_body, "🎯 TOP 5 ALVOS", "Ordenados pelo dano causado")
        enemies = sorted(st.get('enemies', {}).items(), key=lambda kv: -kv[1].get('damage', 0))[:5]
        if enemies:
            for i, (enemy, data) in enumerate(enemies, 1):
                detail_line(detail_body, f"{i}. {enemy}", f"{int(data.get('damage', 0)):,}".replace(',', '.') + f" · {data.get('hits', 0)} acertos")
        else:
            detail_line(detail_body, "Alvos registrados", "Nenhum")
        alerts = st.get('named_engaged', [])
        bursts = st.get('bursts', [])
        if alerts or bursts:
            section_title(detail_body, "⚠ ALERTAS E EVENTOS",
                          (f"{st['burst_count']} burst(s) no período" if st.get('burst_count') else None))
            for enemy in alerts:
                detail_line(detail_body, "Oficial nomeado", enemy, TEMA["fg_alerta"])
            for burst in bursts[-5:]:
                detail_line(detail_body, f"Burst · {burst['start']:%H:%M:%S}",
                            f"{burst['waves']} ondas / {burst['duration_s']}s", TEMA["fg_orange"])
        if st.get('payouts_total'):
            section_title(detail_body, "🧾 HISTÓRICO DE PAYOUTS")
            detail_line(detail_body, "Registros", st.get('payouts_total', 0))
            for payout in st.get('payouts_recent', [])[-5:]:
                detail_line(detail_body, payout.get('kind', 'payout').title(), payout.get('ts', '—').replace('T', ' '))

    def render_fleet_detail(stats_list):
        clear_detail()
        valid_stats = [x for x in stats_list if not x.get('error')]
        agg = _aggregate_fleet(valid_stats)
        selected_label.config(text=f"{len(state['members'])} autorizado(s)")
        observed = summarize_fleet_wallet(state["members"], state.get("wallet", {}))
        section_title(detail_body, "💳 CONSOLIDAÇÃO WALLET ESI · OBSERVADA", "Créditos líquidos de personagens autorizados; não se somam às estimativas Gamelog.")
        metric_grid(detail_body, [
            ("Crédito líquido ESI", f"{observed['wallet_credit']:,.2f} ISK", TEMA["fg_live"]),
            ("Personagens ESI", observed["members"], TEMA["fg_sync"]),
            ("Wallet disponível", observed["available"], TEMA["fg_normal"]),
            ("Wallet parcial / indisponível", f"{observed['partial']} / {observed['unavailable']}", TEMA["fg_warn"]),
        ])
        if not observed["complete"]:
            detail_line(detail_body, "Abrangência", "Parcial · não é total completo", TEMA["fg_warn"])
        age = wallet_age_line(observed.get("data_at"), observed.get("refresh_at"))
        if age:
            detail_line(detail_body, "Idade do dado", age, TEMA["fg_hint"])
        if observed["wallet_credit"] and valid_stats:
            eco_now = calculate_ess_economy(agg["total_isk"], state["withdrawal_rate"])
            projection = float(eco_now["payout_net"])
            paid = float(observed["wallet_credit"])
            ratio = paid / projection * 100 if projection else 0.0
            gap = (paid - projection) / projection * 100 if projection else 0.0
            difference = paid - projection
            section_title(detail_body, "⚖ RECEBIDO (54%) × PAGO (WALLET)",
                          "Payout líquido projetado comparado ao crédito líquido da ESI. A Wallet cobre ~30 dias.")
            metric_grid(detail_body, [
                ("Recebido projetado · 54%", _fmt_isk(projection) + " ISK", TEMA["fg_text"]),
                ("Pago na Wallet", _fmt_isk(paid) + " ISK", TEMA["fg_live"]),
                ("Razão pago/recebido", f"{ratio:.2f}%",
                 TEMA["fg_sync"] if 90 <= ratio <= 110 else TEMA["fg_warn"]),
                ("Diferença", ("+" if difference >= 0 else "-") + _fmt_isk(abs(difference)) + " ISK",
                 TEMA["fg_normal"]),
            ])
            detail_line(detail_body, "Pago × projetado", f"{gap:+.1f}%",
                        TEMA["fg_live"] if abs(gap) <= 10 else TEMA["fg_warn"])
        section_title(detail_body, "👥 STATUS DOS PERSONAGENS ESI")
        for member in state["members"]:
            cid = member["character_id"]
            ws = state.get("wallet", {}).get(cid, {}).get("status", "indisponível")
            detail_line(detail_body, member["name"],
                        f"ID {cid} · {member['log_status']} · ESI {ws}",
                        TEMA["fg_warn"] if ws != "disponível" or member["missing"] else TEMA["fg_text"])
        if not valid_stats:
            section_title(detail_body, "⚠ SEM DADOS")
            detail_line(detail_body, "Status", "Nenhum personagem com log válido", TEMA["fg_warn"])
            return
        eco = calculate_ess_economy(agg["total_isk"], state["withdrawal_rate"])
        section_title(detail_body, "💰 ESTIMATIVA FINANCEIRA DA FLEET",
                      "O ESS fica fora do total recebido; só o payout líquido entra.")
        metric_grid(detail_body, [
            ("Bounty bruto · 100%", _fmt_isk(eco["bounty_gross"]) + " ISK", TEMA["fg_text"]),
            ("Payout bruto · 60%", _fmt_isk(eco["payout_gross"]) + " ISK", TEMA["fg_live"]),
            ("Desconto · 10% payout", _fmt_isk(eco["payout_tax"]) + " ISK", TEMA["fg_warn"]),
            ("Payout líquido · 54%", _fmt_isk(eco["payout_net"]) + " ISK", TEMA["fg_normal"]),
            ("ESS acumulado · 40%", _fmt_isk(eco["ess_accrued"]) + " ISK", TEMA["fg_sync"]),
            (f"Saque do ESS · {state['withdrawal_rate'] * 100:g}%", _fmt_isk(eco["ess_withdrawal"]) + " ISK", TEMA["fg_live"]),
        ])
        section_title(detail_body, "💰 RESUMO DA FLEET")
        metric_grid(detail_body, [
            ("Recebido líquido · 54%", _fmt_isk(eco["payout_net"]) + " ISK", TEMA["fg_normal"]),
            ("Recebido por hora", _fmt_isk(_net(agg['isk_per_hour'])) + " ISK", TEMA["fg_live"]),
            ("Eventos bounty", agg['kills'], TEMA["fg_sync"]),
            ("Dano causado", f"{agg['damage_dealt']:,}".replace(',', '.'), TEMA["fg_orange"]),
        ])
        section_title(detail_body, "👥 PRODUÇÃO POR PERSONAGEM", "Valores já em payout líquido (54%); o ESS não entra")
        ranked = sorted(valid_stats, key=lambda x: -int(x.get('total_isk', 0) or 0))
        net_total = float(eco["payout_net"]) or 1.0
        max_isk = max((_net(x.get('total_isk', 0)) for x in ranked), default=1) or 1
        for idx, member in enumerate(ranked, 1):
            row = tk.Frame(detail_body, bg=TEMA["card_bg"], padx=8, pady=6)
            row.pack(fill="x", padx=8, pady=2)
            tk.Label(row, text=f"{idx}. {member.get('name', '?')}",
                     font=("Segoe UI", 8, "bold"), fg=TEMA["fg_text"],
                     bg=TEMA["card_bg"], anchor="w").pack(fill="x")
            amount = _net(member.get('total_isk', 0))
            bar = tk.Frame(row, bg=TEMA["progress_bg"], height=6)
            bar.pack(fill="x", pady=(4, 3)); bar.pack_propagate(False)
            tk.Frame(bar, bg=TEMA["fg_live"]).place(x=0, y=0, relwidth=amount / max_isk, relheight=1)
            tk.Label(row, text=f"{_fmt_isk(amount)} ISK  ·  {_fmt_isk(_net(member.get('isk_per_hour', 0)))} ISK/h  ·  {amount / net_total * 100 if net_total else 0:.1f}%",
                     font=("Segoe UI", 7), fg=TEMA["fg_hint"],
                     bg=TEMA["card_bg"], anchor="w").pack(fill="x")
        section_title(detail_body, "⚔ COMBATE CONSOLIDADO")
        detail_line(detail_body, "Dano causado", f"{agg['damage_dealt']:,}".replace(',', '.'), TEMA["fg_orange"])
        detail_line(detail_body, "Dano recebido", f"{agg['damage_taken']:,}".replace(',', '.'), TEMA["fg_warn"])
        detail_line(detail_body, "Acertos causados", agg['hits_dealt'])
        detail_line(detail_body, "Acertos recebidos", agg['hits_taken'])
        missing = [m.get('name') for m in state['members'] if m.get('missing')]
        if missing:
            section_title(detail_body, "⚠ LOGS NÃO ENCONTRADOS")
            for name in missing:
                detail_line(detail_body, "Personagem", name, TEMA["fg_alerta"])

        ranking = character_ranking(valid_stats)
        section_title(detail_body, "RANKING POR PERSONAGEM")
        if not ranking:
            detail_line(detail_body, "", "Sem dados no período.", TEMA["fg_hint"])
        else:
            for member in ranking[:6]:
                detail_line(detail_body, member['name'],
                            f"{_fmt_isk(member['isk_per_hour'])} · {member['cycles']} ciclos",
                            TEMA["fg_sync"])

    def render_selector(stats_list):
        for widget in selector_frame.winfo_children(): widget.destroy()
        detail_state['buttons'] = []
        for col in range(3):
            selector_frame.grid_columnconfigure(col, weight=1, uniform="selector")

        options = [("Fleet", "__fleet__", None)]
        options.extend((st.get('name', '?')[:14], st.get('character_id'),
                        TEMA["fg_alerta"] if st.get('error') else TEMA["fg_text"])
                       for st in stats_list)
        for idx, (label, key, color) in enumerate(options):
            active = detail_state['selected'] == key
            b = tk.Button(selector_frame, text=label,
                          command=lambda k=key: select_detail(k),
                          bg=TEMA["btn_sync"] if active else TEMA["btn_reset"],
                          fg="#ffffff" if active else (color or TEMA["fg_text"]),
                          activebackground=TEMA["btn_sync_h"], activeforeground="#ffffff",
                          relief="flat", bd=0, font=("Segoe UI", 8, "bold"),
                          padx=5, pady=4, cursor="hand2")
            b.grid(row=idx // 3, column=idx % 3, sticky="ew", padx=2, pady=2)
            detail_state['buttons'].append(b)

    def select_detail(key):
        detail_state['selected'] = key
        stats_list = state.get('stats', [])
        render_selector(stats_list)
        if key == '__fleet__':
            render_fleet_detail(stats_list)
        else:
            selected = next((x for x in stats_list if x.get('character_id') == key), None)
            if selected: render_member_detail(selected)

    # Footer
    footer = tk.Frame(dlg, bg=TEMA["bg"])
    footer.pack(fill="x", padx=12, pady=(0, 10))
    status_label = tk.Label(footer, text="Pronto · horários UTC", bg=TEMA["bg"], fg=TEMA["fg_hint"], font=("Segoe UI", 8))
    status_label.pack(side="left")
    loading_bar = ttk.Progressbar(dlg, mode="indeterminate")
    def mk_btn(text, cmd, primary=False):
        bg = TEMA["btn_sync"] if primary else TEMA["btn_reset"]
        hb = TEMA["btn_sync_h"] if primary else TEMA["btn_reset_h"]
        b = tk.Button(footer, text=text, command=cmd, bg=bg, fg="#ffffff",
                      activebackground=hb, activeforeground="#ffffff",
                      relief="flat", bd=0,
                      font=("Segoe UI", 9, "bold" if primary else "normal"),
                      padx=14, pady=5, cursor="hand2")
        b._n, b._h = bg, hb
        b.bind("<Enter>", lambda _e: b.config(bg=b._h))
        b.bind("<Leave>", lambda _e: b.config(bg=b._n))
        return b
    def export_csv_action():
        stats_list = state.get('stats', [])
        if not stats_list:
            status_label.config(text="Exportar CSV: sem dados")
            return
        try:
            path = history.export_csv(stats_list)
        except OSError as exc:
            status_label.config(text=f"Exportar CSV falhou: {exc}")
            return
        status_label.config(text=f"CSV salvo em {path}")

    def copy_report_action():
        hours = state.get('window_hours')
        label = "tudo" if not hours else f"{hours} h"
        try:
            text = cycle_report(state.get('stats', []), window_label=label)
            dlg.clipboard_clear()
            dlg.clipboard_append(text)
        except Exception as exc:
            status_label.config(text=f"Relatório falhou: {exc}")
            return
        status_label.config(text="Relatório copiado para a área de transferência")

    mk_btn("🔄 Recalcular (F5)", lambda: refresh(), primary=True).pack(side="right")
    mk_btn("Exportar CSV", export_csv_action).pack(side="right", padx=(0, 6))
    mk_btn("Copiar relatório", copy_report_action).pack(side="right", padx=(0, 6))
    mk_btn("Fechar", dlg.destroy).pack(side="right", padx=(0, 6))

    # ---- helpers ----
    def all_members():
        # Only currently authorized ESI characters are Fleet members.
        return esi_fleet_members(active_name=char_name, active_log=log_file)

    def render_chips(members):
        for widget in chips_frame.winfo_children():
            widget.destroy()
        wallet = state.get("wallet", {})
        for member in members[:2]:
            status = wallet.get(member["character_id"], {}).get("status", "aguardando")
            bg = (TEMA["btn_danger"] if status == "indisponível" else
                  TEMA["fg_warn"] if member["missing"] or status == "parcial" else
                  TEMA["btn_sync"])
            chip = tk.Frame(chips_frame, bg=bg)
            chip.pack(side="left", padx=2, pady=2)
            tk.Label(chip, text=member["name"][:16], font=("Segoe UI", 8, "bold"),
                     fg="#ffffff", bg=bg, padx=6, pady=2).pack(side="left")
        if len(members) > 2:
            menu_btn = tk.Menubutton(chips_frame,
                                    text=f"+{len(members)-2} personagens ESI ▾",
                                    bg=TEMA["btn_reset"], fg=TEMA["fg_text"],
                                    relief="flat")
            menu_btn.pack(side="left", padx=3)
            menu = tk.Menu(menu_btn, tearoff=False)
            menu_btn.configure(menu=menu)
            for member in members[2:]:
                cid = member["character_id"]
                label = (f"{member['name']} · {member['log_status']} · "
                         f"ESI {wallet.get(cid, {}).get('status', 'aguardando')}")
                menu.add_command(label=label, command=lambda ident=cid: select_detail(ident))

    # Fleet can only be edited by authorizing/disconnecting ESI characters.
    add_btn.config(command=lambda: show_esi_accounts(
        dlg, char_name, on_changed=refresh))

    def show_wallet_member(cid):
        info = state.get("wallet", {}).get(cid, {})
        status = info.get("status", "indisponível")
        detail_line(detail_body, "Estado da Wallet", status,
                    TEMA["fg_warn"] if status != "disponível" else TEMA["fg_live"])
        summary = info.get("summary")
        if summary is not None:
            detail_line(detail_body, "Crédito líquido ESI",
                        f"{summary['wallet_credit']:,.2f} ISK", TEMA["fg_live"])
            detail_line(detail_body, "Bounties ESI", summary["payout_count"])
            detail_line(detail_body, "Páginas ESI",
                        f"{info.get('pages_read', 0)}/{info.get('pages_total', '?')}")
            if summary.get("latest_payout"):
                detail_line(detail_body, "Último bounty UTC",
                            summary["latest_payout"]["date"].strftime("%d/%m %H:%M:%S"))
        if info.get("error"):
            detail_line(detail_body, "Observação ESI",
                        info["error"][:140], TEMA["fg_warn"])

    def display(stats_list, since):
        state["since"] = since
        valid = [s for s in stats_list if not s.get('error')]
        missing = [m['name'] for m in state['members'] if m.get('missing')]
        observed = summarize_fleet_wallet(state["members"], state.get("wallet", {}))
        esi_credit_card.set(_compact_number(float(observed["wallet_credit"])),
                            "crédito líquido observado" if observed["complete"]
                            else "crédito parcial · ver cobertura")
        esi_members_card.set(str(observed["members"]),
                             f"{observed['payouts']} bounties ESI")
        esi_health_card.set(f"{observed['available']}/{observed['members']}",
                            f"{observed['partial']} parcial · "
                            f"{observed['unavailable']} indisponível")

        if valid:
            agg = _aggregate_fleet(valid)
            eco = calculate_ess_economy(agg["total_isk"], state["withdrawal_rate"])
            card_isk.set(_compact_number(eco['payout_net']),
                         f"{agg['members']} membro(s) · payout líquido 54%")
            card_rate.set(_compact_number(_net(agg['isk_per_hour'])), "ISK/h líquido · duração do log")
            card_kills.set(str(agg['kills']), "eventos")
            card_dmg.set(_compact_number(agg['damage_dealt']), "dano causado")
            card_minute.set(_compact_number(_net(agg['isk_per_min'])), "ISK/min líquido · período observado")
            per_minute = {}
            for member in valid:
                for stamp, isk in (member.get("bounty_isk_per_minute") or {}).items():
                    per_minute[stamp] = per_minute.get(stamp, 0) + isk
            unit = "minuto(s)"
            if not per_minute:
                # Histórico: o índice guarda buckets horários, não minutos.
                for member in valid:
                    for stamp, isk in (member.get("hour_isk") or {}).items():
                        per_minute[stamp] = per_minute.get(stamp, 0) + isk
                unit = "hora(s)"
            card_peak.set(_compact_number(_net(max(per_minute.values(), default=0))),
                          f"{len(per_minute)} {unit} com bounty · líquido")
            card_payout.set(_compact_number(agg["total_isk"]), "100% bruto · inclui os 40% do ESS")
            card_tax.set(_compact_number(eco["payout_tax"]), "10% sobre os 60%")
            card_ess.set(_compact_number(eco["ess_accrued"]), "40% · fora do total recebido")
            card_withdraw.set(_compact_number(eco["ess_withdrawal"]),
                              f"{state['withdrawal_rate'] * 100:g}% do acumulado · hipótese")
        else:
            for c in dashboard_cards:
                c.set("—", "sem dados")

        palette = [TEMA["fg_live"], TEMA["fg_sync"], TEMA["fg_orange"],
                   TEMA["fg_normal"], TEMA["accent_alert"], TEMA["fg_warn"]]
        items_isk = []
        for i, s in enumerate(sorted(valid,
                                     key=lambda x: -(x.get('total_isk') or 0))):
            items_isk.append((s.get('name', '?')[:18],
                              _net(s.get('total_isk')),
                              palette[i % len(palette)]))
        bar_isk.set_data(items_isk)

        items_dmg = []
        for i, s in enumerate(sorted(valid,
                                     key=lambda x: -(x.get('damage_dealt') or 0))):
            items_dmg.append((s.get('name', '?')[:18],
                              int(s.get('damage_dealt') or 0),
                              palette[i % len(palette)]))
        bar_dmg.set_data(items_dmg)

        if valid:
            if since is not None:
                start = since; end = _utc_now()
            else:
                starts = [s['session_start'] for s in valid if s.get('session_start')]
                ends = [s['session_end'] for s in valid if s.get('session_end')]
                start = min(starts) if starts else None
                end = max(ends) if ends else None
            heatmap.set_data(valid, start, end)
            timeline.set_data(valid, start, end, factor=float(PAYOUT_NET_RATE))
        else:
            heatmap.set_data([], None, None)
            timeline.set_data([], None, None)

        # O painel lateral agora é navegável: visão consolidada + seleção individual.
        previous = detail_state.get('selected', '__fleet__')
        if previous != '__fleet__' and not any(x.get('character_id') == previous for x in stats_list):
            previous = '__fleet__'
        detail_state['selected'] = previous
        render_selector(stats_list)
        daily_summary_label.config(text=daily_summary(stats_list))

        # Calcular último session_end entre todos os stats
        ultimos = [s.get('session_end') for s in stats_list if s.get('session_end')]
        ultimo = max(ultimos) if ultimos else None

        resultado = dados_parados(_utc_now(), ultimo, limite_min=20)
        if resultado["parado"]:
            cor = TEMA["fg_warn"]
        else:
            cor = TEMA["fg_hint"]
        parada_label.config(text=resultado["mensagem"], fg=cor)

        if previous == '__fleet__':
            render_fleet_detail(stats_list)
        else:
            selected = next((x for x in stats_list if x.get('name') == previous), None)
            render_member_detail(selected) if selected else render_fleet_detail(stats_list)
        render_chips(state['members'])

    def refresh():
        if state['loading']:
            state['pending'] = True
            return
        state['loading'] = True
        hours = state['window_hours']
        history_mode = history.use_history(hours)
        state['history'] = history_mode
        status_label.config(text='Indexando Gamelogs…' if history_mode
                            else 'Analisando Gamelogs…')
        loading_bar.pack(fill='x', before=footer)
        loading_bar.start(12)
        state['gen'] += 1
        gen = state['gen']

        for c in dashboard_cards:
            c.set("⏳", "")
        bar_isk.set_data([]); bar_dmg.set_data([])
        heatmap.set_data([], None, None)
        timeline.set_data([], None, None)
        clear_detail()
        selected_label.config(text="Atualizando…")
        tk.Label(detail_body, text=("⏳ Lendo o índice dos Gamelogs…" if history_mode
                                    else "⏳ Analisando logs…"),
                 font=("Segoe UI", 9),
                 fg=TEMA["fg_hint"], bg=TEMA["bg_header"], padx=12, pady=16).pack(anchor="w")

        since = _utc_now() - timedelta(hours=hours) if hours > 0 else None

        def _live_stats(members, window):
            stats_list = []
            for m in members:
                if m.get('log_file') and not m.get('missing'):
                    try:
                        s = build_dashboard(m['log_file'], char=m['name'],
                                            self_name=m['name'], since=window)
                        s['name'] = m['name']
                        s['character_id'] = m['character_id']
                        stats_list.append(s)
                    except Exception as exc:
                        stats_list.append({'name': m['name'], 'character_id': m['character_id'], 'error': str(exc),
                                           'total_isk': 0})
                else:
                    stats_list.append({'name': m['name'], 'character_id': m['character_id'],
                                       'error': 'log não encontrado',
                                       'total_isk': 0})
            return stats_list

        def _history_stats(members, window):
            index = state.get('index') or history.load_index()
            progress = {'done': 0, 'total': len(index.get('files') or {})}
            state['progress'] = progress
            try:
                index, info = history.update_index(find_gamelog_dir(), index,
                                                   progress=progress)
            except Exception as exc:
                state['index_info'] = None
                return [{'name': m['name'], 'character_id': m['character_id'],
                         'error': f'índice indisponível: {exc}', 'total_isk': 0}
                        for m in members]
            finally:
                state['progress'] = None
            state['index'] = index
            state['index_info'] = info
            return history.fleet_history(index, members, window)

        def worker():
            members = all_members()
            stats_list = (_history_stats(members, since) if history_mode
                          else _live_stats(members, since))
            client_id = str(_load_config().get(
                "esi_client_id", "34764108f2474609805f8b335740671f")).strip()
            wallets = collect_fleet_wallet(client_id, members, since)
            q.put((gen, members, stats_list, since, wallets))
        threading.Thread(target=worker, daemon=True).start()

        def poll():
            progress = state.get('progress')
            if progress and progress.get('total') and dlg.winfo_exists():
                status_label.config(
                    text=f"Indexando Gamelogs {progress.get('done', 0)}/"
                         f"{progress['total']}…")
            try: got_gen, members_r, stats_r, since_r, wallets_r = q.get_nowait()
            except queue.Empty:
                if dlg.winfo_exists(): dlg.after(80, poll)
                return
            if got_gen != state['gen']: return
            state['loading'] = False
            state['members'] = members_r
            state['fleet'] = [m["character_id"] for m in members_r]
            state['wallet'] = wallets_r
            state['stats'] = stats_r
            if dlg.winfo_exists():
                loading_bar.stop()
                loading_bar.pack_forget()
                display(stats_r, since_r)
                errors = sum(bool(item.get('error')) for item in stats_r)
                info = state.get('index_info')
                if history_mode and info:
                    status_label.config(
                        text=f"Atualizado {_utc_now():%H:%M:%S} UTC · histórico "
                             f"{int(hours // 24)}d: {info['total']} arquivos"
                             f" ({info['skipped']} fora da janela) · "
                             f"{info['scanned']} relido(s) em {info['seconds']:.1f}s · "
                             f"{len(members_r)} ESI")
                else:
                    status_label.config(text=f"Atualizado {_utc_now():%H:%M:%S} UTC · "
                                        f"{len(members_r)} ESI · {errors} sem Gamelog · "
                                        f"{summarize_fleet_wallet(members_r, wallets_r)['unavailable']} ESI indisponível")
                if state.pop('pending', False): refresh()
        dlg.after(80, poll)

    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    dlg.bind("<F5>", lambda _e: refresh())
    refresh()
    return state, dlg


def _show_add_fleet_dialog(parent, existing, char_name, on_added):
    d = tk.Toplevel(parent)
    d.title("Adicionar à fleet")
    d.configure(bg=TEMA["bg"])
    d.resizable(True, True)
    d.minsize(440, 420)
    try: d.attributes("-topmost", True)
    except tk.TclError: pass

    parent.update_idletasks()
    px, py = parent.winfo_x(), parent.winfo_y()
    pw, ph = parent.winfo_width(), parent.winfo_height()
    w, h = 480, 540
    d.geometry(f"{w}x{h}+{max(px + (pw - w) // 2, 0)}+{max(py + (ph - h) // 2, 0)}")

    tk.Label(d, text="  ➕  ADICIONAR À FLEET", font=("Segoe UI", 10, "bold"),
             fg=TEMA["fg_text"], bg=TEMA["bg_header"],
             anchor="w", padx=10, pady=6).pack(fill="x")
    tk.Frame(d, bg=TEMA["accent_rating"], height=2).pack(fill="x")

    body = tk.Frame(d, bg=TEMA["bg"])
    body.pack(fill="both", expand=True, padx=14, pady=10)

    tk.Label(body, text="Clique no personagem para adicionar:",
             font=("Segoe UI", 9), fg=TEMA["fg_hint"],
             bg=TEMA["bg"], anchor="w").pack(fill="x", pady=(0, 6))

    status = tk.Label(body, text="lendo Gamelogs…", font=("Segoe UI", 8),
                      fg=TEMA["fg_hint"], bg=TEMA["bg"], anchor="w")
    status.pack(fill="x", pady=(0, 6))

    scroll = _ScrollFrame(body, bg=TEMA["bg"])
    scroll.pack(fill="both", expand=True)

    lb_q = queue.Queue()
    def worker():
        try: data = scan_listeners()
        except Exception: data = []
        lb_q.put(data)
    threading.Thread(target=worker, daemon=True).start()

    existing_lower = {n.lower() for n in existing}
    if char_name: existing_lower.add(char_name.lower())

    def pick(name):
        if not name: return
        d.destroy()
        on_added(name)

    def reload_list():
        status.config(text="recarregando…", fg=TEMA["fg_hint"])
        for w_ in scroll.inner.winfo_children(): w_.destroy()
        threading.Thread(target=worker, daemon=True).start()
        d.after(80, poll)

    def poll():
        try: data = lb_q.get_nowait()
        except queue.Empty:
            if d.winfo_exists(): d.after(80, poll)
            return
        if not d.winfo_exists(): return
        for w_ in scroll.inner.winfo_children(): w_.destroy()
        available = [x for x in data if x['name'].lower() not in existing_lower]
        if not available:
            status.config(text="Nenhum personagem novo detectado.",
                          fg=TEMA["fg_hint"])
            return
        status.config(text=f"{len(available)} personagem(ns) — clique para adicionar.",
                      fg=TEMA["fg_sync"])
        for item in available:
            name = item['name']
            has_session = bool(item.get('anchor'))
            card = tk.Frame(scroll.inner, bg=TEMA["card_bg"], cursor="hand2")
            card.pack(fill="x", pady=3)
            inner = tk.Frame(card, bg=TEMA["card_bg"])
            inner.pack(fill="x", padx=10, pady=8)
            avatar = tk.Canvas(inner, width=32, height=32, bg=TEMA["card_bg"],
                               highlightthickness=0, bd=0)
            avatar.pack(side="left", padx=(0, 10))
            avatar.create_oval(1, 1, 31, 31, fill=TEMA["accent_rating"],
                               outline="", width=0)
            avatar.create_text(16, 16, text=(name[0].upper() if name else "?"),
                               fill="#ffffff", font=("Segoe UI", 12, "bold"))
            text = tk.Frame(inner, bg=TEMA["card_bg"])
            text.pack(side="left", fill="x", expand=True)
            nl = tk.Label(text, text=name, font=("Segoe UI", 10, "bold"),
                          fg=TEMA["fg_text"], bg=TEMA["card_bg"], anchor="w")
            nl.pack(fill="x")
            sl = tk.Label(text, text="sessão ativa" if has_session else "sem sessão",
                          font=("Segoe UI", 8),
                          fg=TEMA["fg_live"] if has_session else TEMA["fg_hint"],
                          bg=TEMA["card_bg"], anchor="w")
            sl.pack(fill="x")
            widgets = [card, inner, text, nl, sl]
            def enter(_e, ws=widgets):
                for x in ws: x.config(bg=TEMA["card_hover"])
            def leave(_e, ws=widgets):
                for x in ws: x.config(bg=TEMA["card_bg"])
            def click(_e, n=name): pick(n)
            for x in widgets + [avatar]:
                x.bind("<Enter>", enter); x.bind("<Leave>", leave)
                x.bind("<Button-1>", click)

    footer = tk.Frame(body, bg=TEMA["bg"])
    footer.pack(fill="x", pady=(8, 0))
    def mk(t, cmd, primary=False):
        bg = TEMA["btn_sync"] if primary else TEMA["btn_reset"]
        hb = TEMA["btn_sync_h"] if primary else TEMA["btn_reset_h"]
        b = tk.Button(footer, text=t, command=cmd, bg=bg, fg="#ffffff",
                      activebackground=hb, activeforeground="#ffffff",
                      relief="flat", bd=0,
                      font=("Segoe UI", 9, "bold" if primary else "normal"),
                      padx=14, pady=5, cursor="hand2")
        b._n, b._h = bg, hb
        b.bind("<Enter>", lambda _e: b.config(bg=b._h))
        b.bind("<Leave>", lambda _e: b.config(bg=b._n))
        return b
    mk("Fechar", d.destroy).pack(side="right", padx=(4, 0))
    mk("🔄 Recarregar", reload_list, primary=True).pack(side="right")
    d.bind("<Escape>", lambda _e: d.destroy())
    d.after(80, poll)

