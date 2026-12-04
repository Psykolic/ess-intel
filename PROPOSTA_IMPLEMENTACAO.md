# Proposta de Implementação — Painel Pessoal de Intel EVE Online

> Baseado na especificação final (`EVE_Intel_Documentacao_Final.md`) e na proposta original (`Proposta_Painel_Intel_EVE.md`)

---

## 1. Resumo do Projeto

**Objetivo:** Aplicativo desktop Windows (Python + PySide6 + SQLite) que monitora canais de intel de múltiplas contas EVE Online, exibe um mapa interativo de stargates com alertas sonoros configuráveis por distância do home system, e integra kills do zKillboard + contexto do DOTLAN.

**Escopo MVP (esta versão):**
- Mapa 2D com zoom/pan, nós = sistemas, arestas = stargates permanentes
- Leitura de chatlogs locais (UTF-16 LE, múltiplos arquivos/contas)
- Parser de intel: avistamentos, clears, perguntas, direção, ambiguidade
- Deduplicação cross-client (mesmo report em 7 logs = 1 evento, 1 som)
- Alertas sonoros por faixa de jumps (ex: 0–5 jumps inclusive)
- zKillboard R2Z2 feed (cursor persistente, backoff, dedup por killmail_id)
- DOTLAN: abrir página do sistema + validar RSS para importação futura
- SQLite local: eventos, observações, menções, kills, cursors, alertas, preferências
- Performance alvo: ≥95% reports visíveis em ≤2s após write no disco (7 clientes)

**Fora do escopo MVP:** servidor web, WebSocket, threat score, jump drive calc, painel compartilhado, ESI aggregated (opcional pós-piloto).

---

## 2. Arquitetura de Alto Nível

```
┌─────────────────────────────────────────────────────────────────┐
│                      PROCESSO PRINCIPAL (GUI)                   │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐             │
│  │  QGraphics  │  │  Feed/Lista │  │  Detalhes   │  ← Qt Widgets│
│  │   View/Mapa │  │  Eventos    │  │  Sistema    │             │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘             │
│         │                │                │                    │
│         ▼                ▼                ▼                    │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │              CAMADA DE APLICAÇÃO (Qt Signals/Slots)     │   │
│  │  EventBus: new_sighting, new_kill, config_changed, ...  │   │
│  └────────────────────────┬────────────────────────────────┘   │
│                           │                                     │
└───────────────────────────┼─────────────────────────────────────┘
                            │
        ┌───────────────────┼───────────────────┐
        ▼                   ▼                   ▼
┌───────────────┐   ┌───────────────┐   ┌───────────────┐
│  Log Watcher  │   │  SDE/Graph    │   │  Ext Services │
│  (thread)     │   │  (thread)     │   │  (thread)     │
│               │   │               │   │               │
│ - tail files  │   │ - load SDE    │   │ - zKill R2Z2  │
│ - detect enc  │   │ - BFS jumps   │   │ - DOTLAN RSS  │
│ - parse lines │   │ - recalc on   │   │ - (ESI opt)   │
│ - emit raw    │   │   home change │   │               │
└───────┬───────┘   └───────┬───────┘   └───────┬───────┘
        │                   │                   │
        └───────────────────┼───────────────────┘
                            ▼
                 ┌─────────────────────┐
                 │   SQLITE WRITER     │
                 │   (single thread,   │
                 │    serialized txns) │
                 └──────────┬──────────┘
                            │
                            ▼
                 ┌─────────────────────┐
                 │    SQLITE DB        │
                 │  (WAL mode, local)  │
                 └─────────────────────┘
```

**Princípios:**
- **Single-writer SQLite**: uma thread serializa todas as transações; GUI lê via `SELECT` ou sinais pós-commit.
- **Off-GUI threads**: I/O de arquivo, HTTP, BFS de grafo rodam em `QThread` / `QRunnable` + `QThreadPool`.
- **Configuração persistente**: JSON em `%APPDATA%/EVE-Intel/prefs.json` (home, min/max jumps, canais, log folder, som).
- **First-run**: cria prefs, importa SDE, inicia no EOF dos logs conhecidos.

---

## 3. Estrutura de Módulos (Pacote `eve_intel`)

