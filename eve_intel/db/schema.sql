-- Schema do banco local (SQLite, WAL).
-- Especificacao: EVE_Intel_Documentacao_Final.md secao 4.
-- Idempotente: pode ser reaplicado a qualquer momento (CREATE ... IF NOT EXISTS).

PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

-- Regiões (SDE versionado) ----------------------------------------------------

CREATE TABLE IF NOT EXISTS regions (
    region_id     INTEGER PRIMARY KEY,
    name          TEXT    NOT NULL,
    sde_version   TEXT    NOT NULL
);

-- Sistemas e gates (SDE versionado) ------------------------------------------

CREATE TABLE IF NOT EXISTS systems (
    system_id     INTEGER PRIMARY KEY,
    name          TEXT    NOT NULL,
    region_id     INTEGER NOT NULL REFERENCES regions(region_id),
    x             REAL    NOT NULL,
    y             REAL    NOT NULL,
    security      REAL,
    sde_version   TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_systems_region ON systems(region_id);
CREATE INDEX IF NOT EXISTS idx_systems_name   ON systems(name);

CREATE TABLE IF NOT EXISTS gates (
    from_system   INTEGER NOT NULL REFERENCES systems(system_id),
    to_system     INTEGER NOT NULL REFERENCES systems(system_id),
    sde_version   TEXT    NOT NULL,
    PRIMARY KEY (from_system, to_system, sde_version)
);

-- Arquivos de log monitorados ------------------------------------------------

CREATE TABLE IF NOT EXISTS log_files (
    file_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    path          TEXT    NOT NULL UNIQUE,
    session_id    TEXT    NOT NULL,
    channel       TEXT    NOT NULL,
    observer      TEXT    NOT NULL,
    encoding      TEXT    NOT NULL DEFAULT 'utf-16-le',
    offset        INTEGER NOT NULL DEFAULT 0,
    active        INTEGER NOT NULL DEFAULT 1,
    first_seen    TEXT    NOT NULL,
    last_check    TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_log_files_active ON log_files(active);
CREATE INDEX IF NOT EXISTS idx_log_files_channel ON log_files(channel);

-- Eventos de chat e observacoes ----------------------------------------------

CREATE TABLE IF NOT EXISTS chat_events (
    event_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key      TEXT    NOT NULL UNIQUE,
    channel        TEXT    NOT NULL,
    author         TEXT    NOT NULL,
    eve_time       TEXT    NOT NULL,
    original_text  TEXT    NOT NULL,
    received_at    TEXT    NOT NULL,
    interpretation TEXT
);

CREATE INDEX IF NOT EXISTS idx_chat_events_time   ON chat_events(eve_time);
CREATE INDEX IF NOT EXISTS idx_chat_events_channel ON chat_events(channel);

CREATE TABLE IF NOT EXISTS observations (
    obs_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      INTEGER NOT NULL REFERENCES chat_events(event_id) ON DELETE CASCADE,
    file_id       INTEGER NOT NULL REFERENCES log_files(file_id),
    line_pos      INTEGER NOT NULL,
    UNIQUE (event_id, file_id, line_pos)
);

-- Mencoes / avistamentos ------------------------------------------------------

CREATE TABLE IF NOT EXISTS mentions (
    mention_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id       INTEGER NOT NULL REFERENCES chat_events(event_id) ON DELETE CASCADE,
    snippet        TEXT    NOT NULL,
    system_id      INTEGER REFERENCES systems(system_id),
    ambiguous      INTEGER NOT NULL DEFAULT 0,
    class          TEXT    NOT NULL,
    quantity       INTEGER,
    direction_from INTEGER REFERENCES systems(system_id),
    direction_to   INTEGER REFERENCES systems(system_id),
    occurrence_at  TEXT    NOT NULL,
    UNIQUE (event_id, system_id, class, occurrence_at)
);

CREATE INDEX IF NOT EXISTS idx_mentions_system_time ON mentions(system_id, occurrence_at);
CREATE INDEX IF NOT EXISTS idx_mentions_class       ON mentions(class);

-- Kills (zKillboard R2Z2) ----------------------------------------------------

CREATE TABLE IF NOT EXISTS kills (
    killmail_id    INTEGER PRIMARY KEY,
    system_id      INTEGER NOT NULL REFERENCES systems(system_id),
    ship_type_id   INTEGER,
    victim_char_id INTEGER,
    victim_corp_id INTEGER,
    victim_alli_id INTEGER,
    attackers_json TEXT    NOT NULL,
    combat_at      TEXT    NOT NULL,
    published_at   TEXT,
    received_at    TEXT    NOT NULL,
    source         TEXT    NOT NULL DEFAULT 'zkill_r2z2',
    zkill_url      TEXT
);

CREATE INDEX IF NOT EXISTS idx_kills_system_time ON kills(system_id, combat_at);
CREATE INDEX IF NOT EXISTS idx_kills_received    ON kills(received_at);

CREATE TABLE IF NOT EXISTS zkill_cursor (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    sequence      INTEGER NOT NULL,
    last_success  TEXT    NOT NULL,
    last_attempt  TEXT    NOT NULL,
    gap_detected  INTEGER NOT NULL DEFAULT 0
);

-- Alertas sonoros ------------------------------------------------------------

CREATE TABLE IF NOT EXISTS alerts (
    alert_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      INTEGER NOT NULL REFERENCES chat_events(event_id),
    system_id     INTEGER NOT NULL REFERENCES systems(system_id),
    distance      INTEGER NOT NULL,
    reason        TEXT    NOT NULL,
    emitted_at    TEXT    NOT NULL,
    UNIQUE (event_id, system_id)
);

CREATE INDEX IF NOT EXISTS idx_alerts_time ON alerts(emitted_at);

-- Eventos DOTLAN --------------------------------------------------------------

CREATE TABLE IF NOT EXISTS dotlan_events (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id     TEXT    NOT NULL,
    system_id     INTEGER REFERENCES systems(system_id),
    region_id     INTEGER REFERENCES regions(region_id),
    title         TEXT    NOT NULL,
    link          TEXT    NOT NULL,
    published_at  TEXT    NOT NULL,
    received_at   TEXT    NOT NULL,
    raw_xml       TEXT,
    -- schema 3 (fase 3B); bancos antigos ganham as colunas em db/migrations.py
    category         TEXT,     -- "Sovereignty: Upgrade", "Incursions: Boss", ...
    constellation_id INTEGER,  -- ID do SDE citado no item (sem tabela local)
    association      TEXT,     -- 'sistema' | 'regiao' | 'nenhuma'
    feed_key         TEXT,     -- feed de origem (nome do sistema consultado)
    UNIQUE (source_id)
);

CREATE INDEX IF NOT EXISTS idx_dotlan_system_time ON dotlan_events(system_id, published_at);

-- Estado de cada feed DOTLAN consultado (schema 3) -----------------------------

CREATE TABLE IF NOT EXISTS dotlan_feeds (
    feed_key      TEXT PRIMARY KEY,   -- nome do sistema do feed (ex.: JZV-F4)
    last_attempt  TEXT    NOT NULL,
    last_success  TEXT,               -- NULL = nunca respondeu
    last_error    TEXT,               -- NULL = última tentativa respondeu
    items_seen    INTEGER NOT NULL DEFAULT 0,
    items_linked  INTEGER NOT NULL DEFAULT 0   -- associados a sistema/região
);

-- Preferencias (espelho legivel do prefs.json; a fonte unica e o JSON) ---------

CREATE TABLE IF NOT EXISTS preferences (
    key           TEXT PRIMARY KEY,
    value         TEXT NOT NULL
);

-- Distâncias por stargates a partir de um home (BFS, recalculadas) -------------

CREATE TABLE IF NOT EXISTS distances (
    home_system_id INTEGER NOT NULL,
    system_id      INTEGER NOT NULL REFERENCES systems(system_id) ON DELETE CASCADE,
    distance       INTEGER,  -- NULL = sem rota por gates
    computed_at    TEXT    NOT NULL,
    PRIMARY KEY (home_system_id, system_id)
);

CREATE INDEX IF NOT EXISTS idx_distances_home ON distances(home_system_id);

-- Metadados do schema ----------------------------------------------------------

CREATE TABLE IF NOT EXISTS schema_meta (
    key           TEXT PRIMARY KEY,
    value         TEXT NOT NULL
);

-- Versão do SDE aplicada ao banco ---------------------------------------------

CREATE TABLE IF NOT EXISTS sde_meta (
    key           TEXT PRIMARY KEY,
    value         TEXT NOT NULL
);

INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('schema_version', '2');