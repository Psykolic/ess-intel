"""F4c: aba Intel na janela principal (janela embutida, tema e atalhos).

Testes offscreen, com ``EVE_INTEL_HOME`` temporário, SDE sintético, chatlog
sintético e resolvedor de pasta injetado — nunca a pasta real do usuário.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime

import pytest
import shiboken6
from PySide6.QtCore import QLockFile, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel
from test_intel_service import (
    _append,
    _header,
    _prepare,
    _wait_live,
    wait_until,
)
from tests.chatlog_factories import build_chatlog

from ess_intel import palette as P
from ess_intel.intel_service import LOCK_FILENAME, IntelService
from ess_intel.main_window import INTEL_SOLUTION, MainWindow


def _collect(hours, name, log, index=None, progress=None):
    return {"hours": hours, "since": None, "now": datetime.now(),
            "members": [], "stats": [], "wallets": {}, "history": False,
            "index": None, "index_info": None}


def _overflowing(window):
    """Widgets visíveis cuja borda direita passa da largura da janela."""
    from PySide6.QtWidgets import QWidget

    out = []
    for widget in window.findChildren(QWidget):
        if not widget.isVisibleTo(window) or widget.width() <= 0:
            continue
        right = widget.mapTo(window, widget.rect().topRight()).x()
        if right >= window.width():
            out.append((type(widget).__name__, widget.objectName(),
                        getattr(widget, "text", lambda: "")(), right))
    return out


@pytest.fixture
def intel(tmp_path, monkeypatch):
    home, logs = _prepare(tmp_path, monkeypatch)
    instance = IntelService(data_dir_resolver=lambda: home,
                            folder_resolver=lambda: logs)
    yield instance, home, logs
    instance.shutdown()


def test_intel_tab_is_enabled_and_embeds_the_service_window(qapp, intel):
    instance, _home, _logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.open()
        assert window.tabs["intel"].isEnabled()
        assert "config" not in window.tabs
        assert window.tab_pages["intel"] is instance.window
        assert window.stack.currentWidget() is window.dashboard

        window.tabs["intel"].click()
        qapp.processEvents()
        assert window.current_tab == "intel"
        assert window.stack.currentWidget() is instance.window
        assert instance.window.parentWidget() is window.stack
        assert P.CYCLE.lower() in window.tabs["intel"].styleSheet().lower()

        window.tabs["dashboard"].click()
        assert window.stack.currentWidget() is window.dashboard
        assert P.CYCLE.lower() in window.tabs["dashboard"].styleSheet().lower()
    finally:
        window.shutdown()


def test_intel_tab_without_intel_shows_reason_and_how_to_resolve(qapp, tmp_path, monkeypatch):
    """Sem intel = trava de outra instância (desde o #65 o app sempre sobe o pipeline)."""
    home, logs = _prepare(tmp_path, monkeypatch)
    lock = QLockFile(str(home / LOCK_FILENAME))
    assert lock.tryLock(0)             # outro ESS-Intel segura a trava
    try:
        instance = IntelService(data_dir_resolver=lambda: home,
                                folder_resolver=lambda: logs)
        try:
            assert not instance.running and instance.window is None
            window = MainWindow(collect=_collect, intel_service=instance,
                                intel_source=instance.source)
            try:
                window.open()
                window.tabs["intel"].click()
                notice = window.tab_pages["intel"]
                assert window.stack.currentWidget() is notice
                text = window.intel_notice.text()
                assert instance.reason in text
                assert INTEL_SOLUTION in text
                assert "reabra o ESS-Intel" in text
            finally:
                window.shutdown()
        finally:
            instance.shutdown()
    finally:
        lock.unlock()


def test_theme_and_close_keep_the_same_window_thread_and_selection(qapp, intel):
    instance, _home, _logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    window.tabs["intel"].click()
    embedded = instance.window
    thread = embedded._live._thread
    embedded._selected_id = 4242
    app_style = qapp.styleSheet()
    try:
        P.apply_theme("escuro")
        window.apply_theme()
        assert instance.window is embedded
        assert window.tab_pages["intel"] is embedded
        assert window.current_tab == "intel"
        assert window.stack.currentWidget() is embedded
        assert embedded._live._thread is thread and thread.isRunning()
        assert embedded._selected_id == 4242
        assert qapp.styleSheet() == app_style
        assert (embedded.palette().color(QPalette.ColorRole.WindowText).name().lower()
                == P.TEXT.lower())

        window.close()
        assert not window.isVisible() and not embedded.isVisible()
        assert thread.isRunning()
        window.open()
        assert instance.window is embedded
        assert window.current_tab == "intel"
        assert window.stack.currentWidget() is embedded
        assert thread.isRunning()

        window.shutdown()
        assert instance.window is embedded       # a janela principal não a destruiu
        assert thread.isRunning()
        assert instance.shutdown() is True
        assert not thread.isRunning()
    finally:
        instance.shutdown()
        window.shutdown()


def test_service_shutdown_before_the_main_window_is_clean(qapp, intel):
    instance, _home, _logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    window.open()
    assert wait_until(qapp, lambda: window.dashboard.last is not None)
    window.tabs["intel"].click()
    embedded = instance.window
    thread = embedded._live._thread
    try:
        assert instance.shutdown() is True
        assert not thread.isRunning()
        assert shiboken6.isValid(embedded)
        window.shutdown()
        qapp.processEvents()
        assert shiboken6.isValid(embedded)   # solta antes de a principal sumir
    finally:
        window.shutdown()
        instance.shutdown()


def test_intel_tab_fits_the_800px_window_in_both_tabs(qapp, intel):
    instance, _home, _logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(800, 560)
        window.open()
        assert wait_until(qapp, lambda: window.dashboard.last is not None)
        window.tabs["intel"].click()
        QTest.qWait(100)
        qapp.processEvents()
        assert window.width() == 800
        assert _overflowing(window) == []
        window.tabs["dashboard"].click()
        window.resize(800, 560)
        qapp.processEvents()
        assert _overflowing(window) == []
    finally:
        window.shutdown()


def test_intel_tab_shows_the_live_status_line_in_800_and_1200(qapp, intel):
    instance, _home, logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(800, 700)
        window.open()
        assert wait_until(qapp, lambda: window.dashboard.last is not None)
        window.tabs["intel"].click()
        # Timestamp fixo: o rodapé tem de mostrar exatamente este HH:MM EVE
        # (e a data/hora completa no tooltip), não só a palavra "chat".
        chat_at = datetime(2026, 11, 26, 18, 42, 7)
        line = (
            f"[ {chat_at:%Y.%m.%d %H:%M:%S} ] Killer > Dois +3 neuts\n"
        ).encode("utf-16-le")
        with open(logs / "NEO Intel_20261126130000.txt", "ab") as handle:
            handle.write(line)
        assert wait_until(
            qapp, lambda: "último chat 18:42 EVE" in instance.window.live_status.text()
        )
        # 1200 -> 800 de volta: o texto longo não pode fixar a largura mínima.
        for width in (800, 1200, 800):
            window.resize(width, 700)
            QTest.qWait(100)
            qapp.processEvents()
            assert window.width() == width             # largura real, não só pedida
            label = instance.window.live_status
            assert label.isVisibleTo(window)
            assert label.width() > 0
            text = label.text()
            assert "ao vivo" in text
            assert "arquivo(s)" in text
            assert "último chat 18:42 EVE" in text
            assert logs.name in text                 # pasta elidida, base legível
            metrics = QFontMetrics(label.font())
            assert metrics.horizontalAdvance(text) <= label.contentsRect().width()
            tooltip = label.toolTip()
            assert instance.window._live_round.folder in tooltip
            assert "chatlogs" in tooltip
            assert "última linha de chat: 2026.11.26 18:42:07 EVE" in tooltip
    finally:
        window.shutdown()


def test_intel_footer_fits_with_a_missing_or_long_folder(qapp, tmp_path, monkeypatch):
    home, _logs = _prepare(tmp_path, monkeypatch)
    long_missing = tmp_path / ("pasta-que-nao-existe-" + "x" * 80) / "Chatlogs"
    instance = IntelService(data_dir_resolver=lambda: home,
                            folder_resolver=lambda: long_missing)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(800, 700)
        window.open()
        assert wait_until(
            qapp, lambda: instance.window is not None
            and instance.window._live_round is not None
        )
        window.tabs["intel"].click()
        # O caminho longo cabe em 1200; voltar a 800 tem de encolher o rótulo,
        # não esconder ele nem manter a largura mínima do texto anterior.
        for width in (800, 1200, 800):
            window.resize(width, 700)
            QTest.qWait(100)
            qapp.processEvents()
            assert window.width() == width             # largura real, não só pedida
            label = instance.window.live_status
            assert label.isVisibleTo(window)
            assert label.width() > 0
            text = label.text()
            assert text.startswith("ao vivo: pasta não encontrada")
            assert "0 arquivo(s)" in text            # contagem zero visível
            assert "Chatlogs" in text                # caminho elidido, fim legível
            metrics = QFontMetrics(label.font())
            assert metrics.horizontalAdvance(text) <= label.contentsRect().width()
            assert f"pasta: {long_missing}" in label.toolTip()
            assert "pasta de chatlogs não encontrada" in label.toolTip()
    finally:
        window.shutdown()
        instance.shutdown()


def test_intel_footer_fits_with_a_long_existing_folder(qapp, tmp_path, monkeypatch):
    home, _logs = _prepare(tmp_path, monkeypatch)
    long_dir = tmp_path / ("chatlogs-" + "y" * 90) / "Chatlogs"
    long_dir.mkdir(parents=True)
    build_chatlog(long_dir / "NEO Intel_20261126130000.txt",
                  header=_header("2026.11.26 13:00:00"), lines=[])
    instance = IntelService(data_dir_resolver=lambda: home,
                            folder_resolver=lambda: long_dir)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(800, 700)
        window.open()
        assert wait_until(
            qapp, lambda: instance.window is not None
            and instance.window._live_round is not None
            and instance.window._live_round.files == 1
        )
        window.tabs["intel"].click()
        # Mesmo caminho longo, agora existente: 1200 -> 800 continua cabendo.
        for width in (800, 1200, 800):
            window.resize(width, 700)
            QTest.qWait(100)
            qapp.processEvents()
            assert window.width() == width             # largura real, não só pedida
            label = instance.window.live_status
            assert label.isVisibleTo(window)
            assert label.width() > 0
            text = label.text()
            assert "1 arquivo(s)" in text
            assert "Chatlogs" in text                # fim do caminho preservado
            metrics = QFontMetrics(label.font())
            assert metrics.horizontalAdvance(text) <= label.contentsRect().width()
            assert str(long_dir) in label.toolTip()
    finally:
        window.shutdown()
        instance.shutdown()


def test_f5_refreshes_only_the_visible_dashboard(qapp, intel):
    instance, _home, _logs = intel
    _wait_live(qapp, instance)
    calls = []

    def collect(hours, name, log, index=None, progress=None):
        calls.append(hours)
        return _collect(hours, name, log, index=index, progress=progress)

    window = MainWindow(collect=collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.open()
        window.activateWindow()
        assert wait_until(qapp, lambda: window.dashboard.last is not None)
        before = len(calls)
        window.tabs["intel"].click()
        QTest.keyClick(window, Qt.Key.Key_F5)
        QTest.qWait(100)
        qapp.processEvents()
        assert len(calls) == before
        window.tabs["dashboard"].click()
        QTest.keyClick(window, Qt.Key.Key_F5)
        assert wait_until(qapp, lambda: len(calls) > before)
    finally:
        window.shutdown()


def test_header_intel_chip_reflects_the_memory_source(qapp, intel):
    instance, _home, logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(1240, 860)
        window.open()
        assert wait_until(qapp, lambda: window.dashboard.last is not None)
        _append(logs / "NEO Intel_20261126130000.txt", "Dois +3 neuts")
        assert wait_until(qapp, lambda: instance.source()[1])
        window.dashboard.refresh()
        assert wait_until(qapp, lambda: "Intel: alerta" in window.chips["intel"].text())
        assert window.chips["intel"].isVisible()
    finally:
        window.shutdown()


# --------------------------------------------------------------------------- #
# Tema escuro: fundos e contraste medidos na imagem renderizada (F4c revisão) #
# --------------------------------------------------------------------------- #

def _rect_in(widget, host) -> QRect:
    """Retângulo do widget em coordenadas da imagem de `host`."""
    return QRect(widget.mapTo(host, QPoint(0, 0)), widget.size())


def _dominant_color(image, rect: QRect, step: int = 4) -> QColor:
    """Cor mais frequente da área: o fundo, já que o texto é minoria."""
    colors: Counter[str] = Counter()
    for y in range(rect.top(), rect.bottom() + 1, step):
        for x in range(rect.left(), rect.right() + 1, step):
            colors[image.pixelColor(x, y).name()] += 1
    return QColor(colors.most_common(1)[0][0])


def _relative_luminance(color: QColor) -> float:
    def channel(value: int) -> float:
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return (0.2126 * channel(color.red()) + 0.7152 * channel(color.green())
            + 0.0722 * channel(color.blue()))


def _contrast(a: QColor, b: QColor) -> float:
    high, low = sorted((_relative_luminance(a), _relative_luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _text_contrast(image, widget, host, background: QColor) -> float:
    """Maior contraste entre um pixel do texto e o fundo dominante."""
    rect = _rect_in(widget, host)
    best = 1.0
    for y in range(rect.top(), rect.bottom() + 1):
        for x in range(rect.left(), rect.right() + 1):
            best = max(best, _contrast(image.pixelColor(x, y), background))
    return best


def _background(image, widget, host) -> QColor:
    return _dominant_color(image, _rect_in(widget, host))


def _max_contrast_in(image, rect: QRect, background: QColor) -> float:
    """Maior contraste de um pixel da área contra o fundo informado."""
    best = 1.0
    for y in range(rect.top(), rect.bottom() + 1):
        for x in range(rect.left(), rect.right() + 1):
            best = max(best, _contrast(image.pixelColor(x, y), background))
    return best


def _has_color_near(image, rect: QRect, color: str, tolerance: int = 24) -> bool:
    """Existe pixel da área próximo da cor (borda de foco, por exemplo)?"""
    target = QColor(color)
    for y in range(rect.top(), rect.bottom() + 1):
        for x in range(rect.left(), rect.right() + 1):
            pixel = image.pixelColor(x, y)
            if (abs(pixel.red() - target.red()) <= tolerance
                    and abs(pixel.green() - target.green()) <= tolerance
                    and abs(pixel.blue() - target.blue()) <= tolerance):
                return True
    return False


def _assert_dark(image, widget, host, what: str) -> QColor:
    color = _background(image, widget, host)
    assert color.value() <= 80, f"{what}: fundo {color.name()} deveria ser escuro"
    return color


def _assert_light(image, widget, host, what: str) -> QColor:
    color = _background(image, widget, host)
    assert color.value() >= 200, f"{what}: fundo {color.name()} deveria ser claro"
    return color


def _first_plain_label(widget) -> QLabel:
    """Primeiro rótulo visível sem cor própria (usa a do tema embutido)."""
    for label in widget.findChildren(QLabel):
        if (label.isVisibleTo(widget) and label.text().strip()
                and not label.styleSheet()):
            return label
    raise AssertionError("diálogo sem rótulo visível para medir o contraste")


def _grab_dialog(qapp, intel_window):
    dialog = intel_window.open_config_dialog(exec_dialog=False)
    dialog.show()
    qapp.processEvents()
    QTest.qWait(100)
    qapp.processEvents()
    return dialog, dialog.grab().toImage()


def _arrow_rows(image, widget, host, *, start: float = 0.0, end: float = 1.0) -> int:
    """Linhas com o glifo da seta nativa na borda direita do controle.

    A moldura e o separador do botão ficam fora da faixa horizontal (14 px
    antes da direita, descontando os 4 px da borda); a seta desenhada pelo Qt
    é o único desenho que cria marcas em linha nessa faixa.
    """
    rect = _rect_in(widget, host)
    background = _dominant_color(image, rect)
    span = rect.height() - 4
    first = rect.top() + 2 + int(span * start)
    last = rect.top() + 2 + int(span * end)
    rows = 0
    for y in range(first, last):
        marks = 0
        for x in range(rect.right() - 14, rect.right() - 4):
            if (abs(_relative_luminance(image.pixelColor(x, y))
                    - _relative_luminance(background)) >= 0.15):
                marks += 1
        if marks >= 2:
            rows += 1
    return rows


def test_config_spin_and_mode_combo_arrows_are_visible_in_both_themes(qapp, intel):
    """F4c revisão 2: as setas dos spinboxes e do combo "Modo" aparecem."""
    instance, _home, _logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(1240, 860)
        window.open()
        assert wait_until(qapp, lambda: window.dashboard.last is not None)
        for theme in ("escuro", "claro"):
            P.apply_theme(theme)
            window.apply_theme()
            QTest.qWait(100)
            qapp.processEvents()
            dialog = instance.window.open_config_dialog(exec_dialog=False)
            dialog.show()
            try:
                dialog.tabs.setCurrentIndex(0)      # Geral: "de 0 até 5 jumps"
                qapp.processEvents()
                QTest.qWait(100)
                qapp.processEvents()
                shot = dialog.grab().toImage()
                spin = dialog.max_spin
                field = _background(shot, spin, dialog)
                if theme == "escuro":
                    assert field.value() <= 80, f"campo do spinbox {field.name()}"
                else:
                    assert field.value() >= 200, f"campo do spinbox {field.name()}"
                assert _arrow_rows(shot, spin, dialog, end=0.45) >= 3   # cima
                assert _arrow_rows(shot, spin, dialog, start=0.55) >= 3  # baixo

                dialog.tabs.setCurrentIndex(2)      # Mapa: combo "Modo inicial"
                qapp.processEvents()
                QTest.qWait(100)
                qapp.processEvents()
                shot = dialog.grab().toImage()
                assert _arrow_rows(shot, dialog.mode_combo, dialog) >= 2
            finally:
                dialog.close()
                qapp.processEvents()
    finally:
        window.shutdown()


def test_config_checkbox_indicator_is_visible_in_both_themes(qapp, intel):
    """Caixa desmarcada, marcada, desabilitada e com foco: pixels != fundo."""
    instance, _home, _logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(1240, 860)
        window.open()
        assert wait_until(qapp, lambda: window.dashboard.last is not None)
        for theme in ("escuro", "claro"):
            P.apply_theme(theme)
            window.apply_theme()
            QTest.qWait(100)
            qapp.processEvents()
            dialog = instance.window.open_config_dialog(exec_dialog=False)
            dialog.show()
            try:
                dialog.tabs.setCurrentIndex(2)      # Mapa: caixas de seleção
                check = dialog.motion_check
                check.setChecked(False)
                for state in ("desmarcado", "marcado", "desabilitado"):
                    check.setEnabled(state != "desabilitado")
                    check.setChecked(state == "marcado")
                    qapp.processEvents()
                    QTest.qWait(50)
                    qapp.processEvents()
                    shot = dialog.grab().toImage()
                    rect = _rect_in(check, dialog)
                    side = min(16, rect.height())
                    indicator = QRect(rect.left() + 1,
                                      rect.top() + max(0, (rect.height() - side) // 2),
                                      side, side)
                    background = _background(shot, dialog, dialog)
                    assert _max_contrast_in(shot, indicator, background) >= 3.0, (
                        theme, state)
                # Foco de teclado: a borda de destaque aparece na caixa.
                check.setEnabled(True)
                check.setChecked(False)
                check.setFocus(Qt.FocusReason.TabFocusReason)
                qapp.processEvents()
                QTest.qWait(50)
                qapp.processEvents()
                shot = dialog.grab().toImage()
                assert _has_color_near(shot, _rect_in(check, dialog), P.SYNC), theme
            finally:
                dialog.close()
                qapp.processEvents()
    finally:
        window.shutdown()


def test_live_alert_never_builds_the_real_sound_player(qapp, intel, no_real_audio):
    """Guarda: som de alerta nos testes é sempre NullSoundPlayer, nunca áudio real."""
    from eve_intel.audio import NullSoundPlayer
    from eve_intel.audio import player as audio_player

    instance, _home, logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(1240, 860)
        window.open()
        assert wait_until(qapp, lambda: window.dashboard.last is not None)
        assert audio_player.QtSoundPlayer is NullSoundPlayer
        _append(logs / "NEO Intel_20261126130000.txt", "Dois +3 neuts")
        assert wait_until(qapp, lambda: instance.source()[1])
        assert wait_until(qapp, lambda: getattr(instance.window, "_player", None) is not None)
        assert type(instance.window._player) is NullSoundPlayer
        assert no_real_audio == []      # nenhum QSoundEffect foi construído
    finally:
        window.shutdown()


def test_dark_theme_paints_intel_containers_and_switches_back(qapp, intel):
    """Escuro: detalhe e Configurar… escuros com texto legível; claro segue claro."""
    instance, _home, _logs = intel
    _wait_live(qapp, instance)
    window = MainWindow(collect=_collect, intel_service=instance,
                        intel_source=instance.source)
    try:
        window.resize(1240, 860)
        window.open()
        assert wait_until(qapp, lambda: window.dashboard.last is not None)
        window.tabs["intel"].click()
        QTest.qWait(100)
        qapp.processEvents()

        # Claro (padrão): fundo claro e texto escuro com contraste.
        detail = instance.window.detail
        light = window.grab().toImage()
        light_bg = _assert_light(light, detail, window, "detalhe (claro)")
        assert _text_contrast(light, detail.title, window, light_bg) >= 4.5

        # Claro → escuro com a janela já aberta (caminho do tema do cronômetro).
        P.apply_theme("escuro")
        window.apply_theme()
        QTest.qWait(100)
        qapp.processEvents()
        assert window.current_tab == "intel"
        assert window.stack.currentWidget() is instance.window
        detail = instance.window.detail
        dark = window.grab().toImage()
        dark_bg = _assert_dark(dark, detail, window, "detalhe (escuro)")
        assert _text_contrast(dark, detail.title, window, dark_bg) >= 4.5

        # Configurar… é criado depois da embutida: herda a folha da janela.
        dialog, shot = _grab_dialog(qapp, instance.window)
        try:
            dialog_bg = _assert_dark(shot, dialog, dialog, "Configurar… (escuro)")
            label = _first_plain_label(dialog)
            assert _text_contrast(shot, label, dialog, dialog_bg) >= 4.5
        finally:
            dialog.close()
            qapp.processEvents()

        # Escuro → claro: a aba e o diálogo voltam ao fundo claro.
        P.apply_theme("claro")
        window.apply_theme()
        QTest.qWait(100)
        qapp.processEvents()
        detail = instance.window.detail
        light_again = window.grab().toImage()
        light_bg = _assert_light(light_again, detail, window, "detalhe (claro de volta)")
        assert _text_contrast(light_again, detail.title, window, light_bg) >= 4.5

        dialog, shot = _grab_dialog(qapp, instance.window)
        try:
            _assert_light(shot, dialog, dialog, "Configurar… (claro)")
        finally:
            dialog.close()
            qapp.processEvents()
    finally:
        window.shutdown()
