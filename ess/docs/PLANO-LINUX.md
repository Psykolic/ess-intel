# ESS — migração do desenvolvimento para Linux

**Documento de planejamento** · base: 8.1 (`E4BE950A…`) · 15/11/2026

> Objetivo: desenvolver, testar e empacotar o ESS no Linux, **sem deixar de suportar Windows**
> (o app roda onde o EVE roda; o que muda é o ambiente de engenharia).

---

## 1. Resumo executivo

O projeto já é **puro stdlib** e roda no Linux com uma única dependência de sistema (`python3-tk`).
Medi: **139 testes em 0,5 s** no Ubuntu 24.04 / Python 3.12. O que impede a mudança hoje **não é o
código**, são três coisas concretas:

1. **Descoberta dos Gamelogs** usa `ctypes.windll` + `USERPROFILE` (sem Wine/Proton/Linux).
2. **Credenciais ESI** desistem explicitamente fora do Windows (`sys.platform != "win32"`).
3. **O empacotamento** gera ZIP com separador `\`, o que quebra fora do Windows.

Além disso, a suíte tem **9 falhas no 3.12** que estão **escondidas no 3.13** por um guarda de versão
no `test_migration` — ou seja, o teste de integridade da migração está desligado na máquina onde o
projeto é desenvolvido hoje.

Proposta: 5 fases, **~3,5 dias** de trabalho, com o repositório, a CI e o empacotamento já nascendo no Linux.

**Decisões tomadas** (15/11): só a engenharia vai para o Linux (o app continua Windows); credenciais
ESI via SecretService + arquivo 0600 com aviso; CI no **runner self-hosted** `e52680v3`.

### 1.1 Estado da execução

| Fase | Estado | Evidência |
|---|---|---|
| **F0** | **concluído** (16/11 02:5x UTC) | repo `Psykolic/ess-eve-timer` em `9514a1e`; runner `e52680v3-ess` online; CI verde nas duas pernas — Linux 3.12 (self-hosted, 11 s) e Windows 3.13 (hosted, 16 s) |
| **F1** | **concluído** (16/11 03:1x UTC) | `b8ef095`: 139 testes OK em **3.10.22 / 3.12.3 / 3.13.18**; CI verde em 4 jobs (Linux 3.10/3.12/3.13 + Windows 3.13); `tools/refresh_fingerprints.py` com drift 0 |
| **F2** | **concluído** (16/11 03:4x UTC) | `8f05a89`: `evetimer/platform/` (windows/linux/base), `evetimer/log.py`, `EVE_GAMELOG_DIR`; **144 testes** nas 3 versões; CI verde; app importa e acha os Gamelogs no Windows |
| **F3** | **concluído** (16/11 03:5x UTC) | `tests/gui/` sob Xvfb: 6 testes (3 modos visuais, liga/pausa, status, destroy sem `after` pendurado, StartFrame, PickerFrame); **150 testes** (6 pulados sem `ESS_GUI=1`); `make gui` verde |
| **F4** | **concluído** (16/11 04:0x UTC) | `d953e67`: `tools/build_release.py` com `/` no lugar de `\`, `MANIFEST.txt`, validação extraindo e rodando a suíte; CI guarda o artefato; `release.yml` publica por tag. Entradas com **data fixa** → o mesmo commit gera o mesmo SHA em qualquer árvore (`3067984d…` na CI e no host). Release **v8.1.0 publicada** |

Entregue no F0: `Makefile` (`test`, `lint`, `gui`, `zip`, `venv`, `clean`), `pyproject.toml`,
`.gitignore`, `ci.yml` (2 jobos), runner próprio com serviço `eveo-ess-runner.service`, deploy key
de escrita para o host e histórico do repositório preservado (a 8.1 entrou como commit, não como
*force push*).

Entregue no F1: `canonical_dump()` com serializador próprio (o `ast.dump` não serve — ver §2.1),
`collect_symbols`/`symbols_in_source` compartilhados com a ferramenta, `DELIBERATELY_EVOLVED` e
`DISCONTINUED` como constantes, `tools/refresh_fingerprints.py` (relatório, `--diff --against <rev>`
e `--write` conservador), os 9 drifts revisados e regravados, e a matriz de versões aberta.

---

## 2. Linha de base medida (não estimada)

Ambiente: `e52680v3` · Ubuntu 24.04.5 · kernel 6.8 · **24 vCPU / 31 GB RAM / 64 GB livres**.

| Verificação | Resultado |
|---|---|
| Python | 3.12.3 |
| `tkinter` | **faltava** → instalado (`python3-tk`, Tk 8.6) |
| `python3 -m venv` | **faltava** → instalado (`python3-venv`) |
| git / gh / Xvfb / wine | presentes |
| Suíte completa (headless) | **139 testes, 0,5 s** |
| Falhas | **0** em 3.10.22, 3.12.3 e 3.13.18 (eram 9 no 3.12 — resolvidas no F1) |

### 2.1 Por que as 9 falham

`test_migration` compara o *hash* de `ast.dump()` de cada função com um arquivo de *fingerprints*
gravado na migração. Dois problemas independentes:

**(a) O dump AST mudou no Python 3.13.** Ele passou a omitir campos vazios:

```
3.12 → arguments(posonlyargs=[], args=[…], kwonlyargs=[], kw_defaults=[], defaults=[])
3.13 → arguments(args=[…])
```

O teste contorna isso com um guarda:

```python
if sys.version_info[:2] == (3, 12):   # ← só compara no 3.12
```

Como o desenvolvimento é feito no **3.13**, a comparação **nunca roda** e o teste passa vazio —
é por isso que a suíte “passa” no Windows. A primeira correção tentada foi
`ast.dump(..., show_empty=True)`, que iguala 3.12 e 3.13 — mas **não o 3.10**: o AST de 3.10 não tem
o campo `type_params` (entrou no 3.12), então 99 símbolos divergiam por estrutura, não por código.
A solução definitiva foi serializar o nó a partir de `_fields`, ignorando `type_comment` e
`type_params` (`canonical_dump()` em `tests/test_migration.py`).

**(b) 9 símbolos realmente mudaram** desde que os fingerprints foram gravados:

| Símbolo | Origem da mudança |
|---|---|
| `_FileWriter.__init__`, `.write`, `.flush` | correção do log de hoje (prefixo duplicado) |
| `_save_fleet_names`, `TimerFrame._start_log_watch`, `TimerFrame._start_from_first_bounty`, `TimerFrame._build_ui`, `TimerFrame._build_ultra`, `TimerFrame._set_visual` | refatorações da 8.1 (não listadas em `deliberately_evolved`) |

Ou seja: drift **legítimo e não revisado**, porque o guarda o escondeu.

### 2.2 O ZIP atual não é portátil

O pacote `ess-eve-timer-8.1.zip` tem **60 de 60 entradas com barra invertida** (`ess-eve-timer-8.1\README.md`).
O `unzip` do Linux tolera (avisa), mas `zipfile` do Python, Java, Docker e a maioria das CI
interpretam isso como **nome de arquivo literal** — o diretório não existe. Empacotar com
`Compress-Archive` é o que introduz o problema.

---

## 3. O que prende o projeto no Windows

| # | Ponto | Arquivo | Hoje | Precisa |
|---|---|---|---|---|
| 1 | Descoberta dos Gamelogs | `evetimer/services/gamelogs.py` | `ctypes.windll.shell32.SHGetFolderPathW` + `USERPROFILE`, `OneDrive/Documents` | **agora:** override `EVE_GAMELOG_DIR` (fixtures nos testes). Wine/Proton → F5 |
| 2 | Credenciais ESI | `evetimer/services/esi_auth.py` | `if sys.platform != "win32": raise` → ESI **desligado** fora do Windows | backend SecretService (keyring) + opção de arquivo 0600 avisada |
| 3 | DPI / cantos arredondados | `evetimer/services/platform.py` | já guardado por `sys.platform.startswith("win")` → no-op | nada (só formalizar a fronteira) |
| 4 | Launcher | `EVETimer_Dashboard_Melhorado.pyw` | `.pyw` = sem console, Windows | **mantém** (o app é Windows); `.desktop` → F5 |
| 5 | Dados/config | `evetimer/config/storage.py` | `~/.evetimer` | OK nos dois (opcional: XDG no Linux) |
| 6 | Instalação de extras | `requirements-esi.txt` | `py -m pip …` no README | `python3 -m pip` + venv (documentação) |

Nada disso exige reescrever o núcleo: são **6 pontos de contato com o SO**, todos concentrados em
2 arquivos + 1 launcher.

---

## 4. Estrutura proposta do repositório

```
ess-eve-timer/
├── evetimer/
│   ├── app.py
│   ├── config/            constants.py, storage.py
│   ├── core/              cycle.py, session.py, confidence.py
│   ├── services/
│   │   ├── gamelogs.py        ← só parsing (sem caminho de SO)
│   │   ├── history.py
│   │   ├── synchronization.py
│   │   ├── esi_auth.py
│   │   ├── esi_wallet.py
│   │   ├── payouts.py
│   │   ├── fleet.py
│   │   └── ...
│   ├── platform/          ← NOVO: tudo que toca o sistema operacional
│   │   ├── __init__.py        current() → implementação da plataforma
│   │   ├── base.py            Protocol + dataclasses (GamelogDir, SecureStore)
│   │   ├── windows.py         SHGetFolderPathW, Credential Manager, DWM
│   │   ├── wine.py            prefixos Wine / Proton / Lutris (roda como Windows)
│   │   └── linux.py           caminhos nativos, SecretService, sem DWM
│   ├── ui/                timer.py, dashboard.py, navigation.py, charts…
│   └── log.py             ← NOVO: o writer de log sai de config/storage.py
├── tests/
│   ├── unit/              (os 10 módulos atuais)
│   ├── gui/               ← NOVO: smoke de Tkinter sob Xvfb
│   ├── fixtures/          migration_fingerprints.json, gamelogs de amostra
│   └── conftest_helpers.py
├── tools/
│   ├── build_release.py   ← NOVO: zip com "/" + SHA256 + verificação
│   ├── refresh_fingerprints.py  ← NOVO: regenera e mostra o diff por símbolo
│   └── smoke_xvfb.sh
├── docs/                  ARCHITECTURE.md, ESI.md, TESTE.md, PLANO-LINUX.md
├── .github/workflows/     ci.yml (matriz 3.10/3.12/3.13), release.yml
├── Makefile
├── pyproject.toml         (ruff + config de teste; zero dependência de runtime)
└── requirements-esi.txt   (keyring, requests — opcional)
```

**Decisão de layout:** manter `evetimer/` na raiz (sem `src/`). Motivo: os testes importam
`evetimer` diretamente e o pacote distribuído é a própria pasta; `src/` só acrescentaria um passo
de instalação sem ganho real aqui.

**Separação-chave:** `platform/` é a **única** pasta que pode importar `ctypes`, `winreg` ou
conhecer caminhos de SO. Isso dá para testar: um teste de arquitetura (`test_architecture.py`)
proíbe `ctypes`/`winreg`/`USERPROFILE` fora de `evetimer/platform/`.

---

## 5. Camada de plataforma (a API que resolve os 6 pontos)

```python
# evetimer/platform/base.py
class Platform(Protocol):
    name: str                                   # "windows" | "wine" | "linux"

    def gamelog_dirs(self) -> list[Path]: ...   # candidatos, do mais provável ao menos
    def data_dir(self) -> Path: ...             # ~/.evetimer (ou XDG no Linux, opt-in)
    def secure_store(self) -> SecureStore | None: ...  # keyring ou None
    def prepare_window(self, root) -> None: ... # DPI/DWM (no-op fora do Windows)
    def launcher_hint(self) -> str: ...         # ".pyw" ou "ess-eve-timer"
