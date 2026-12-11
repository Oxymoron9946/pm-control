"""Verlaufsdiagramm mit Mehrfachauswahl der Größen und drei Achsmodi.

- eine Achse: alle gewählten Kurven in einem Plot (wie „Select Display“ im Skript);
- je Einheit: ein Teilplot je Einheit untereinander, nur der unterste mit Zeitbeschriftung;
- normiert: jede Kurve auf 0–100 % ihres Bereichs im sichtbaren Fenster, Bereich in der Legende.
Farbe und Linienart je Größe sind fest (Reihenfolge der Größenliste). Marken als senkrechte Linien.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from partikel.gui import texte as T
from partikel.gui import theme
from partikel.gui.zeitachse import Zeitsteuerung, zeit_plot
from partikel.lauf import Marke

Groesse = tuple[str, str, str]  # (Name, Text, Einheit)


def beschriftung(text: str, einheit: str) -> str:
    return f"{text} [{einheit}]" if einheit else text


def stift(index: int) -> Any:
    return pg.mkPen(
        theme.KURVEN[index % len(theme.KURVEN)],
        width=2,
        style=theme.LINIEN[(index // len(theme.KURVEN)) % len(theme.LINIEN)],
    )


def blase(text: str, farbe: str) -> list[Any]:
    """Sprechblase (Text mit Rahmen) und Pfeil auf den Punkt; beide noch ohne Position."""
    t = pg.TextItem(
        text,
        color=theme.TEXT,
        anchor=(0, 1),
        border=pg.mkPen(farbe, width=1.5),
        fill=pg.mkBrush(theme.BLASE_FUELLUNG),
    )
    pfeil = pg.ArrowItem(
        angle=-45, tipAngle=40, headLen=12, tailLen=0, pen=pg.mkPen(farbe), brush=farbe
    )
    return [t, pfeil]


def blase_setzen(teile: list[Any], x: float, y: float) -> None:
    t, pfeil = teile
    pfeil.setPos(x, y)
    t.setPos(x, y)


def marken_zeichnen(
    plot: pg.PlotItem, marken: Sequence[Marke], vorhanden: dict[Any, Any], schluessel: str = ""
) -> None:
    """Marken als InfiniteLine in `plot`; `vorhanden` merkt Marke → Liste der Grafikelemente.

    Jede Linie trägt Farbe und Linienart ihrer Art (`theme.MARKEN_STIL`), aber keinen Text: Feste
    Beschriftungen überschnitten sich bei nahen Marken (Nutzer 2026-12-11). Den Text zeigt
    `gui.marken_tipp.MarkenTipp` beim Überfahren. Eine platzierte Marke (`diagramm` = `schluessel`
    dieses Plots, mit `y`) bekommt hier zusätzlich die Sprechblase an (Zeit, y). Marken, die nicht mehr
    in `marken` stehen (Speicher begrenzt oder Art ausgeblendet), werden entfernt. Schlüssel ist die
    Marke selbst (unveränderlich).
    """
    aktuell = set(marken)
    for alt in [k for k in vorhanden if k not in aktuell]:
        for item in vorhanden.pop(alt):
            plot.removeItem(item)
    for m in marken:
        if m in vorhanden:
            continue
        farbe, art = theme.MARKEN_STIL.get(m.art, (theme.MARKE, theme.LINIEN[1]))
        mit_blase = bool(schluessel) and m.diagramm == schluessel and m.y is not None
        linie = pg.InfiniteLine(
            pos=m.zeit,
            angle=90,
            pen=pg.mkPen(
                farbe, width=1.5 if m.art in ("bediener", "lauf", "fehler") else 1, style=art
            ),
        )
        plot.addItem(linie, ignoreBounds=True)
        teile = [linie]
        if mit_blase:
            b = blase(m.text, farbe)
            assert m.y is not None
            blase_setzen(b, m.zeit, m.y)
            for item in b:
                plot.addItem(item, ignoreBounds=True)
            teile += b
        vorhanden[m] = teile


class GroessenDiagramm(QWidget):
    """Mehrfachauswahl + Achsmodus; `zeichnen(t, spalte)` holt die Daten über Rückrufe."""

    auswahl_geaendert = Signal()

    def __init__(
        self,
        groessen: Sequence[Groesse],
        zeitsteuerung: Zeitsteuerung,
        gewaehlt: Sequence[str],
        modus: str = "eine",
    ) -> None:
        super().__init__()
        self.groessen = list(groessen)
        self._index = {g[0]: i for i, g in enumerate(self.groessen)}
        self.zeit = zeitsteuerung
        self.modus = modus
        self.plots: dict[str, pg.PlotItem] = {}  # Schlüssel: "" (eine/normiert) oder Einheit
        self.kurven: dict[str, Any] = {}
        self._marken_linien: dict[str, dict[Any, Any]] = {}
        self._entprellen = QTimer(self)
        self._entprellen.setSingleShot(True)
        self._entprellen.setInterval(150)
        self._entprellen.timeout.connect(self.zeichnen)
        self._marken: Sequence[Marke] = ()

        self.auswahl = QToolButton()
        self.auswahl.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menue = QMenu(self.auswahl)
        self.aktionen: dict[str, QAction] = {}
        for name, text, einheit in self.groessen:
            a = QAction(beschriftung(text, einheit), menue)
            a.setCheckable(True)
            a.setChecked(name in gewaehlt)
            a.toggled.connect(self._neu_aufbauen)
            menue.addAction(a)
            self.aktionen[name] = a
        menue.addSeparator()
        menue.addAction(T.ALLE_ABWAEHLEN, self.alle_abwaehlen)
        self.auswahl.setMenu(menue)

        self.achsen = QComboBox()
        for schl, text in T.ACHSEN_WAHL:
            self.achsen.addItem(text, schl)
        self.achsen.setCurrentIndex(max(0, self.achsen.findData(modus)))
        self.achsen.currentIndexChanged.connect(self._modus_gewaehlt)

        self.flaeche = pg.GraphicsLayoutWidget()
        self.flaeche.setBackground(theme.HINTERGRUND)

        kopf = QHBoxLayout()
        kopf.addWidget(QLabel(T.VERLAUF))
        kopf.addWidget(self.auswahl)
        kopf.addWidget(QLabel(T.ACHSEN))
        kopf.addWidget(self.achsen)
        kopf.addStretch()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(kopf)
        lay.addWidget(self.flaeche, 1)

        self._daten: Callable[[], tuple[np.ndarray, Callable[[str], np.ndarray]]] | None = None
        self._neu_aufbauen()

    def gewaehlt(self) -> list[str]:
        return [n for n, a in self.aktionen.items() if a.isChecked()]

    def schluessel(self, teil: str) -> str:
        """Schlüssel eines Teilplots für platzierte Marken: pumpe.eine, pumpe.normiert, pumpe.<Einheit>."""
        return f"pumpe.{teil or self.modus}"

    def alle_abwaehlen(self) -> None:
        for a in self.aktionen.values():
            a.blockSignals(True)
            a.setChecked(False)
            a.blockSignals(False)
        self._neu_aufbauen()

    def daten_quelle(
        self, quelle: Callable[[], tuple[np.ndarray, Callable[[str], np.ndarray]]]
    ) -> None:
        """Rückruf liefert (Zeiten, spalte(name)) aus dem Verlaufsspeicher."""
        self._daten = quelle
        self.zeichnen()

    def _modus_gewaehlt(self) -> None:
        self.modus = str(self.achsen.currentData())
        self._neu_aufbauen()

    def _neu_aufbauen(self) -> None:
        """Teilplots und Kurven nach Auswahl und Modus neu anlegen."""
        for p in self.plots.values():
            self.zeit.abmelden(p)
        self.flaeche.clear()
        self.plots.clear()
        self.kurven.clear()
        self._marken_linien.clear()
        gewaehlt = [g for g in self.groessen if g[0] in self.gewaehlt()]
        if self.modus == "je_einheit":
            einheiten: list[str] = []
            for _n, _t, e in gewaehlt:
                if e not in einheiten:
                    einheiten.append(e)
            gruppen = {e: [g for g in gewaehlt if g[2] == e] for e in einheiten}
        else:
            gruppen = {"": gewaehlt}
        for zeile, (schl, gruppe) in enumerate(gruppen.items()):
            if self.modus == "normiert":
                achse = T.NORMIERT
            elif len(gruppe) == 1:
                achse = beschriftung(gruppe[0][1], gruppe[0][2])
            elif self.modus == "je_einheit":
                achse = f"[{schl}]" if schl else ""
            else:
                einh = {g[2] for g in gruppe}
                achse = (
                    f"[{einh.pop()}]" if len(einh) == 1 else (T.EINHEITEN_LEGENDE if gruppe else "")
                )
            plot, zeitachse = zeit_plot("", achse)
            if zeile < len(gruppen) - 1:
                plot.setLabel("bottom", "")
            self.flaeche.addItem(plot, row=zeile, col=0)
            self.zeit.registrieren(plot, zeitachse, self.schluessel(schl))
            plot.sigXRangeChanged.connect(self._bereich_geaendert)
            self.plots[schl] = plot
            self._marken_linien[schl] = {}
            for name, text, einheit in gruppe:
                self.kurven[name] = plot.plot(
                    name=beschriftung(text, einheit), pen=stift(self._index[name])
                )
        self.auswahl.setText(f"{T.GROESSEN_WAEHLEN} ({len(gewaehlt)})")
        self.zeichnen()
        self.marken(self._marken)
        self.auswahl_geaendert.emit()

    def _bereich_geaendert(self) -> None:
        """Im Modus normiert hängt die Skalierung vom sichtbaren Bereich ab (entprellt, 150 ms)."""
        if self.modus == "normiert":
            self._entprellen.start()

    def zeichnen(self) -> None:
        if self._daten is None or not self.kurven:
            return
        t, spalte = self._daten()
        for name, kurve in self.kurven.items():
            y = spalte(name)
            if self.modus == "normiert":
                y = self._normieren(name, t, y)
            kurve.setData(t, y, connect="finite")

    def _normieren(self, name: str, t: np.ndarray, y: np.ndarray) -> np.ndarray:
        """0–100 % des Bereichs im sichtbaren Zeitfenster; Bereich in die Legende."""
        plot = self.plots[""]
        x0, x1 = plot.viewRange()[0]
        im_fenster = (t >= x0) if self.zeit.live else (t >= x0) & (t <= x1)  # Live: neueste mit
        sichtbar = y[im_fenster & np.isfinite(y)]
        if sichtbar.size == 0:
            return np.full_like(y, np.nan)
        lo, hi = float(sichtbar.min()), float(sichtbar.max())
        _n, text, einheit = self.groessen[self._index[name]]
        self._legende_setzen(plot, name, f"{text} {lo:.3g}–{hi:.3g} {einheit}".strip())
        if hi - lo < 1e-12:
            return np.where(np.isfinite(y), 50.0, np.nan)
        return (y - lo) / (hi - lo) * 100.0

    def _legende_setzen(self, plot: pg.PlotItem, name: str, text: str) -> None:
        legende = plot.legend
        if legende is None:
            return
        for muster, label in legende.items:
            if muster.item is self.kurven.get(name):
                label.setText(text)

    def marken(self, marken: Sequence[Marke]) -> None:
        self._marken = marken
        for schl, plot in self.plots.items():
            marken_zeichnen(plot, marken, self._marken_linien[schl], self.schluessel(schl))