```
eve_intel/
├── __main__.py              # entry point (pythonw.exe)
├── app.py                   # QApplication, janela principal, wiring
├── config/
│   ├── __init__.py
│   ├── prefs.py             # dataclass Preferences + load/save/validate
│   └── defaults.py          # valores padrão (JZV-F4, 0-5, som default)
├── db/
│   ├── __init__.py
│   ├── schema.sql           # DDL completo (ver seção 4)
│   ├── connection.py        # singleton connection (WAL, pragmas)
│   ├── writer.py            # Thread escritor + queue de transações
│   └── repositories/        # um por tabela principal
│       ├── __init__.py
│       ├── systems.py
│       ├── log_files.py
│       ├── events.py
│       ├── mentions.py
│       ├── kills.py
│       ├── cursors.py
│       ├── alerts.py
│       └── dotlan.py
├── sde/
│   ├── __init__.py
│   ├── importer.py          # download + parse SDE (YAML/CSV) → systems, gates
│   ├── graph.py             # adjacência, BFS distances, cache por home
│   └── models.py            # System, Gate, Region dataclasses
├── logs/
│   ├── __init__.py
│   ├── discover.py          # encontra pasta Documents/EVE/logs, enumera arquivos
│   ├── watcher.py           # LogWatcher (QThread): tail, encoding, session, truncation
│   ├── parser.py            # IntelParser: regex + vocab → Mention/Event raw
│   └── models.py            # LogFile, LogLine, ParsedEvent
├── intel/
│   ├── __init__.py
│   ├── processor.py         # Pipeline: identify → interpret → persist → alert
│   ├── deduplicator.py      # dedup key: channel+author+eve_time+normalized_text
│   ├── classifier.py        # sighting / question / clear / direction / ambiguous
│   ├── vocabulary.py        # vocab configurável (YAML/JSON) para abreviações regionais
│   └── models.py            # IntelEvent, Observation, Mention, Sighting
├── zkill/
│   ├── __init__.py
│   ├── client.py            # R2Z2 client: sequence.json → numbered files, UA, backoff
│   ├── processor.py         # filtra por sistemas locais, upsert kill + cursor txn
│   └── models.py            # Killmail, ZKillCursor
├── dotlan/
│   ├── __init__.py
│   ├── client.py            # HTTP + RSS parse, validação de item real
│   └── models.py            # DotlanEvent
├── map/
│   ├── __init__.py
│   ├── view.py              # QGraphicsView custom (zoom, pan, selection)
│   ├── scene.py             # QGraphicsScene: SystemNode, GateEdge, HomeStar
│   ├── items.py             # SystemNode (pulse anim), GateEdge, HomeMarker
│   ├── renderer.py          # layout 2D (x,y do SDE), região vs proximidade
│   └── styles.py            # QPen/QBrush, tema dark/light, reduced motion
├── ui/
│   ├── __init__.py
│   ├── main_window.py       # QMainWindow: mapa + feed + details + statusbar
│   ├── feed_widget.py       # QListView/QTableView cronológico (UTC)
│   ├── detail_widget.py     # detalhe do sistema: reports, kills, idade
│   ├── config_dialog.py     # home, min/max, canais, log folder, som, mapa
│   ├── channel_selector.py  # tree: conta → canais → checkboxes
│   └── status_bar.py        # fonte: último OK, estado, contadores
├── audio/
│   ├── __init__.py
│   ├── player.py            # QSoundEffect / simpleaudio (WAV/OGG)
│   └── alerts.py            # mapa evento→som, cooldown por evento (dedup)
└── utils/
    ├── __init__.py
    ├── eve_time.py          # parsing EVE time → UTC datetime
    ├── paths.py             # app data dir, log discovery, SDE cache
    └── logging.py           # structured logging (file + console)
```

---

## 4. Esquema SQLite (DDL)