```

Implementações:

| Plataforma | `gamelog_dirs()` |
|---|---|
| `windows` | `SHGetFolderPathW(Documents)` → `…\EVE\logs\Gamelogs`; `USERPROFILE\OneDrive\Documents\…` |
| `wine` | `~/.wine/drive_c/users/*/Documents/EVE/logs/Gamelogs` |
| `proton` | `~/.steam/steam/steamapps/compatdata/8500/pfx/drive_c/users/*/Documents/EVE/logs/Gamelogs` |
| `lutris` | `~/Games/*/drive_c/users/*/Documents/EVE/logs/Gamelogs` |
| `linux` | `~/Documents/EVE/logs/Gamelogs` (nativo/não-Wine) |

`SecureStore`:

| Backend | Quando | Garantia |
|---|---|---|
| Credential Manager | Windows | DPAPI (atual) |
| SecretService | Linux com sessão gráfica (GNOME/KWallet) | keyring do usuário |
| Arquivo 0600 | Linux sem keyring | **aviso explícito na UI**, opt-in em `config.json` |

Regra mantida: **falhar fechado**. Sem backend seguro e sem opt-in, o ESI fica desligado — nunca
grava token em texto puro por conta própria.

---

## 6. Ambiente de desenvolvimento no Linux

```bash
# 1) dependências de sistema (uma vez)
sudo apt-get install -y python3-tk python3-venv git gh xvfb unzip

