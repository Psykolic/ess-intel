"""Janela principal: mapa + painel de detalhe + barra de status.

Integra as fases anteriores:
- home/faixa vêm das preferências (fase 0);
- dados do mapa vêm do SDE/distâncias importados (fase 1A);
- sem SDE importado, um placeholder explica o que fazer.
"""

from __future__ import annotations

import sqlite3
from contextlib import suppress
from datetime import timedelta
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from ..config import Preferences
from ..db import open_read_connection
from ..logs.discover import eve_clock_now
from ..map.data import MapData
from ..map.renderer import MODE_PROXIMIDADE, MODE_REGIAO, LayoutNode, MapLayout
from ..sde.reader import SdeReadError
from ..sde.service import (
    HomeNotFound,
    SdeNotImported,
    recompute_distances_for_prefs,
    require_home,
    set_home_by_id,
)
from ..utils.links import dotlan_system_url
from ..utils.logging import get_logger
from ..utils.paths import prefs_path
from .feed_model import (
    dotlan_context,
    feed_rows,
    last_event_id,
    source_statuses,
    systems_to_pulse,
)
from .system_detail import SystemDetailPanel

log = get_logger("ui.main_window")

MODE_LABELS = {
    MODE_PROXIMIDADE: "Proximidade",
    MODE_REGIAO: "Região",
}

LOADING_TEXT = "Calculando o mapa…"
LAYOUT_ERROR_TEXT = "Não foi possível calcular o mapa."


