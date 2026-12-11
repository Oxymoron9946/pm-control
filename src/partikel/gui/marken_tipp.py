"""Text der Marken nur beim Überfahren: ein Kasten an der Maus listet alle Marken in der Nähe.

Feste Beschriftungen an den Linien überschnitten sich, sobald Marken nah beieinander lagen (z. B.
Lauf-Start, Pumpe an, Stufe 1, TSI an in derselben Sekunde). Wunsch des Nutzers 2026-12-11: Namen nur
beim Darüberfahren zeigen. Ein Kasten je Moment statt eines Texts je Linie kann sich nicht überlappen.

`MarkenTipp` hört auf `sigMouseMoved` der Szenen (Übersicht, Pumpe, PM). Liegen Marken innerhalb von
`NAEHE_PX` Pixeln um die Maus (waagerecht), zeigt ein `pg.TextItem` im Plot unter der Maus Uhrzeit,
Quelle und Text jeder dieser Marken, neueste unten. Rechts im Plot steht der Kasten links der Maus,
damit er nicht abgeschnitten wird. Während eine Marke platziert wird, bleibt er aus.
"""

from __future__ import annotations

import contextlib
import html
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import QObject, QPointF

from partikel.gui import texte as T
from partikel.gui import theme
from partikel.gui.zeitachse import Zeitsteuerung
from partikel.lauf import Marke

NAEHE_PX = 6.0  # halbe Breite des Fangbereichs um die Maus, in Pixeln
HOECHSTENS = 8  # Zeilen im Kasten; mehr als „… und n weitere“


def marken_nahe(marken: Sequence[Marke], x: float, toleranz: float) -> list[Marke]:
    """Marken mit |zeit − x| ≤ toleranz (x und toleranz in s), zeitlich geordnet."""
    return sorted((m for m in marken if abs(m.zeit - x) <= toleranz), key=lambda m: m.zeit)


def tipp_html(marken: Sequence[Marke]) -> str:
    """Zeilen „hh:mm:ss Text“ in der Farbe der Art (HTML für `pg.TextItem`)."""
    zeilen = []
    for m in marken[:HOECHSTENS]:
        farbe = theme.MARKEN_STIL.get(m.art, (theme.MARKE, None))[0]
        zeit = datetime.fromtimestamp(m.zeit).strftime("%H:%M:%S")
        text = html.escape(m.text or m.quelle)
        zeilen.append(
            f'<span style="color:{theme.GEDAEMPFT}">{zeit}</span> '
            f'<span style="color:{farbe}; font-weight:600">■</span> {text}'
        )
    if len(marken) > HOECHSTENS:
        zeilen.append(T.MARKEN_WEITERE.format(n=len(marken) - HOECHSTENS))
    return "<br>".join(zeilen)


class MarkenTipp(QObject):
    """Hover-Kasten für Marken über alle registrierten Plots."""

    def __init__(
        self,
        zeit: Zeitsteuerung,
        marken: Callable[[], Sequence[Marke]],
        aus: Callable[[], bool],
        flaechen: Sequence[Any],
    ) -> None:
        """`marken` liefert die sichtbaren Marken, `aus()` = gerade nichts zeigen (Platzieren);
        `flaechen` sind die GraphicsLayoutWidgets, deren Szenen beobachtet werden."""
        super().__init__()
        self.zeit = zeit
        self._marken = marken
        self._aus = aus
        self.kasten = pg.TextItem(
            "",
            color=theme.TEXT,
            anchor=(0, 0),
            border=pg.mkPen(theme.GEDAEMPFT),
            fill=pg.mkBrush(255, 255, 255, 235),
        )
        self.kasten.setZValue(1000)
        self._plot: pg.PlotItem | None = None
        self.gezeigt: list[Marke] = []
        for f in flaechen:
            f.scene().sigMouseMoved.connect(self.bewegt)

    def _plot_bei(self, szene_pos: QPointF) -> pg.PlotItem | None:
        for _s, plot in self.zeit.plots():
            ansicht = plot.getViewWidget()
            if ansicht is not None and not ansicht.isVisible():
                continue
            if plot.getViewBox().sceneBoundingRect().contains(szene_pos):
                return plot
        return None

    def verbergen(self) -> None:
        if self._plot is not None:
            with contextlib.suppress(RuntimeError):
                self._plot.removeItem(self.kasten)
        self._plot = None
        self.gezeigt = []

    def bewegt(self, szene_pos: QPointF) -> None:
        plot = None if self._aus() else self._plot_bei(szene_pos)
        if plot is None:
            self.verbergen()
            return
        vb = plot.getViewBox()
        p = vb.mapSceneToView(szene_pos)
        px_x = vb.viewPixelSize()[0]  # s je Pixel
        nahe = marken_nahe(self._marken(), p.x(), NAEHE_PX * px_x)
        if not nahe:
            self.verbergen()
            return
        if plot is not self._plot:
            self.verbergen()
            plot.addItem(self.kasten, ignoreBounds=True)
            self._plot = plot
        if nahe != self.gezeigt:
            self.kasten.setHtml(tipp_html(nahe))
            self.gezeigt = nahe
        (x0, x1), _ = vb.viewRange()
        rechts = p.x() > x0 + 0.6 * (x1 - x0)
        self.kasten.setAnchor((1, 0) if rechts else (0, 0))
        versatz = (-8 if rechts else 8) * px_x
        self.kasten.setPos(p.x() + versatz, p.y())