# 2) repositório
git clone <remote> ~/ess-eve-timer && cd ~/ess-eve-timer

# 3) venv + extras opcionais
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-esi.txt      # só para testar ESI de verdade

# 4) ciclo curto
make test        # 139+ testes, < 1 s
make gui         # smoke do Tkinter sob Xvfb
make zip         # pacote com "/" + SHA256
```

`Makefile` alvo:

| Alvo | O que faz |
|---|---|
| `make test` | `python -m unittest discover -s tests/unit -q` |
| `make gui` | `xvfb-run -a python -m unittest discover -s tests/gui` |
| `make lint` | `ruff check` + teste de arquitetura (fronteira de `platform/`) |
| `make zip` | `tools/build_release.py` → `dist/ess-eve-timer-<versao>.zip` |
| `make check` | `lint + test + gui` (é o que a CI chama) |

---

## 7. Testes: o que muda

| Camada | Hoje | Proposta |
|---|---|---|
| Unidade | 139 testes, headless | mesma base + canonical dump no `test_migration` |
| Integridade de migração | **desligada no 3.13**, quebrada no 3.12 | serializador canônico próprio + fingerprints revisados; roda em 3.10/3.12/3.13 |
| GUI | inexistente | `tests/gui/` com Tk sob Xvfb: monta `TimerFrame` nos 3 modos, liga/pausa, status e `destroy` sem `after` pendurado; abre `StartFrame`/`PickerFrame` |
| Plataforma | inexistente | testes por implementação com *fixtures* de diretórios falsos (sem depender de Wine) |
| Arquitetura | inexistente | falha se `ctypes`/`winreg`/`USERPROFILE` aparecer fora de `platform/` |
| Matriz de versões | só 3.13 | 3.10, 3.12, 3.13 na CI (foi a falta disso que escondeu as 9 falhas) |

---

## 8. CI e qualidade

**Decisão: runner self-hosted `e52680v3`.** Um detalhe importante que a escolha traz:

> O runner que existe hoje (`e52680v3-linux`) está registrado **no repositório `Psykolic/eve-o-custom`**
> e está desligado pela pausa da esteira. Runners no GitHub são por repositório (a conta é de usuário,
> sem runner de organização), então o ESS **precisa do seu próprio runner** — uma segunda instância,
> independente, na mesma máquina.

Plano de CI:

| Item | Como |
|---|---|
| Runner | `actions-runner-ess` em `~/actions-runner-ess`, serviço `systemd --user` (`eveo-ess-runner.service`) |
| Independência | não religa a esteira do EVE-O; o runner do ESS é outro processo, outro diretório |
| Disparo | `push`/`pull_request`, matriz `3.10 / 3.12 / 3.13` |
| Etapas | `make lint` → `make test` → `make gui` (Xvfb) → `make zip` (artefato) |
| Release | tag `v*` → suíte + ZIP + SHA256 no corpo da release |

A matriz de versões é obrigatória: é exatamente o que teria pego o problema do `ast.dump`.

**Fallback:** se o runner ficar indisponível, o `make check` roda igual na máquina de dev — a CI
não é o único caminho para validar.

---

## 9. Empacotamento

| Item | Hoje | Feito (F4) |
|---|---|---|
| Formato | ZIP de código-fonte | igual (o app é stdlib puro; não precisa de binário) |
| Gerador | `Compress-Archive` (Windows) | `tools/build_release.py` (stdlib, portátil) |
| Separador | `\` (quebra fora do Windows) | `/`, verificado pelo próprio build |
| `__pycache__` | excluído manualmente | excluído **e verificado** |
| Integridade | SHA256 informado no chat | `MANIFEST.txt` por arquivo + SHA do ZIP no corpo da release |
| Validação | extrair e rodar a suíte à mão | automática: extrai, `compileall` e roda os 150 testes |
| Repro | — | mesmo commit → mesmo SHA: todas as entradas do ZIP usam a data do commit, então árvores diferentes geram bytes iguais |

> A release **v8.1.0** foi publicada antes desta correção (asset `5a246cf1…`); o conteúdo é o
> mesmo, mas o arquivo ainda carrega os mtimes do checkout. Da tag seguinte em diante o hash é
> estável e reconferível por qualquer pessoa.

**Sobre `.exe`:** PyInstaller **não** faz *cross-build*. Se algum dia for necessário, o build do
executável fica no Windows (ou sob Wine, com ressalvas). Não é requisito para esta migração.

---

## 10. Fases

| Fase | Escopo | Entrega verificável | Esforço |
|---|---|---|---|
| **F0 — Base** | repo git + GitHub, runner `ess` registrado, `.gitignore`, `Makefile`, `pyproject`, `ci.yml` | 139 testes no Linux: 130 verdes + 9 documentadas | 0,5 dia ✅ |
| **F1 — Suíte portátil** | serializador canônico, `refresh_fingerprints.py`, revisão dos 9 drifts, matriz 3.10/3.12/3.13 | **139 verdes nas 3 versões** | 1 dia ✅ |
| **F2 — Fronteira de plataforma** | extrair `platform/` + `log.py`, override `EVE_GAMELOG_DIR`, teste de arquitetura | nenhum `ctypes`/`USERPROFILE` fora de `platform/` | 0,5 dia ✅ |
| **F3 — GUI smoke** | `tests/gui` sob Xvfb: monta `TimerFrame` nos 3 modos, liga/pausa, status e `destroy` sem `after` pendurado; abre `StartFrame`/`PickerFrame` | GUI coberta na CI | 0,5 dia ✅ |
| **F4 — Empacotamento** | `build_release.py`, manifest, validação automática, release no GitHub | `dist/*.zip` portátil + release com SHA | 0,5 dia ✅ |
| **F5 — fora de escopo** | credenciais no Linux (SecretService + arquivo 0600), launcher `.desktop`, Wine/Proton | só se o app for rodar no Linux | — |

Total: **~3 dias** — **todas as fases planejadas concluídas**.

> Por que credenciais saíram do caminho crítico: com desenvolvimento Linux e app no Windows, o
> `SecureStore` não tem consumidor hoje. Fica desenhado (§5) e implementado quando houver uso.

### Fora de escopo agora (F5, se um dia for preciso)

Descoberta de Gamelogs em prefixo **Wine / Proton / Lutris** e launcher `.desktop`: como o app roda
no Windows, isso não é necessário para a engenharia. O gancho fica pronto (`platform.wine`), mas o
caminho nativo só é ligado quando/se houver port.

### Critérios de aceite da migração

1. `make check` verde na CI self-hosted **nas 3 versões**, sem teste pulado por versão.
2. ZIP gerado no Linux abre em Windows, Linux e no `zipfile` do Python sem aviso.
3. Nenhum `import ctypes` / `USERPROFILE` fora de `evetimer/platform/`.
4. Suíte ≥ 139 testes, com GUI smoke, em < 5 s.
5. App continua abrindo no Windows exatamente como hoje (teste de fumaça manual na 8.1).

---

## 11. Riscos

| Risco | Impacto | Mitigação |
|---|---|---|
| Fingerprints regenerados esconderem regressão real | alto | regenerar **por símbolo**, com diff revisado e motivo escrito (script imprime o diff do dump) |
| ESI no Linux guardar token de forma insegura | alto | falhar fechado; arquivo 0600 só com opt-in explícito e aviso |
| Tkinter sem display na CI | médio | `xvfb-run`; testes de GUI marcados e puláveis fora do X |
| Runner self-hosted é ponto único (máquina pausada/off) | médio | runner do ESS separado do EVE-O + `make check` local como fallback |
| Divergência de comportamento entre SOs | médio | matriz Windows + Linux na CI, mesma suíte |
| Perder o suporte a Windows ao “linuxificar” | alto | `platform/windows.py` mantém os caminhos atuais; teste de regressão por plataforma |

---

## 12. Decisões tomadas

| # | Decisão | Consequência |
|---|---|---|
| 1 | **Só a engenharia vai para o Linux** | Gamelog Wine/Proton/Lutris e launcher `.desktop` saem do escopo (F5). F2 cai de 1,5 para 0,5 dia; entra o override `EVE_GAMELOG_DIR` para os testes usarem fixtures. |
| 2 | **SecretService + arquivo 0600 com aviso** | `platform/linux.py` implementa `secure_store()` com `keyring`; sem backend, a UI pede opt-in explícito antes de gravar. Nada em texto puro por padrão. |
| 3 | **CI self-hosted no `e52680v3`** | Precisa de um **runner próprio do ESS** (o existente está preso ao `eve-o-custom` e desligado). Nova instância `actions-runner-ess` + `eveo-ess-runner.service`, independente da pausa. |

### Perguntas em aberto (para o F0)

- Nome e visibilidade do repositório: sugestão **`Psykolic/ess-eve-timer`**, privado.
- O runner do ESS pode ser criado como serviço `systemd --user` do `asdrubous` (mesmo padrão do anterior)?

---

## 13. Anexo — comandos já validados

```bash
# baseline medido hoje no e52680v3
python3 -V                       # 3.12.3
python3 -c "import tkinter"      # OK após apt install python3-tk
cd ess-eve-timer-8.1 && python3 -B -m unittest discover -s tests -q
# → Ran 139 tests · 9 failures (todas test_migration)

# prova de que o dump canônico iguala as versões
python3 -c "import ast,hashlib;d=ast.dump(ast.parse('def f(x):\n    return x + 1\n'),
  include_attributes=False, show_empty=True);print(hashlib.sha256(d.encode()).hexdigest())"
# → 5f74900b344c8cadf4b94132e78ed4950a4e9ccad8b8c1722a5e75c317e86085 (igual no 3.12 e no 3.13)
```