```sql
-- eve_intel/db/schema.sql
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

-- Sistemas e gates (SDE versionado)
CREATE TABLE systems (
    system_id     INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    region_id     INTEGER NOT NULL,
    x             REAL NOT NULL,
    y             REAL NOT NULL,
    security      REAL,
    sde_version   TEXT NOT NULL
);
CREATE INDEX idx_systems_region ON systems(region_id);
CREATE INDEX idx_systems_name ON systems(name);

CREATE TABLE gates (
    from_system   INTEGER NOT NULL REFERENCES systems(system_id),
    to_system     INTEGER NOT NULL REFERENCES systems(system_id),
    sde_version   TEXT NOT NULL,
    PRIMARY KEY (from_system, to_system, sde_version)
);

-- Arquivos de log monitorados
CREATE TABLE log_files (
    file_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    path          TEXT NOT NULL UNIQUE,
    session_id    TEXT NOT NULL,          -- identifica sessão do cliente
    channel       TEXT NOT NULL,          -- nome do canal
    observer      TEXT NOT NULL,          -- character name
    encoding      TEXT NOT NULL DEFAULT 'utf-16-le',
    offset        INTEGER NOT NULL DEFAULT 0,  -- último byte confirmado
    active        INTEGER NOT NULL DEFAULT 1,
    first_seen    TEXT NOT NULL,          -- UTC ISO8601
    last_check    TEXT NOT NULL
);
CREATE INDEX idx_log_files_active ON log_files(active);

-- Eventos de chat (deduplicados cross-client)
CREATE TABLE chat_events (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key     TEXT NOT NULL UNIQUE,   -- channel|author|eve_time|norm_text_hash
    channel       TEXT NOT NULL,
    author        TEXT NOT NULL,
    eve_time      TEXT NOT NULL,          -- UTC ISO8601 (hora da ocorrência)
    original_text TEXT NOT NULL,
    received_at   TEXT NOT NULL,          -- UTC ISO8601 (hora de recebimento local)
    interpretation TEXT                   -- JSON: classified type, raw matches
);
CREATE INDEX idx_chat_events_time ON chat_events(eve_time);
CREATE INDEX idx_chat_events_channel ON chat_events(channel);

-- Observações: cada ocorrência do mesmo evento em arquivo diferente
CREATE TABLE observations (
    obs_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      INTEGER NOT NULL REFERENCES chat_events(event_id) ON DELETE CASCADE,
    file_id       INTEGER NOT NULL REFERENCES log_files(file_id),
    line_pos      INTEGER NOT NULL,       -- posição da linha no arquivo
    UNIQUE (event_id, file_id, line_pos)
);

-- Menções/avistamentos por sistema
CREATE TABLE mentions (
    mention_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      INTEGER NOT NULL REFERENCES chat_events(event_id) ON DELETE CASCADE,
    snippet       TEXT NOT NULL,          -- trecho do texto original
    system_id     INTEGER REFERENCES systems(system_id),  -- NULL se ambíguo
    ambiguous     INTEGER NOT NULL DEFAULT 0,
    class         TEXT NOT NULL,          -- 'sighting'|'question'|'clear'|'direction'|'ambiguous'
    quantity      INTEGER,                -- ex: "+3 neuts" → 3
    direction_from INTEGER REFERENCES systems(system_id), -- se direção explícita
    direction_to   INTEGER REFERENCES systems(system_id),
    occurrence_at TEXT NOT NULL,          -- UTC da ocorrência (pode ≠ eve_time se clear posterior)
    UNIQUE (event_id, system_id, class, occurrence_at)
);
CREATE INDEX idx_mentions_system_time ON mentions(system_id, occurrence_at);
CREATE INDEX idx_mentions_class ON mentions(class);

-- Kills (zKillboard R2Z2)
CREATE TABLE kills (
    killmail_id   INTEGER PRIMARY KEY,
    system_id     INTEGER NOT NULL REFERENCES systems(system_id),
    ship_type_id  INTEGER,
    victim_char_id INTEGER,
    victim_corp_id INTEGER,
    victim_alli_id INTEGER,
    attackers_json TEXT NOT NULL,         -- array resumido
    combat_at     TEXT NOT NULL,          -- UTC do combate (killmail timestamp)
    published_at  TEXT,                   -- UTC publicação zKill (se disponível)
    received_at   TEXT NOT NULL,          -- UTC recebimento local
    source        TEXT NOT NULL DEFAULT 'zkill_r2z2',
    zkill_url     TEXT
);
CREATE INDEX idx_kills_system_time ON kills(system_id, combat_at);
CREATE INDEX idx_kills_received ON kills(received_at);

-- Cursor global R2Z2
CREATE TABLE zkill_cursor (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    sequence      INTEGER NOT NULL,
    last_success  TEXT NOT NULL,          -- UTC
    last_attempt  TEXT NOT NULL,
    gap_detected  INTEGER NOT NULL DEFAULT 0
);

-- Alertas sonoros emitidos (dedup por evento)
CREATE TABLE alerts (
    alert_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      INTEGER NOT NULL REFERENCES chat_events(event_id),
    system_id     INTEGER NOT NULL REFERENCES systems(system_id),
    distance      INTEGER NOT NULL,       -- jumps calculados
    reason        TEXT NOT NULL,          -- 'sighting_in_range'|'kill_in_range'|...
    emitted_at    TEXT NOT NULL,          -- UTC
    UNIQUE (event_id, system_id)          -- um som por evento
);
CREATE INDEX idx_alerts_time ON alerts(emitted_at);

-- Eventos DOTLAN (RSS importado)
CREATE TABLE dotlan_events (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id     TEXT NOT NULL,          -- GUID do feed item
    system_id     INTEGER REFERENCES systems(system_id),
    region_id     INTEGER REFERENCES systems(region_id),
    title         TEXT NOT NULL,
    link          TEXT NOT NULL,
    published_at  TEXT NOT NULL,
    received_at   TEXT NOT NULL,
    raw_xml       TEXT,
    UNIQUE (source_id)
);
CREATE INDEX idx_dotlan_system_time ON dotlan_events(system_id, published_at);

-- Preferências (chave-valor, uma linha)
CREATE TABLE preferences (
    key           TEXT PRIMARY KEY,
    value         TEXT NOT NULL
);
```

