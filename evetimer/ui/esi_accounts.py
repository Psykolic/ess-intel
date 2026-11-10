"""EVE SSO account management UI. No automatic timer correction."""
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox

from evetimer.config.storage import _load_config, _save_config
from evetimer.config.theme import TEMA
from evetimer.services.esi_auth import (
    browser_login, disconnect_character, list_characters,
)
from evetimer.services.esi_wallet import (
    forget_cached_character, get_wallet_journal, wallet_bounty_entries,
)


def show_esi_accounts(parent, current_character=None):
    dialog = tk.Toplevel(parent)
    dialog.title("EVE Timer · Contas ESI / Wallet")
    dialog.configure(bg=TEMA["bg"])
    dialog.geometry("680x510")
    dialog.minsize(620, 450)
    dialog.transient(parent)
    dialog.attributes("-topmost", True)

    cfg = _load_config()
    client_var = tk.StringVar(value=str(cfg.get("esi_client_id", "34764108f2474609805f8b335740671f")))
    status = tk.StringVar(value="ESI é somente leitura: o timer não é alterado.")
    tasks = queue.Queue()
    busy = [False]
    selected_id = [None]

    header = tk.Frame(dialog, bg=TEMA["bg_header"], padx=14, pady=10)
    header.pack(fill="x")
    tk.Label(header, text="EVE SSO · WALLET JOURNAL", bg=TEMA["bg_header"],
             fg=TEMA["fg_text"], font=("Segoe UI", 12, "bold")).pack(anchor="w")
    tk.Label(header, text="Autorização mínima: esi-wallet.read_character_wallet.v1",
             bg=TEMA["bg_header"], fg=TEMA["fg_hint"], font=("Segoe UI", 8)).pack(anchor="w")

    credentials = tk.Frame(dialog, bg=TEMA["bg"], padx=12, pady=8)
    credentials.pack(fill="x")
    tk.Label(credentials, text="Client ID:", bg=TEMA["bg"], fg=TEMA["fg_text"]).pack(side="left")
    entry = tk.Entry(credentials, textvariable=client_var, width=52,
                     bg=TEMA["bg_header"], fg=TEMA["fg_text"],
                     insertbackground=TEMA["fg_text"])
    entry.pack(side="left", padx=8, fill="x", expand=True)

    columns = tk.Frame(dialog, bg=TEMA["bg"], padx=12)
    columns.pack(fill="both", expand=True)
    listing = tk.Listbox(columns, height=7, bg=TEMA["card_bg"], fg=TEMA["fg_text"],
                         selectbackground=TEMA["btn_sync"], exportselection=False)
    listing.pack(fill="x")
    detail = tk.Text(columns, height=12, wrap="word", state="disabled",
                     bg=TEMA["card_bg"], fg=TEMA["fg_text"], borderwidth=0,
                     font=("Consolas", 9), padx=10, pady=8)
    detail.pack(fill="both", expand=True, pady=8)

    def output(value):
        detail.configure(state="normal")
        detail.delete("1.0", "end")
        detail.insert("1.0", value)
        detail.configure(state="disabled")

    def refresh_list():
        accounts = list_characters()
        listing.delete(0, "end")
        for item in accounts:
            suffix = " · Gamelog ativo" if (
                current_character and item["name"].casefold() == current_character.casefold()
            ) else ""
            listing.insert("end", f"{item['name']} · ID {item['character_id']}{suffix}")
        return accounts

    accounts = [refresh_list()]
    def chosen(_evt=None):
        index = listing.curselection()
        if index and index[0] < len(accounts[0]):
            selected_id[0] = accounts[0][index[0]]["character_id"]
        else:
            selected_id[0] = None

    listing.bind("<<ListboxSelect>>", chosen)

    def run_task(fn, callback):
        if busy[0]:
            return
        busy[0] = True
        def worker():
            try:
                result = fn()
                tasks.put((callback, result, None))
            except Exception as exc:
                tasks.put((callback, None, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def poll():
        if not dialog.winfo_exists():
            return
        try:
            while True:
                callback, result, error = tasks.get_nowait()
                busy[0] = False
                if error:
                    status.set("Erro: " + error)
                else:
                    callback(result)
        except queue.Empty:
            pass
        dialog.after(100, poll)

    def connect():
        client_id = client_var.get().strip()
        if not client_id:
            status.set("Informe o Client ID registrado no portal CCP.")
            return
        conf = _load_config()
        conf["esi_client_id"] = client_id
        _save_config(conf)
        status.set("Navegador EVE SSO aberto; conclua a autorização.")
        def completed(identity):
            accounts[0] = refresh_list()
            status.set(f"Conectado: {identity['name']} · Character ID {identity['character_id']}")
            output("Autorização armazenada no Gerenciador de Credenciais do Windows.\n"
                   "O programa NÃO corrige automaticamente F6, F11 ou o timer.")
        run_task(lambda: browser_login(client_id), completed)

    def journal():
        chosen()
        cid = selected_id[0]
        client_id = client_var.get().strip()
        if cid is None:
            status.set("Selecione um personagem conectado.")
            return
        if not client_id:
            status.set("Configure o Client ID da aplicação.")
            return
        status.set("Consultando Wallet ESI (respeitando cache e ETag)...")
        def completed(page):
            rows = wallet_bounty_entries(page["rows"])
            lines = [f"Fonte: {page['source']} | Lançamentos: {len(page['rows'])}",
                     f"Cache válido até: {time.strftime('%d/%m %H:%M:%S', time.localtime(page['expires']))}",
                     "Tipos: bounty_prizes, bounty_prize_corporation_tax, ess_escrow_transfer", ""]
            for item in rows[:35]:
                lines.append(f"{item['date']} | {item['ref_type']}: {item['amount']} ISK")
            if not rows:
                lines.append("Nenhum lançamento de bounty nos dados devolvidos.")
            output("\n".join(lines))
            status.set("Consulta concluída. Nenhuma sincronização aplicada.")
        run_task(lambda: get_wallet_journal(client_id, cid), completed)

    def disconnect():
        chosen()
        cid = selected_id[0]
        if cid is None:
            status.set("Selecione um personagem.")
            return
        if not messagebox.askyesno("Desconectar ESI",
                                   "Excluir as credenciais locais deste personagem?",
                                   parent=dialog):
            return
        def completed(_):
            forget_cached_character(cid)
            accounts[0] = refresh_list()
            selected_id[0] = None
            output("")
            status.set("Credenciais locais removidas. Para revogar no servidor CCP, use o portal EVE.")
        run_task(lambda: disconnect_character(cid), completed)

    controls = tk.Frame(dialog, bg=TEMA["bg"], padx=12, pady=6)
    controls.pack(fill="x")
    for label, command in (("Conectar personagem", connect),
                           ("Consultar Wallet", journal),
                           ("Desconectar", disconnect),
                           ("Fechar", dialog.destroy)):
        tk.Button(controls, text=label, command=command, bg=TEMA["btn_reset"],
                  fg=TEMA["fg_text"], relief="flat", padx=8, pady=5).pack(side="left", padx=3)
    tk.Label(dialog, textvariable=status, bg=TEMA["bg"], fg=TEMA["fg_hint"],
             wraplength=640, anchor="w", justify="left", padx=14, pady=7).pack(fill="x")
    dialog.after(100, poll)
    return dialog