class MainWindow(QMainWindow):
    """Janela unica do aplicativo."""

    live_round = Signal(object)   # LiveRound de cada rodada do pipeline

    def __init__(
        self,
        prefs: Preferences,
        db_path: Path,
        parent=None,
        *,
        live: bool = False,
        live_folder_resolver=None,
        write_bridge_file: bool = True,
        embedded: bool = False,
        now=None,
    ) -> None:
        """`live=True` processa os chatlogs dentro da janela (thread própria).

        Desligado por padrão para testes; `_run_gui` liga. `live_folder_resolver`
        substitui a pasta padrão do cliente EVE (testes nunca tocam a real).
        No app conjunto (F4b), `write_bridge_file=False` lê a ponte em memória e
        `embedded=True` impede que a janela aplique tema no QApplication do app;
        cada rodada ainda sai por `live_round`. `now` injeta o relógio da hora
        EVE (expiração da rota do avistamento) nos testes.
        """
        super().__init__(parent)
        self._prefs = prefs
        self._db_path = Path(db_path)
        self._now = now or eve_clock_now
        self._live = None
        self._live_status = ""
        self._live_round = None
        self._full_sources = ""
        self._unresolved_tokens: list[str] = []
        self._pilot = None   # PilotLog (só com o pipeline ao vivo)
        self._map_data: MapData | None = None
        self._selected_id: int | None = None
        self._mode = prefs.map_mode
        self._layout_loader = None
        self._layout_pending = False   # cálculo da disposição em andamento
        self._map_ready = False        # já existe mapa montado na cena
        self._pending_fit = False
        self._pending_selection: int | None = None
        self._pending_pulses: list[int] = []
        self._write_bridge_file = write_bridge_file
        self._embedded = embedded

        self.setWindowTitle(self._window_title())
        if not embedded:   # embutida na aba do app, cabe na janela de 800 px
            self.setMinimumSize(1100, 680)
        self.resize(1400, 860)

        self._build_widgets()
        self._load_world()
        self._connect_signals()
        if live:
            self._start_live(live_folder_resolver)

    # ------------------------------------------------------------------ #
    # Construcao da UI                                                    #
    # ------------------------------------------------------------------ #

    def _build_widgets(self) -> None:
        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        layout.addLayout(self._build_toolbar())

        self.splitter = QSplitter(Qt.Orientation.Horizontal, central)
        self._build_map_area(self.splitter)
        self.detail = SystemDetailPanel(self.splitter)
        self.detail.setMinimumWidth(280)
        self.detail.setMaximumWidth(360)
        self.splitter.addWidget(self.detail)
        self.splitter.setStretchFactor(0, 1)

        # mapa+detalhe em cima, feed de eventos embaixo (mesma janela)
        self.feed = self._build_feed()
        outer = QSplitter(Qt.Orientation.Vertical, central)
        outer.addWidget(self.splitter)
        outer.addWidget(self.feed)
        outer.setStretchFactor(0, 3)
        outer.setStretchFactor(1, 1)
        layout.addWidget(outer, stretch=1)

        self.setCentralWidget(central)
        self._build_status_bar()

    def _build_toolbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()

        self.mode_combo = QComboBox(self)
        self.mode_combo.addItem(MODE_LABELS[MODE_PROXIMIDADE], MODE_PROXIMIDADE)
        self.mode_combo.addItem(MODE_LABELS[MODE_REGIAO], MODE_REGIAO)
        index = self.mode_combo.findData(self._mode)
        self.mode_combo.setCurrentIndex(max(index, 0))
        bar.addWidget(QLabel("Modo:"))
        bar.addWidget(self.mode_combo)

        self.zoom_in_button = QPushButton("Zoom +", self)
        self.zoom_out_button = QPushButton("Zoom −", self)
        self.fit_button = QPushButton("Ajustar", self)
        for button in (self.zoom_in_button, self.zoom_out_button, self.fit_button):
            bar.addWidget(button)

        self.motion_button = QPushButton(self)
        self.motion_button.setCheckable(True)
        self.motion_button.setChecked(self._prefs.reduced_motion)
        self._refresh_motion_label()
        bar.addWidget(self.motion_button)

        self.config_button = QPushButton("Configurar…", self)
        bar.addWidget(self.config_button)

        bar.addStretch(1)
        self.range_label = QLabel(
            f"alerta {self._prefs.min_jumps}–{self._prefs.max_jumps} jumps"
        )
        bar.addWidget(self.range_label)
        return bar

    def _build_map_area(self, parent: QSplitter) -> None:
        self.map_container = QWidget(parent)
        container_layout = QVBoxLayout(self.map_container)
        container_layout.setContentsMargins(0, 0, 0, 0)

        self.placeholder = QLabel("", self.map_container)
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        container_layout.addWidget(self.placeholder)
        self.placeholder.hide()

        # Falha no cálculo da disposição: mensagem clara + nova tentativa.
        self.retry_button = QPushButton("Tentar de novo", self.map_container)
        self.retry_button.hide()
        self.retry_button.clicked.connect(self._retry_layout)
        container_layout.addWidget(
            self.retry_button, 0, Qt.AlignmentFlag.AlignHCenter
        )

        from .sde_setup import SdeSetupPanel

        self.sde_setup = SdeSetupPanel(self.map_container)
        container_layout.addWidget(self.sde_setup)
        self.sde_setup.hide()
        self.sde_setup.download_requested.connect(self._on_sde_download)
        self.sde_setup.save_home_requested.connect(self._on_sde_save_home)

        from .sde_import_worker import SdeImportController

        self.sde_controller = SdeImportController(self._db_path, parent=self)
        self.sde_controller.progressed.connect(self._on_sde_progress)
        self.sde_controller.finished.connect(self._on_sde_finished)

        self.map_scene = None
        self.map_view = None
        parent.addWidget(self.map_container)

    def _build_feed(self) -> QWidget:
        """Feed de eventos (2D): tabela + seleção sincronizada com o mapa."""
        from .feed_widget import FeedWidget

        feed = FeedWidget(self)
        feed.setMinimumHeight(140)
        return feed

    def _build_status_bar(self) -> None:
        bar = QStatusBar(self)
        self.setStatusBar(bar)
        self.status_hint = QLabel(
            f"home {self._prefs.home_system} · "
            f"alerta {self._prefs.min_jumps}–{self._prefs.max_jumps} jumps"
        )
        # Linha curta do ao vivo (pasta, arquivos e último chat): é o que o
        # rodapé do app conjunto mostra; o texto completo fica no tooltip.
        self.live_status = QLabel("ao vivo: —")
        self.live_status.setObjectName("liveStatus")
        # O texto é elidido para a largura disponível: o rótulo não pode impor
        # a largura do texto anterior como mínimo (1200 -> 800 tem de encolher).
        self.live_status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.live_status.installEventFilter(self)
        self.sde_status = QLabel("SDE: —")
        bar.addWidget(self.status_hint)
        bar.addWidget(self.live_status, 1)
        bar.addPermanentWidget(self.sde_status)

    # ------------------------------------------------------------------ #
    # Mundo (SDE importado?)                                              #
    # ------------------------------------------------------------------ #

    def _load_world(self) -> None:
        try:
            conn = self._connect_db()
            home = require_home(conn, self._prefs)
            from ..db.repositories.systems import load_distances

            # BFS completo só quando necessário (troca de home/SDE)
            if not load_distances(conn, home.system_id):
                recompute_distances_for_prefs(conn, self._prefs)

            self._map_data = MapData.from_db(conn, home.system_id)
            self._selected_home = home
        except SdeNotImported as exc:
            log.info("mapa nao carregado: %s", exc)
            self._map_data = None
            self.sde_status.setText("SDE: não importado")
            self.placeholder.hide()
            self.sde_setup.show_no_sde(self._prefs.home_system)
            return
        except HomeNotFound as exc:
            log.info("home ausente no SDE importado: %s", exc)
            self._map_data = None
            count = self._system_count(conn)
            self.sde_status.setText(
                f"SDE: {count} sistemas" if count else "SDE: —"
            )
            self.placeholder.hide()
            self.sde_setup.show_home_missing(self._prefs.home_system)
            return

        self._build_map()
        self.sde_status.setText(f"SDE: {len(self._map_data.systems)} sistemas")

    def _connect_db(self) -> sqlite3.Connection:
        """Conexão de leitura vitalícia da janela (fechada no closeEvent)."""
        if getattr(self, "_conn", None) is None:
            self._conn = open_read_connection(self._db_path)
        return self._conn

    def _system_count(self, conn: sqlite3.Connection) -> int:
        try:
            return int(conn.execute("SELECT COUNT(*) FROM systems").fetchone()[0])
        except sqlite3.Error:
            return 0

    # ------------------------------------------------------------------ #
    # Primeira execução: baixar o SDE e escolher o home                   #
    # ------------------------------------------------------------------ #

    def _on_sde_download(self) -> None:
        if self.sde_controller.running:
            return
        self.sde_setup.start_download()
        if not self.sde_controller.start():   # janela fechando: nada a fazer
            self.sde_setup.show_no_sde(self._prefs.home_system)

    def _on_sde_progress(self, progress) -> None:
        from .sde_import_worker import PHASE_IMPORT

        if progress.phase == PHASE_IMPORT:
            self.sde_setup.show_importing()
        else:
            self.sde_setup.show_download_progress(
                progress.downloaded, progress.total
            )

    def _on_sde_finished(self, result) -> None:
        if result.cancelled:
            return
        if not result.ok:
            self.sde_setup.show_error(
                result.error or "Não foi possível obter os dados do mapa."
            )
            return

        version = result.version
        systems = getattr(version, "systems", 0)
        if systems:
            self.sde_status.setText(f"SDE: {systems} sistemas")

        home_name = self.sde_setup.home_name()
        missing = (
            f"Os dados do mapa foram baixados ({systems} sistemas), mas o "
            f"sistema home '{home_name}' não existe neles. Corrija o nome e "
            "salve — não é preciso baixar de novo."
        )
        if not self._apply_map_home(home_name, missing_message=missing):
            # O resolvedor do intel ao vivo também precisa enxergar o SDE novo.
            self._reconfigure_live()

    def _on_sde_save_home(self) -> None:
        self._apply_map_home(self.sde_setup.home_name())

    def _apply_map_home(
        self, home_name: str, *, missing_message: str | None = None
    ) -> bool:
        """Valida o home, recalcula distâncias e monta o mapa sem reiniciar."""
        if not home_name:
            self.sde_setup.show_home_missing("", "Informe o nome do sistema home.")
            return False

        from ..db.repositories.systems import find_system

        conn = self._connect_db()
        try:
            target = find_system(conn, home_name)
            if target is None:
                self.sde_setup.show_home_missing(home_name, missing_message)
                return False

            self._prefs.home_system = target.name
            self._save_prefs()
            home_distances = recompute_distances_for_prefs(conn, self._prefs)
            self._map_data = MapData.from_db(conn, home_distances.home.system_id)
            self._selected_home = home_distances.home
        except (SdeNotImported, HomeNotFound, SdeReadError, sqlite3.Error,
                OSError, ValueError) as exc:
            log.warning("mapa nao carregado apos importar o SDE: %s", exc)
            self.sde_setup.show_home_error(
                home_name, f"Não foi possível carregar o mapa: {exc}"
            )
            return False

        self.sde_setup.hide()
        if self.map_scene is None:
            self._build_map()
        else:
            self._apply_layout(fit=True)
        self.sde_status.setText(f"SDE: {len(self._map_data.systems)} sistemas")
        self._refresh_labels()
        self._reconfigure_live()
        self._refresh_feed()
        return True

    def closeEvent(self, event) -> None:
        controller = getattr(self, "sde_controller", None)
        if controller is not None:   # download em voo: cancela, não espera
            controller.close()
        loader = getattr(self, "_layout_loader", None)
        if loader is not None:   # cálculo em voo vira lixo: thread daemon
            loader.close()
            self._layout_loader = None
        self._pending_pulses.clear()
        timer = getattr(self, "_feed_timer", None)
        if timer is not None:
            timer.stop()
        live = getattr(self, "_live", None)
        if live is not None:   # antes da conexão de leitura: a thread escreve no banco
            live.stop()
            self._live = None
        radar = getattr(self, "_radar", None)
        if radar is not None:   # janela sem pai: fecha junto explicitamente
            radar.dismiss()
            radar.close()
            radar.deleteLater()
            self._radar = None
        conn = getattr(self, "_conn", None)
        if conn is not None:
            # encerramento não deve falhar por um close problemático
            with suppress(Exception):
                conn.close()
            self._conn = None
        super().closeEvent(event)

    def _build_map(self) -> None:
        from ..map.scene import MapScene
        from ..map.view import MapView
        from .map_layout_loader import MapLayoutLoader

        self.map_scene = MapScene(self, now=self._now)
        self.map_scene.set_reduced_motion(self._prefs.reduced_motion)
        self.map_scene.set_expiry_minutes(self._prefs.expiry_minutes)
        self.map_view = MapView(self.map_scene, self.map_container)
        self.map_container.layout().addWidget(self.map_view)
        # a cena nasce vazia: o mapa aparece quando a disposição ficar pronta
        self.map_view.hide()
        self.sde_setup.hide()
        self.retry_button.hide()
        self.placeholder.setText(LOADING_TEXT)
        self.placeholder.show()

        self._layout_loader = MapLayoutLoader(
            self._on_layout_ready, parent=self, on_error=self._on_layout_error
        )
        self._apply_layout(fit=True)

    def _apply_layout(self, *, fit: bool = False) -> None:
        """Pede a disposição à thread de trabalho (volta na hora).

        O resultado chega em `_on_layout_ready`; até lá o mapa anterior (ou o
        aviso de carregando, na primeira vez) continua na tela.
        """
        if self._map_data is None or self._layout_loader is None:
            return
        self._layout_pending = True
        if fit:
            self._pending_fit = True
        self._layout_loader.request(
            self._map_data, self._mode, self._prefs.max_jumps
        )

    def _on_layout_error(self, error: Exception) -> None:
        """Cálculo falhou: troca o aviso de carregando por erro e nova tentativa."""
        self._layout_pending = False
        self._map_ready = False
        if self.map_view is not None:
            self.map_view.hide()
        self.placeholder.setText(f"{LAYOUT_ERROR_TEXT}\n{error}")
        self.placeholder.show()
        self.retry_button.show()

    def _retry_layout(self) -> None:
        """Pede o cálculo de novo depois de uma falha."""
        if self._map_data is None or self._layout_loader is None:
            return
        self.retry_button.hide()
        if self.map_view is not None:
            self.map_view.hide()
        self.placeholder.setText(LOADING_TEXT)
        self.placeholder.show()
        self._apply_layout(fit=True)

    def _on_layout_ready(self, data: MapData, layout: MapLayout) -> None:
        """Resultado da thread de trabalho (chamado na thread da interface)."""
        if self.map_scene is None:
            return
        self._layout_pending = False
        self.retry_button.hide()
        self.map_scene.rebuild(data, layout)
        self._map_ready = True
        self.placeholder.hide()
        if self.map_view is not None:
            self.map_view.show()

        if self._pending_selection is not None:
            self.map_scene.select(self._pending_selection)
            self._pending_selection = None
        if self._pending_fit:
            self._pending_fit = False
            if self.map_view is not None:
                self.map_view.fit_to_bounds()
        self._replay_pending_pulses()

        log.debug(
            "layout %s: %d nós, %d arestas, %d sem rota fora do recorte",
            layout.mode,
            len(layout.nodes),
            len(layout.edges),
            layout.excluded_unreachable,
        )

    def _replay_pending_pulses(self) -> None:
        """Avistamentos pedidos durante o cálculo aparecem no mapa novo."""
        pending, self._pending_pulses = self._pending_pulses, []
        scene = self.map_scene
        if scene is None:
            return
        for system_id in pending:
            try:
                scene.pulse(system_id)
            except RuntimeError:
                log.exception("pulso do sistema %s falhou", system_id)

    # ------------------------------------------------------------------ #
    # Sinais                                                             #
    # ------------------------------------------------------------------ #

    def _connect_signals(self) -> None:
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.zoom_in_button.clicked.connect(self._on_zoom_in)
        self.zoom_out_button.clicked.connect(self._on_zoom_out)
        self.fit_button.clicked.connect(self._on_fit)
        self.motion_button.toggled.connect(self._on_motion_toggled)
        self.config_button.clicked.connect(lambda: self.open_config_dialog())
        self.detail.set_home_requested.connect(self._on_set_home)
        self.detail.open_in_dotlan_requested.connect(self._on_open_dotlan)

        if self.map_scene is not None:
            self.map_scene.system_activated.connect(self._on_system_activated)
            self.map_scene.system_hovered.connect(self._on_system_hovered)
        if self.map_view is not None:
            self.map_view.set_home_requested.connect(self._on_set_home)
            self.map_view.open_in_dotlan_requested.connect(self._on_open_dotlan)
            self.map_view.copy_name_requested.connect(self._on_copy_name)

        # feed de eventos (2D): seleção, abertura e atualização periódica
        if getattr(self, "feed", None) is not None:
            self.feed.event_selected.connect(self._on_feed_event_selected)
            self.feed.event_activated.connect(self._on_feed_event_activated)

        self._feed_timer = QTimer(self)
        self._feed_timer.setInterval(1000)
        self._feed_timer.timeout.connect(self._refresh_feed)
        self._feed_timer.start()
        self._last_seen_event = 0  # eventos já no banco nascem silenciosos
        self._last_seen_alert = self._initial_alert_id()  # faixa: só alertas novos
        self._refresh_feed()

    # ------------------------------------------------------------------ #
    # Ações                                                              #
    # ------------------------------------------------------------------ #

    def _on_mode_changed(self, index: int) -> None:
        mode = self.mode_combo.itemData(index)
        if not mode or self.map_view is None:
            return
        self._mode = mode
        self._prefs.map_mode = mode
        self._save_prefs()
        self._apply_layout(fit=True)

    def _on_zoom_in(self) -> None:
        if self.map_view is not None:
            self.map_view.zoom_in()

    def _on_zoom_out(self) -> None:
        if self.map_view is not None:
            self.map_view.zoom_out()

    def _on_fit(self) -> None:
        if self.map_view is None:
            return
        if self._layout_pending:
            self._pending_fit = True   # aplica quando a disposição chegar
        else:
            self.map_view.fit_to_bounds()

    def _on_motion_toggled(self, checked: bool) -> None:
        self._prefs.reduced_motion = checked
        self._save_prefs()
        self._refresh_motion_label()
        if self.map_scene is not None:
            self.map_scene.set_reduced_motion(checked)
        self._sync_radar()

    def _on_system_activated(self, system_id: int) -> None:
        self._selected_id = system_id
        if self.map_scene is not None:
            self.map_scene.select(system_id)
        if not self._map_ready or self._layout_pending:
            self._pending_selection = system_id   # árvore ainda vazia: aplica depois
        self._show_system_detail(system_id)
        self._select_feed_event_for_system(system_id)

    # ------------------------------------------------------------------ #
    # Feed de eventos (2D)                                                #
    # ------------------------------------------------------------------ #

    def _refresh_feed(self) -> None:
        """Recarrega o feed do banco; pulsa só eventos novos desde a última vez.

        Eventos já registrados no banco nascem silenciosos (especificação,
        seção 3, passo 5: "manter silenciosos os eventos já registrados") — daí
        `_last_seen_event` começar em 0 e só subir com o que aparecer depois.
        """
        feed = getattr(self, "feed", None)
        if feed is None:
            return
        try:
            conn = self._connect_db()
            self._pulse_new_events(conn)
            self._sync_sighting_route(conn)
            self._poll_alerts(conn)
            rows = feed_rows(
                conn,
                limit=200,
                now=self._now(),
                expiry_minutes=self._prefs.expiry_minutes,
            )
            feed.set_rows(rows)
            self._refresh_source_status(conn)
        except sqlite3.Error as exc:
            log.warning("feed: falha ao ler o banco (%s)", exc)

    def _pulse_new_events(self, conn: sqlite3.Connection) -> None:
        pulses = systems_to_pulse(conn, self._last_seen_event)
        for system_ids in pulses.values():
            for system_id in system_ids:
                try:
                    self.pulse_system(system_id)
                except RuntimeError:
                    # pulso é só visual: falhar não pode travar o feed nem
                    # repetir os mesmos pulsos a cada segundo
                    log.exception("pulso do sistema %s falhou", system_id)
        last = last_event_id(conn)
        if last > self._last_seen_event:
            self._last_seen_event = last
            if self._selected_id is not None:   # relatos novos no painel aberto
                self._show_system_detail(self._selected_id)

    def _sync_sighting_route(self, conn: sqlite3.Connection) -> None:
        """Rota laranja: sistema do avistamento mais novo ainda vigente.

        Reaproveita o estado do intel (`system_states`, que já aplica validade
        e clear) — nenhum parser novo aqui. Com seleção, a cena mantém a rota
        branca da seleção. Avistamento antigo carregado ao abrir o app não é
        `active` e, portanto, não desenha rota.
        """
        scene = getattr(self, "map_scene", None)
        if scene is None:
            return
        from ..intel.state import system_states_from_db

        try:
            now = self._now()
            # só avistamentos/clears dentro da validade podem manter rota
            since = (
                now - timedelta(minutes=self._prefs.expiry_minutes)
            ).isoformat()
            states = system_states_from_db(
                conn,
                expiry_minutes=self._prefs.expiry_minutes,
                now=now,
                since=since,
            )
        except sqlite3.Error as exc:
            log.warning("rota: falha ao ler o estado dos avistamentos (%s)", exc)
            return

        latest = None
        for state in states.values():
            if not state.active or state.last_sighting_at is None:
                continue
            if latest is None or (
                state.last_sighting_at, -state.system_id
            ) > (latest.last_sighting_at, -latest.system_id):
                latest = state

        if latest is None:
            scene.set_sighting(None)
        else:
            scene.set_sighting(latest.system_id, latest.last_sighting_at)

    # ------------------------------------------------------------------ #
    # Faixa de radar (overlay só em alerta)                               #
    # ------------------------------------------------------------------ #

    def _initial_alert_id(self) -> int:
        from .radar_model import last_alert_id

        try:
            return last_alert_id(self._connect_db())
        except sqlite3.Error as exc:
            log.warning("radar: falha ao ler alertas (%s)", exc)
            return 0

    def _poll_alerts(self, conn: sqlite3.Connection) -> None:
        """Alertas novos desde a última volta acendem a faixa de radar."""
        from .radar_model import new_blips_since

        blips = new_blips_since(conn, self._last_seen_alert)
        if not blips:
            return
        self._last_seen_alert = max(blip.alert_id for blip in blips)
        if self._prefs.overlay_enabled:
            self.radar_strip().show_blips(blips)

    def radar_strip(self):
        """A faixa (criada na primeira vez; janela própria, sem pai)."""
        from .radar_strip import RadarStrip

        if getattr(self, "_radar", None) is None:
            self._radar = RadarStrip(**self._radar_options(self._prefs))
        return self._radar

    def _radar_options(self, prefs: Preferences) -> dict:
        return {
            "home_name": prefs.home_system,
            "min_jumps": prefs.min_jumps,
            "max_jumps": prefs.max_jumps,
            "hide_seconds": prefs.overlay_hide_seconds,
            "opacity": prefs.overlay_opacity,
            "click_through": prefs.overlay_click_through,
            "position": prefs.overlay_position,
            "screen_name": prefs.overlay_screen,
            "reduced_motion": prefs.reduced_motion,
        }

    def preview_radar(self, prefs: Preferences) -> None:
        """Botão “Testar faixa”: mostra um alerta de exemplo com estas prefs."""
        from .radar_strip import sample_blips

        strip = self.radar_strip()
        strip.dismiss()
        strip.configure(**self._radar_options(prefs))
        strip.show_blips(sample_blips())

    def _end_radar_preview(self) -> None:
        """Dialogo fechado: some com o alerta de exemplo e volta às prefs vivas."""
        radar = getattr(self, "_radar", None)
        if radar is not None and radar.frame.blips and all(
            blip.alert_id < 0 for blip in radar.frame.blips
        ):
            radar.dismiss()
        self._sync_radar()

    def _sync_radar(self) -> None:
        radar = getattr(self, "_radar", None)
        if radar is None:
            return
        if not self._prefs.overlay_enabled:
            radar.dismiss()
        radar.configure(**self._radar_options(self._prefs))

    def _refresh_source_status(self, conn: sqlite3.Connection) -> None:
        """Barra de status: linha curta do ao vivo + fontes completas no tooltip."""
        statuses = source_statuses(
            conn, dotlan_auto_import=self._prefs.dotlan_auto_import,
            unresolved_tokens=self._unresolved_tokens,
        )
        parts = [f"{s.name}: {s.detail}" for s in statuses]
        summary = self._pilot.summary() if self._pilot is not None else None
        if summary is not None:
            parts.insert(0, summary.text)
        if self._live_status:
            parts.insert(0, self._live_status)
        full = " · ".join(parts)
        self._full_sources = full
        self.sde_status.setText(full)
        self.sde_status.setToolTip(full)
        self._refresh_live_status(full)

    def _refresh_live_status(self, full_sources: str = "") -> None:
        """Linha curta e legível do ao vivo; o texto completo vai no tooltip."""
        live = getattr(self, "live_status", None)
        if live is None:
            return
        round_ = self._live_round
        if round_ is None:
            short = self._live_status or "ao vivo: —"
            tooltip = short
        else:
            short = self._live_short_text(round_)
            details = [round_.status_text]
            if round_.folder:
                details.append(f"pasta: {round_.folder}")
            if round_.channels:
                details.append("canais: " + ", ".join(round_.channels))
            if round_.file_names:
                details.append("arquivos: " + ", ".join(round_.file_names))
            if round_.last_line_at is not None:
                details.append(f"última linha de chat: {round_.last_line_at:%Y.%m.%d %H:%M:%S} EVE")
            if full_sources:
                details.append(full_sources)
            tooltip = "\n".join(details)
        live.setText(short)
        live.setToolTip(tooltip)

    def _live_short_text(self, round_) -> str:
        """Estado, pasta (elidida), contagem e último chat dentro da largura.

        A pasta aparece também quando não foi encontrada (com a contagem
        zerada); o espaço restante do rótulo define a elipse dela.
        """
        metrics = QFontMetrics(self.live_status.font())
        sep = " · "
        state = round_.short_state_text
        tail = [f"{round_.files} arquivo(s)"]
        if round_.last_line_at is not None:
            tail.append(f"último chat {round_.last_line_at:%H:%M} EVE")
        without_folder = sep.join([state, *tail])
        width = max(1, self.live_status.contentsRect().width())
        if not round_.folder:
            return self._elide_to_width(without_folder, metrics, width)
        budget = (
            width - metrics.horizontalAdvance(without_folder)
            - 2 * metrics.horizontalAdvance(sep)
        )
        folder = metrics.elidedText(
            round_.folder, Qt.TextElideMode.ElideMiddle, max(0, budget)
        )
        if not folder:
            return self._elide_to_width(without_folder, metrics, width)
        return self._elide_to_width(sep.join([state, folder, *tail]), metrics, width)

    @staticmethod
    def _elide_to_width(text: str, metrics: QFontMetrics, width: int) -> str:
        """Garante o texto dentro da largura útil (o resto fica no tooltip)."""
        if width <= 0 or metrics.horizontalAdvance(text) <= width:
            return text
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)

    def eventFilter(self, obj, event) -> bool:
        """Rodapé do ao vivo: reajusta a elipse quando o rótulo muda de largura."""
        if (
            obj is getattr(self, "live_status", None)
            and event.type() == QEvent.Type.Resize
        ):
            self._refresh_live_status(getattr(self, "_full_sources", ""))
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------ #
    # Pipeline ao vivo (chatlogs processados dentro da janela)            #
    # ------------------------------------------------------------------ #

    def _start_live(self, folder_resolver=None) -> None:
        from ..intel.live import LivePipeline
        from ..logs.discover import default_chatlogs_dir
        from .live_worker import LiveController

        resolver = folder_resolver or default_chatlogs_dir
        if self._pilot is None:
            from ..intel.pilot_log import PilotLog
            from ..utils.paths import logs_dir

            try:
                folder = logs_dir(create=True)
            except OSError:
                folder = None
            self._pilot = PilotLog(folder)
        self._live = LiveController(
            lambda: LivePipeline(
                self._db_path, self._prefs, folder_resolver=resolver,
                write_bridge_file=self._write_bridge_file,
            ),
            parent=self,
        )
        self._live.round_done.connect(self.on_live_round)
        self._live_status = "ao vivo: iniciando…"
        self._live.start()

    def on_live_round(self, result) -> None:
        """Rodada do pipeline (thread gráfica): som, feed e faixa na hora."""
        import time

        self._live_round = result
        self._live_status = result.status_text
        self._unresolved_tokens = list(result.unresolved_tokens)
        for _event_id, _plan in result.alerts:   # um alerta por evento novo
            try:
                self._sound_player().play(self._prefs.sound_file)
            except Exception:
                log.exception("falha ao tocar o som de alerta (seguindo sem som)")
        if result.events_new or result.alerts:
            self._refresh_feed()   # não espera o próximo tique de 1 s
        if self._pilot is not None:
            now = time.time()
            if result.timings:   # feed já atualizado: mede append → tela
                self._pilot.record_shown(result.timings, now)
            self._pilot.record_ignored(result.ignored, now)
        self.live_round.emit(result)

    def _reconfigure_live(self) -> None:
        if self._live is not None:
            self._live.reconfigure(self._prefs)

    def _on_feed_event_selected(self, event_id: int) -> None:
        """Feed → mapa/detalhe: seleciona o sistema principal do evento."""
        conn = self._connect_db()
        row = conn.execute(
            "SELECT system_id FROM mentions WHERE event_id = ? AND system_id IS NOT NULL "
            "ORDER BY mention_id LIMIT 1",
            (event_id,),
        ).fetchone()
        if row is None:
            return
        system_id = int(row["system_id"])
        self._selected_id = system_id
        if self.map_scene is not None:
            self.map_scene.select(system_id)
        if not self._map_ready or self._layout_pending:
            self._pending_selection = system_id
        self._show_system_detail(system_id)

    def _on_feed_event_activated(self, event_id: int) -> None:
        """Duplo clique: abre a evidência (arquivo de chatlog observado)."""
        conn = self._connect_db()
        row = conn.execute(
            "SELECT f.path FROM observations o JOIN log_files f ON f.file_id = o.file_id "
            "WHERE o.event_id = ? ORDER BY o.obs_id LIMIT 1",
            (event_id,),
        ).fetchone()
        if row is None:
            self.status_hint.setText("evento sem arquivo observado")
            return
        path = Path(row["path"])
        if not path.exists():
            self.status_hint.setText(f"arquivo não encontrado: {path.name}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        self.status_hint.setText(f"abrindo {path.name}")

    def _select_feed_event_for_system(self, system_id: int) -> None:
        """Mapa → feed: seleciona o evento mais recente que cita o sistema."""
        feed = getattr(self, "feed", None)
        if feed is None:
            return
        conn = self._connect_db()
        row = conn.execute(
            "SELECT m.event_id FROM mentions m "
            "WHERE m.system_id = ? ORDER BY m.event_id DESC LIMIT 1",
            (system_id,),
        ).fetchone()
        if row is not None:
            feed.select_event(int(row["event_id"]))

    def _on_system_hovered(self, system_id: int) -> None:
        node = self._node(system_id)
        if node is None:
            return
        distance = "sem rota" if node.distance is None else f"{node.distance}j"
        self.status_hint.setText(f"{node.name} · {distance} do home {self._prefs.home_system}")

    def _on_set_home(self, system_id: int) -> None:
        node = self._node(system_id)
        if node is None:
            return
        try:
            conn = self._connect_db()
            set_home_by_id(conn, self._prefs, system_id)
        except SdeReadError as exc:
            self.statusBar().showMessage(str(exc), 5000)
            return

        self._save_prefs()
        self._refresh_labels()
        self._sync_radar()
        self._reconfigure_live()
        if self._reload_world_for_home(conn):
            self._show_system_detail(system_id)
        self.statusBar().showMessage(f"home alterado para {self._prefs.home_system}", 4000)

    def _reload_world_for_home(self, conn: sqlite3.Connection) -> bool:
        """Recarrega o mapa com o home das prefs (distâncias novas)."""
        try:
            home_distances = recompute_distances_for_prefs(conn, self._prefs)
            self._map_data = MapData.from_db(conn, home_distances.home.system_id)
            self._selected_home = home_distances.home
        except (SdeNotImported, HomeNotFound):
            return False
        if self.map_view is None:
            return False
        self._apply_layout(fit=True)
        return True

    def _refresh_labels(self) -> None:
        """Título, barra de status e faixa a partir das prefs atuais."""
        self.setWindowTitle(self._window_title())
        self.status_hint.setText(
            f"home {self._prefs.home_system} · alerta "
            f"{self._prefs.min_jumps}–{self._prefs.max_jumps} jumps"
        )
        self.range_label.setText(
            f"alerta {self._prefs.min_jumps}–{self._prefs.max_jumps} jumps"
        )

    # ------------------------------------------------------------------ #
    # Configuração (fase 4)                                               #
    # ------------------------------------------------------------------ #

    def _sound_player(self):
        if getattr(self, "_player", None) is None:
            from ..audio import NullSoundPlayer

            try:
                from ..audio.player import QtSoundPlayer

                self._player = QtSoundPlayer()
            except Exception as exc:  # sem QtMultimedia: teste de som mudo
                log.warning("som indisponível na janela: %s", exc)
                self._player = NullSoundPlayer()
        return self._player

    def open_config_dialog(self, *, exec_dialog: bool = True):
        """Abre a configuração; com OK aplica (ordem segura) e atualiza a janela.

        `exec_dialog=False` devolve o diálogo sem abrir (testes).
        """
        from ..intel.vocabulary import Vocabulary
        from ..logs.discover import default_chatlogs_dir
        from ..utils.paths import vocabulary_path
        from .config_dialog import ConfigDialog
        from .config_model import draft_from, validate_draft

        conn = self._connect_db()
        vocabulary = Vocabulary.load_or_seed(vocabulary_path(), seed=self._prefs.vocabulary)
        names = [row[0] for row in conn.execute("SELECT name FROM systems")]
        default_folder = default_chatlogs_dir()
        dialog = ConfigDialog(
            draft_from(self._prefs, vocabulary),
            system_names=names,
            default_log_folder=str(default_folder) if default_folder else None,
            validator=lambda draft: validate_draft(conn, draft),
            player=self._sound_player(),
            radar_preview=self.preview_radar,
            parent=self,
        )
        # “Testar faixa” usa o rascunho; ao fechar (OK ou Cancelar) volta às prefs vivas
        dialog.finished.connect(lambda _code: self._end_radar_preview())
        if not exec_dialog:
            return dialog
        if dialog.exec() == ConfigDialog.DialogCode.Accepted:
            self.apply_config(dialog.draft())
        return dialog

    def apply_config(self, draft) -> bool:
        from ..utils.paths import vocabulary_path
        from .config_model import ConfigError, apply_draft

        conn = self._connect_db()
        try:
            result = apply_draft(
                conn, self._prefs, draft,
                prefs_file=prefs_path(create=True), vocabulary_file=vocabulary_path(create=True),
            )
        except (ConfigError, SdeReadError, OSError, sqlite3.Error) as exc:
            log.warning("configuração não aplicada: %s", exc)
            self.statusBar().showMessage(f"configuração não aplicada: {exc}", 8000)
            return False

        self._prefs = result.prefs
        self._refresh_labels()

        self.motion_button.blockSignals(True)
        self.motion_button.setChecked(self._prefs.reduced_motion)
        self.motion_button.blockSignals(False)
        self._refresh_motion_label()
        if self.map_scene is not None:
            self.map_scene.set_reduced_motion(self._prefs.reduced_motion)
            self.map_scene.set_expiry_minutes(self._prefs.expiry_minutes)
        self._sync_radar()
        self._reconfigure_live()
        if "theme" in result.changed_fields and not self._embedded:
            # No app conjunto o tema é do ESS-Intel: a janela embutida nunca
            # toca no QApplication (F4b).
            from .theme import apply_theme

            apply_theme(QApplication.instance(), self._prefs.theme)

        # recorte de proximidade depende de max_jumps; faixa sonora do detalhe
        # depende de min/max: refaz o layout se modo ou faixa mudaram
        relayout = self._prefs.map_mode != self._mode or bool(
            {"min_jumps", "max_jumps"} & set(result.changed_fields)
        )
        self._mode = self._prefs.map_mode
        self.mode_combo.blockSignals(True)
        self.mode_combo.setCurrentIndex(max(self.mode_combo.findData(self._mode), 0))
        self.mode_combo.blockSignals(False)

        if result.home_changed:
            self._reload_world_for_home(conn)
        elif relayout and self.map_view is not None:
            self._apply_layout(fit=True)
        if self._selected_id is not None:
            self._show_system_detail(self._selected_id)
        self._refresh_feed()
        self.statusBar().showMessage("configuração salva", 4000)
        return True

    def _on_open_dotlan(self, system_id: int) -> None:
        node = self._node(system_id)
        if node is None:
            return
        QDesktopServices.openUrl(dotlan_system_url(node.name))

    def _on_copy_name(self, system_id: int) -> None:
        node = self._node(system_id)
        if node is None:
            return
        QApplication.clipboard().setText(node.name)
        self.statusBar().showMessage(f"{node.name} copiado", 3000)

    # ------------------------------------------------------------------ #
    # Utilidades                                                          #
    # ------------------------------------------------------------------ #

    def _node(self, system_id: int) -> LayoutNode | None:
        if self._map_data is None:
            return None
        return self._map_data.systems.get(system_id)

    def pulse_system(self, system_id: int) -> bool:
        """Pulso curto no nó do sistema (novo avistamento).

        Chamado pelo pipeline de intel (2C) por cada sistema citado de um
        evento novo; `MapScene.pulse` devolve False quando o nó não está no
        recorte atual (proximidade/região) — destaque só no que é visível.
        """
        scene = getattr(self, "map_scene", None)
        if scene is None:
            return False
        if self._layout_pending or not self._map_ready:
            # avistamento durante o cálculo: não se perde, pulsa ao montar
            if system_id not in self._pending_pulses:
                self._pending_pulses.append(system_id)
            return True
        return bool(scene.pulse(system_id))

    def _show_system_detail(self, system_id: int) -> None:
        node = self._node(system_id)
        if node is None:
            return
        self.detail.show_system(
            node,
            home_name=self._prefs.home_system,
            sound_range=(self._prefs.min_jumps, self._prefs.max_jumps),
        )
        from .feed_model import system_kills, system_reports

        reports, kills, rows = [], [], []
        try:
            conn = self._connect_db()
            reports = system_reports(conn, system_id)
            kills = system_kills(conn, system_id)
            rows = dotlan_context(conn, system_id, node.region_id)
        except sqlite3.Error as exc:
            log.warning("detalhe: falha ao ler o banco (%s)", exc)
        self.detail.show_reports(reports)
        self.detail.show_kills(kills)
        self.detail.show_dotlan(rows)

    def _save_prefs(self) -> None:
        try:
            self._prefs.save(prefs_path())
        except Exception as exc:  # gravação de prefs nunca deve derrubar a GUI
            log.warning("nao foi possivel salvar prefs: %s", exc)

    def _refresh_motion_label(self) -> None:
        self.motion_button.setText(
            "Animações reduzidas" if self._prefs.reduced_motion else "Reduzir animações"
        )

    def _window_title(self) -> str:
        return (
            f"EVE Intel — {self._prefs.home_system} "
            f"({self._prefs.min_jumps}–{self._prefs.max_jumps} jumps)"
        )

    # ------------------------------------------------------------------ #
    # API pública                                                         #
    # ------------------------------------------------------------------ #

    @property
    def prefs(self) -> Preferences:
        return self._prefs

    def set_prefs(self, prefs: Preferences) -> None:
        self._prefs = prefs
        self.setWindowTitle(self._window_title())
        self.range_label.setText(f"alerta {prefs.min_jumps}–{prefs.max_jumps} jumps")
        self.status_hint.setText(
            f"home {prefs.home_system} · alerta {prefs.min_jumps}–{prefs.max_jumps} jumps"
        )
        if self.map_scene is not None:
            self.map_scene.set_expiry_minutes(prefs.expiry_minutes)
            self._apply_layout()