---

## 5. Pipeline de Processamento de Intel (Detalhado)

### 5.1 LogWatcher (thread dedicada)
- Usa `watchdog` ou polling `os.path.getsize` + `open(..., 'rb')` com `seek(offset)`
- Detecta encoding: BOM UTF-16 LE → `utf-16-le`; fallback `cp1252`/`latin-1`
- Lida com:
  - **Linha parcial**: buffer até `\n` ou timeout 500ms
  - **Nova sessão**: cabeçalho `-----` ou mudança de character name → novo `session_id`
  - **Truncamento**: `offset > filesize` → reset para 0 + log warning
  - **Rotação de arquivo**: inode/path change → novo `LogFile` row, offset=0
- Emite `raw_line_ready(file_id, line_text, line_byte_start, line_byte_end)` via `QThread` signal

### 5.2 IntelParser (stateless, testável)
```python
# Regex base (exemplo)
SIGHTING_RE   = re.compile(r'(.+?)\s+([+-]\d+)\s+(\w+)')          # "JZV-F4 +3 neuts"
CLEAR_RE      = re.compile(r'(.+?)\s+(clear|clr|clean)\b', re.I)
QUESTION_RE   = re.compile(r'(.+?)\s+(clear\?|clr\?|\?)', re.I)
DIRECTION_RE  = re.compile(r'(.+?)\s*[→->]\s*(.+)', re.I)        # "A -> B"
SYSTEM_TOKEN  = re.compile(r'\b([A-Z0-9]{3}-[A-Z0-9]{3})\b')     # JZV-F4
```
- Normalização: trim, collapse spaces, mantém números/?/setas
- Retorna `ParsedMention(snippet, system_tokens, class, quantity, direction_from, direction_to, ambiguous)`

### 5.3 IntelProcessor (orquestra em writer thread)
1. **Identify**: `dedup_key = f"{channel}|{author}|{eve_time}|{hash(norm_text)}"`
2. **Interpret**: resolve tokens → `system_id` via `vocabulary.resolve(token, channel_region)`; se múltiplos → `ambiguous=True`
3. **Persist** (single transaction):
   - `INSERT OR IGNORE chat_events ...` → get `event_id`
   - `INSERT observations ...`
   - `INSERT mentions ...` (um por sistema citado)
   - Se `class == 'sighting'` e `distance_in_range(system_id)`: `INSERT alerts ...` + emit `sound_ready(system_id, distance)`
   - `UPDATE log_files SET offset = new_offset WHERE file_id = ?`
