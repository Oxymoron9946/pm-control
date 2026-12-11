"""Reiter Übersicht: Luftstrom mit Sollwert, TSI PM1–PM10 und Grimm PM1–PM10 auf einer Zeitachse."""

from __future__ import annotations

import math

import pyqtgraph as pg
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from partikel.gui import texte as T
from partikel.gui import theme
from partikel.gui.diagramm import marken_zeichnen
from partikel.gui.verlauf import PM_SPALTEN, VerlaufSpeicher
from partikel.gui.zeitachse import Zeitsteuerung, zeit_plot
from partikel.kern import Bild


def _zahl(x: float | None, fmt: str = "{:.1f}") -> str:
    return "–" if x is None or not math.isfinite(x) else fmt.format(x)


class UebersichtReiter(QWidget):
    def __init__(self, speicher: VerlaufSpeicher, zeit: Zeitsteuerung) -> None:
        super().__init__()
        self.speicher = speicher
        self.werte = QLabel("")
        self.werte.setProperty("rolle", "wert")
        self.flaeche = pg.GraphicsLayoutWidget()
        self.flaeche.setBackground(theme.HINTERGRUND)

        self.plots: dict[str, pg.PlotItem] = {}
        self._marken: dict[str, dict[object, object]] = {}
        for zeile, (schl, titel, einheit) in enumerate(
            (
                ("pumpe", T.LUFTSTROM, T.EINHEIT_LUFTSTROM),
                ("tsi", T.TSI, T.EINHEIT_TSI),
                ("grimm", T.GRIMM, T.EINHEIT_GRIMM),
            )
        ):
            plot, achse = zeit_plot(titel, einheit)
            if zeile < 2:
                plot.setLabel("bottom", "")
            self.flaeche.addItem(plot, row=zeile, col=0)
            zeit.registrieren(plot, achse, f"uebersicht.{schl}")
            self.plots[schl] = plot
            self._marken[schl] = {}
        self.luftstrom = self.plots["pumpe"].plot(
            name=T.LUFTSTROM_IST, pen=pg.mkPen(theme.KURVEN[1], width=2)
        )
        self.sollwert = self.plots["pumpe"].plot(
            name=T.SOLLWERT_KURVE, pen=pg.mkPen(theme.SOLLWERT, width=1.5, style=theme.LINIEN[1])
        )
        self.pm_kurven = {
            schl: [
                self.plots[schl].plot(name=n, pen=pg.mkPen(theme.KURVEN[i], width=2))
                for i, n in enumerate(T.PM_KURVEN)
            ]
            for schl in ("tsi", "grimm")
        }

        lay = QVBoxLayout(self)
        lay.addWidget(self.werte)
        lay.addWidget(self.flaeche, 1)

    def zeichnen(self, neu: set[str]) -> None:
        s = self.speicher
        if "pumpe" in neu:
            t = s.pumpe.zeit()
            self.luftstrom.setData(t, s.pumpe.spalte("luftstrom"), connect="finite")
            self.sollwert.setData(t, s.pumpe.spalte("sollwert"), connect="finite")
        for schl in ("tsi", "grimm"):
            if schl in neu:
                ring = getattr(s, schl)
                t = ring.zeit()
                for kurve, spalte in zip(self.pm_kurven[schl], PM_SPALTEN, strict=True):
                    kurve.setData(t, ring.spalte(spalte), connect="finite")
        if "marken" in neu:
            for schl, plot in self.plots.items():
                marken_zeichnen(plot, s.marken, self._marken[schl], f"uebersicht.{schl}")

    def aktualisieren(self, bild: Bild) -> None:
        p = bild.pumpe
        ist = _zahl(p.werte.get("luftstrom") if p.kommunikation_ok else None)
        teile = [T.UEBERSICHT_LUFTSTROM.format(ist=ist, soll=p.sollwert_m3h)]
        for name, punkt in ((T.TSI, bild.tsi.punkt), (T.GRIMM, bild.grimm.punkt)):
            if punkt is not None:
                teile.append(T.UEBERSICHT_PM10.format(geraet=name, wert=_zahl(punkt[4], "{:.3g}")))
        self.werte.setText("   ·   ".join(teile))
