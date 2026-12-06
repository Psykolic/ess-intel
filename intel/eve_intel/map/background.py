"""Fundo do mapa: nebulosa + holograma tático (opção D do dono, 05/12).

O desenho estático (nebulosa, estrelas, hexágonos e vinheta) é gerado uma vez
por tamanho de viewport e *devicePixelRatio* num ``QPixmap`` em cache. O
``paint`` só copia esse pixmap e desenha os anéis/linhas do home, que precisam
seguir o pan e o zoom (raio fixo em pixels de tela). Sementes fixas: a mesma
imagem sai igual em qualquer geração, sem arquivo externo.
"""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)

from . import styles


def _cloud(
    painter: QPainter,
    x: float,
    y: float,
    radius: float,
    rgb: tuple[int, int, int],
    alpha: int,
) -> None:
    gradient = QRadialGradient(QPointF(x, y), radius)
    gradient.setColorAt(0.0, QColor(*rgb, alpha))
    gradient.setColorAt(0.55, QColor(*rgb, alpha // 3))
    gradient.setColorAt(1.0, QColor(*rgb, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(QPointF(x, y), radius, radius)


def _nebula(painter: QPainter, width: float, height: float) -> None:
    rng = random.Random(styles.BACKGROUND_NEBULA_SEED)
    for fx, fy, radius_f, rgb, alpha in styles.BACKGROUND_NEBULA:
        _cloud(painter, fx * width, fy * height, radius_f * width, rgb, alpha)
        for _ in range(styles.BACKGROUND_NEBULA_PUFFS):
            _cloud(
                painter,
                fx * width + rng.gauss(0, radius_f * width * 0.4),
                fy * height + rng.gauss(0, radius_f * width * 0.25),
                rng.uniform(*styles.BACKGROUND_PUFF_RADIUS) * width,
                rgb,
                alpha // 4,
            )


def _stars(painter: QPainter, width: float, height: float) -> None:
    rng = random.Random(styles.BACKGROUND_STAR_SEED)
    painter.setPen(Qt.PenStyle.NoPen)
    for _ in range(styles.BACKGROUND_STAR_COUNT):
        x = rng.uniform(0, width)
        y = rng.uniform(0, height)
        big = rng.random() < styles.BACKGROUND_BIG_STAR_PROBABILITY
        if big:
            radius = rng.uniform(*styles.BACKGROUND_BIG_STAR_RADIUS)
        else:
            radius = rng.uniform(*styles.BACKGROUND_SMALL_STAR_RADIUS)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(
            QColor(
                *rng.choice(styles.BACKGROUND_STAR_COLORS),
                rng.randint(*styles.BACKGROUND_STAR_ALPHA),
            )
        )
        painter.drawEllipse(QPointF(x, y), radius, radius)


def _tactical(painter: QPainter, width: float, height: float) -> None:
    fx, fy, radius_f, rgb, alpha = styles.BACKGROUND_TACTICAL_CLOUD
    _cloud(painter, fx * width, fy * height, radius_f * width, rgb, alpha)

    radius = styles.BACKGROUND_HEX_RADIUS
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(
        QPen(QColor(*styles.COLOR_TACTICAL, styles.BACKGROUND_HEX_ALPHA), 1)
    )
    hexagon = QPolygonF(
        [
            QPointF(
                radius * math.cos(math.radians(30 + 60 * index)),
                radius * math.sin(math.radians(30 + 60 * index)),
            )
            for index in range(6)
        ]
    )
    for row in range(-1, int(height / (1.5 * radius)) + 2):
        for column in range(-1, int(width / (radius * 1.732)) + 2):
            painter.drawPolygon(
                hexagon.translated(
                    column * radius * 1.732 + (row % 2) * radius * 0.866,
                    row * 1.5 * radius,
                )
            )


def _vignette(painter: QPainter, width: float, height: float) -> None:
    gradient = QRadialGradient(
        QPointF(width / 2.0, height / 2.0),
        max(width, height) * styles.BACKGROUND_VIGNETTE_SCALE,
    )
    gradient.setColorAt(styles.BACKGROUND_VIGNETTE_INNER, QColor(0, 0, 0, 0))
    gradient.setColorAt(1.0, QColor(0, 0, 0, styles.BACKGROUND_VIGNETTE_ALPHA))
    painter.fillRect(0, 0, width, height, gradient)


def build_background_pixmap(width: int, height: int, dpr: float = 1.0) -> QPixmap:
    """Gera o fundo estático no tamanho lógico ``width`` × ``height``."""
    width = max(1, int(width))
    height = max(1, int(height))
    dpr = max(1.0, float(dpr))
    pixmap = QPixmap(
        max(1, round(width * dpr)), max(1, round(height * dpr))
    )
    pixmap.setDevicePixelRatio(dpr)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(dpr, dpr)
    painter.fillRect(0, 0, width, height, QColor(*styles.COLOR_BACKGROUND))
    _nebula(painter, width, height)
    _stars(painter, width, height)
    _tactical(painter, width, height)
    _vignette(painter, width, height)
    painter.end()
    return pixmap


def draw_home_rings(painter: QPainter, home: QPointF) -> None:
    """Anéis concêntricos e 8 linhas radiais centrados no home (px de tela)."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for index, radius in enumerate(styles.BACKGROUND_RING_RADII):
        painter.setPen(
            QPen(
                QColor(
                    *styles.COLOR_TACTICAL,
                    styles.BACKGROUND_RING_ALPHA
                    - index * styles.BACKGROUND_RING_ALPHA_STEP,
                ),
                styles.BACKGROUND_RING_WIDTH,
            )
        )
        painter.drawEllipse(home, radius, radius)
    painter.setPen(
        QPen(
            QColor(*styles.COLOR_TACTICAL, styles.BACKGROUND_RAY_ALPHA),
            styles.BACKGROUND_RAY_WIDTH,
        )
    )
    for angle in range(0, 360, 45):
        painter.drawLine(
            home,
            home
            + QPointF(
                styles.BACKGROUND_RAY_LENGTH * math.cos(math.radians(angle)),
                styles.BACKGROUND_RAY_LENGTH * math.sin(math.radians(angle)),
            ),
        )
    painter.restore()


class MapBackground:
    """Cache do fundo por tamanho de viewport e *devicePixelRatio*."""

    def __init__(self) -> None:
        self._pixmap: QPixmap | None = None
        self._key: tuple[int, int, float] | None = None
        self._generation = 0

    @property
    def generation(self) -> int:
        """Quantas vezes o pixmap foi gerado (o cache não regenera em pan/zoom)."""
        return self._generation

    def pixmap_for(self, size: QSize, dpr: float = 1.0) -> QPixmap:
        key = (size.width(), size.height(), round(float(dpr), 3))
        if self._pixmap is None or key != self._key:
            self._pixmap = build_background_pixmap(key[0], key[1], key[2])
            self._key = key
            self._generation += 1
        return self._pixmap

    def paint(
        self,
        painter: QPainter,
        size: QSize,
        dpr: float,
        home: QPointF | None,
    ) -> None:
        painter.drawPixmap(0, 0, self.pixmap_for(size, dpr))
        if home is not None:
            draw_home_rings(painter, home)