4. **Notify**: `event_committed(event_id, mentions[])` → GUI atualiza mapa/feed

### 5.4 Vocabulário Regional (configurável)
```yaml
# vocab.yaml (carregado na pasta de config)
regions:
  "The Forge":
    "Jita": 30000142
    "Perimeter": 30000144
  "Nullsec":
    "JZV-F4": 30005000
    "JZV": 30005000   # abreviação
    "F4": 30005000
aliases:
  "neut": "neutral"
  "hostil": "hostile"
  "red": "hostile"
```
- Editor na `ConfigDialog` para adicionar/remover após observar canais reais

---

## 6. Mapa (QGraphicsView) — Detalhes de Implementação

### 6.1 Layout de Nós
- Usa coordenadas `(x, y)` do SDE (já em 2D, escala arbitraria)
- `SystemNode`: `QGraphicsEllipseItem` + `QGraphicsTextItem` (nome + jumps)
- `HomeMarker`: estrela amarela (`QPolygonF`) sobreposta ao node
- `GateEdge`: `QGraphicsPathItem` (linha reta ou curva Bézier suave)

### 6.2 Modos de Visualização
| Modo | Filtro | Centro | Zoom Inicial |
|------|--------|--------|--------------|
| **Proximidade** | `distance <= max_jumps + 2` | Home | Fit nodes |
| **Região** | `region_id == home_region` | Centro da região | Fit region |

### 6.3 Animações
- **Pulse**: `QPropertyAnimation` no `pen.width` / `brush.opacity` (800ms, 1 ciclo)
- **Kill marker**: `QGraphicsPixmapItem` (ícone skull) com fade-out 10s
- **Reduced motion** (config): desativa pulse/kill anim; mantém cores/texto

### 6.4 Interação
- **Click** em node → `detail_widget.show_system(system_id)`
- **Right-click** → context menu: "Open in DOTLAN", "Copy system name", "Set as home"
- **Wheel** → zoom (centered on cursor); **Drag** → pan
- **Hover** → tooltip: sistema, região, sec status, jumps to home, last report age

### 6.5 Performance
- `setRenderHint(QPainter.Antialiasing, False)` em zoom < 0.5
- `QGraphicsItem.setFlag(ItemClipsToShape)` + `setCacheMode(DeviceCoordinateCache)`
- Viewport culling: só itens em `sceneRect()` visível recebem update
- Meta: 60fps com ~500 nós visíveis (região inteira)

---

## 7. zKillboard R2Z2 — Cliente Robusto

```python
# zkill/client.py
class ZKillR2Z2Client:
    BASE = "https://r2z2.zkillboard.com"
    UA = "EVE-Intel/1.0 (+https://github.com/...; contato@...)"
    
    async def fetch_sequence(self) -> int:
        # GET /ephemeral/sequence.json → {"sequence": 12345}
    
    async def fetch_file(self, seq: int) -> bytes:
        # GET /{seq}.json.gz → gzip JSON lines (killmails)
    
    def process_killmail(self, km: dict) -> Optional[Killmail]:
        # Filtra: system_id em systems conhecidos (local_set)
        # Extrai: ship, victim, attackers resumidos, timestamps
    
    async def run_once(self):
        seq = await self.fetch_sequence()
        while self.cursor.sequence < seq:
            data = await self.fetch_file(self.cursor.sequence + 1)
            for km in parse_json_lines(data):
                if kill := self.process_killmail(km):
                    yield kill
            self.cursor.sequence += 1
            await self.persist_cursor()
        # 404 na ponta → await asyncio.sleep(6) antes de retry
```

**Backoff / Rate limit:**
- `429` ou `5xx` → `sleep(min(60, 2^retry * 2))` + jitter
- `404` na ponta → `sleep(6)` (conforme spec)
- Gap detectado (cursor vencido) → `gap_detected=1`, log, retoma em sequência disponível, **sem som de recuperação**

---

## 8. DOTLAN — Integração Mínima MVP

1. **Link do mapa**: `https://evemaps.dotlan.net/system/{system_name}` → `QDesktopServices.openUrl()`
2. **RSS validation** (item real):
   - Fetch `https://evemaps.dotlan.net/feed/{system_name}`
   - Parse: `<item><title>`, `<link>`, `<pubDate>`, `<guid>`
   - Validação: title contém sistema/região conhecida; link aponta para DOTLAN; guid estável
   - Se válido → habilita `auto_import = True` nas prefs
3. **Importação** (quando habilitada):
   - Poll a cada 5min (config)
   - `INSERT OR IGNORE dotlan_events ...` (dedup por `source_id` = guid)
   - Status bar mostra: "DOTLAN: OK 14:32 | 3 eventos hoje"

---

## 9. Interface do Usuário — Layout Principal

```
┌────────────────────────────────────────────────────────────────────┐
│ EVE Intel — JZV-F4 (0–5 jumps)                    [⚙ Config] [⛶]  │
├──────────────────────┬─────────────────────────────────────────────┤
│                      │                                             │
│      MAPA            │  FEED DE EVENTOS (cronológico, UTC)         │
│  (QGraphicsView)     │  ┌──────────────────────────────────────┐  │
│                      │  │ 14:32:15  JZV-F4   +3 neuts  [Psykolic]│  │
│  [Zoom: 100%]        │  │ 14:28:07  7RM-N0   clear?   [Dari]    │  │
│  [Proximidade ▼]     │  │ 14:25:43  JZV-F4   1 hostile [Killer] │  │
│                      │  │ ...                                  │  │
│                      │  └──────────────────────────────────────┘  │
├──────────────────────┼─────────────────────────────────────────────┤
│   DETALHE DO SISTEMA                                             │
│   JZV-F4 (The Forge)  |  Jumps: 0  |  Sec: 0.9  |  Last: 14:32  │
│   ────────────────────────────────────────────────────────────── │
│   Reports:                                                        │
│   • 14:32:15  +3 neuts  (Psykolic, Intel-Channel)  [origem log]  │
│   • 14:25:43  1 hostile (Killer, Intel-Channel)                  │
│   Kills (última hora):                                            │
│   • 14:10:22  Killmail #123456  (Drake, 2 attackers)  [zkill]    │
│   ────────────────────────────────────────────────────────────── │
├────────────────────────────────────────────────────────────────────┤
│ Status:  Logs: 7/7 OK  |  zKill: OK 14:35  |  DOTLAN: OK 14:30  │
└────────────────────────────────────────────────────────────────────┘
```

### 9.1 ConfigDialog (abas)
- **Geral**: Home system (combo search), Min/Max jumps (spins), Sound file (picker + test)
- **Canais**: Tree `Account → Channel` com checkboxes; botão "Escanear pasta de logs"
- **Mapa**: Modo padrão (Proximidade/Região), Reduced motion (checkbox), Tema (Dark/Light)
- **Avançado**: Vocabulário (editor YAML), Idade máxima de expiração (min), Log level

---

## 10. Plano de Entregas (Fases)

| Fase | Entregável | Critério de Aceite (resumido) | Estimativa |
|------|------------|------------------------------|------------|
| **0** | Setup: repo, venv, CI, linting, `pyproject.toml` | `python -m eve_intel` abre janela vazia | 0.5 dia |
| **1A** | SDE import + grafo + BFS distances | Distância JZV-F4: home=0, 5º jump incluído, 6º fora; recalc on home change | 1.5 dias |
| **1B** | Mapa QGraphicsView (nodes, edges, zoom, pan, home star, pulse) | Clique abre detalhe; pulse visível; reduced motion funciona | 2 dias |
| **2A** | Log discovery + watcher (encoding, session, truncation) | 7 arquivos simulados → offsets persistidos; reinício retoma corretamente | 2 dias |
| **2B** | Parser + classificador + vocabulário | "JZV-F4 +3 neuts" → sighting; "JZV-F4 clr" → clear; ambíguo suprimido | 2 dias |
| **2C** | Pipeline completo: identify → interpret → persist → alert + dedup cross-client | 7 logs mesma linha → 1 evento, 7 obs, 1 som; clear encerra destaque | 2 dias |
| **2D** | Feed widget + detail widget + status bar | Cronológico UTC; clique no feed seleciona no mapa; status por fonte | 1.5 dias |
| **3A** | zKillboard R2Z2 client + cursor persistente | Kill conferida com página origem; reprocessa sem dup; gap detection | 2 dias |
| **3B** | DOTLAN link + RSS validação | Abre sistema correto; item real validado; dedup por guid | 1 dia |
| **4** | ConfigDialog completo + prefs persistentes | Todas prefs editáveis; first-run cria defaults; som testável | 1 dia |
| **5** | Piloto / Performance + ajustes finos | 7 clientes reais: CPU/RAM/frame-time medidos; ≥95% <2s latency | 2-3 dias |
| **Total** | **MVP completo** | | **~17-19 dias** |

---

## 11. Testes e Qualidade

### 11.1 Testes Unitários (pytest)
- `test_parser.py`: cases para cada tipo de report + edge cases (parcial, ambíguo, direção)
- `test_graph.py`: BFS distances conhecidos (JZV-F4 → vizinhos), disconnected systems
- `test_dedup.py`: 7 arquivos mesmo report → 1 evento; autores diferentes → eventos separados
- `test_zkill.py`: mock HTTP sequence.json + numbered files; cursor persist; 404 backoff
- `test_vocab.py`: resolução de abreviações, fallback ambiguous

### 11.2 Testes de Integração
- `test_pipeline.py`: LogWatcher → Parser → Processor → DB → Signal → GUI (headless via `QApplication`)
- `test_restart.py`: write partial line → kill process → restart → complete line → processed once

### 11.3 Testes Manuais (Checklist Piloto)
- [ ] 7 clientes, mesma linha → 1 som
- [ ] Confirmação de outro autor preserva evento
- [ ] Pergunta + clear → estado correto
- [ ] Kill atrasada após clear → inserida no horário combate
- [ ] Faixa 3-5: limites inclusivos; home fora da faixa mas visível
- [ ] Ambiguidade → suprime som, mantém evidência
- [ ] Expiração visual → "sem intel recente"; clear explícito identificável

---

## 12. Riscos e Mitigações

| Risco | Prob. | Impacto | Mitigação |
|-------|-------|---------|-----------|
| Encoding logs variável (UTF-16 LE vs UTF-8 vs cp1252) | Alta | Médio | Detecção robusta + fallback; log de arquivos problemáticos |
| Vocabulário incompleto → muitos ambíguos | Alta | Médio | Editor YAML na UI; logging de tokens não resolvidos para revisão |
| zKill R2Z2 gap recovery complexo | Média | Alto | Implementar gap_detected flag; suprimir sons de recuperação; testar com feed histórico |
| Performance mapa com região inteira (>1000 nós) | Média | Médio | Viewport culling, cache mode, nível de detalhe por zoom; medir no piloto |
| Chatlog rotation/truncation em combate | Baixa | Alto | Watchdog + polling fallback; offset confirmado só após parse completo |
| Mudança SDE (nova região/gates) | Baixa | Médio | Versionamento `sde_version` em tabelas; botão "Reimportar SDE" na config |

---

## 13. Próximos Passos Imediatos

1. **Criar repositório** com estrutura de pastas acima
2. **`pyproject.toml`**: deps `PySide6`, `watchdog`, `httpx`, `pyyaml`, `pytest`, `pytest-qt`
3. **Esqueleto**: `app.py` + `config/prefs.py` + `db/connection.py` + `db/schema.sql`
4. **SDE importer** (fase 1A) — permite validar grafo e distâncias antes do mapa
5. **Log watcher** (fase 2A) — base para todo pipeline de intel

---

## 14. Referências Técnicas

- **CCP SDE**: https://developers.eveonline.com/docs/guides/map-data/
- **Route Calculation**: https://developers.eveonline.com/docs/guides/route-calculation/
- **zKillboard API/R2Z2**: https://zkillboard.com/api/docs/ + https://zkillboard.com/information/delayed/
- **DOTLAN JZV-F4**: https://evemaps.dotlan.net/system/JZV-F4
- **DOTLAN Feed**: https://evemaps.dotlan.net/feed/JZV-F4
- **PySide6 QGraphicsView**: https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QGraphicsView.html

---

*Documento gerado em 2026-12-03 para implementação do Painel Pessoal de Intel EVE Online.*