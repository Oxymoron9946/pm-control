"""Marke platzieren: Sprechblase folgt der Maus, Klick in ein Diagramm setzt sie (Zeit, Höhe, Plot).

Ablauf (Wunsch des Nutzers 2026-12-11):
1. „Marke setzen“ → `starten(text)`: Live pausiert (danach wie vorher), Fadenkreuz-Zeiger, eine kleine
   Sprechblase mit dem Text (oder „Marke“) hängt an der Maus im Plot darunter.
2. Klick in einen Plot → Zeit x, Höhe y und Schlüssel des Plots (`Zeitsteuerung.plots`). Ohne Text
   öffnet sich an der Stelle ein kleines Eingabefeld (Enter = setzen, Esc = verwerfen).
3. Erneuter Klick auf den Knopf oder Esc → `abbrechen()`.

Der Kern bekommt `MarkenWunsch(text, zeit, diagramm, y)`; gezeichnet wird über `marken_zeichnen`.
"""

from __future__ import annotations

import contextlib
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QLineEdit, QWidget

from partikel.gui import texte as T
from partikel.gui import theme
from partikel.gui.diagramm import blase, blase_setzen
from partikel.gui.zeitachse import Zeitsteuerung
from partikel.kern import Kern, MarkenWunsch


class TextFeld(QLineEdit):
    """Kleines Eingabefeld an der Blase; Enter = fertig, Esc = verwerfen."""

    fertig = Signal(str)
    verworfen = Signal()

    def __init__(self, eltern: QWidget) -> None:
        super().__init__(eltern)
        self.setPlaceholderText(T.MARKE_TEXT_FRAGE)
        self.setMinimumWidth(320)
        self.returnPressed.connect(self._enter)

    def _enter(self) -> None:
        self.fertig.emit(self.text().strip())

    def keyPressEvent(self, ev: Any) -> None:  # Qt-Name
        if ev.key() == Qt.Key.Key_Escape:
            self.verworfen.emit()
            return
        super().keyPressEvent(ev)


class Markierer(QObject):
    """Platzier-Modus für Marken; `aktiv_geaendert` meldet an/aus (für den Knopf)."""

    aktiv_geaendert = Signal(bool)

    def __init__(self, kern: Kern, zeit: Zeitsteuerung, fenster: QWidget) -> None:
        super().__init__(fenster)
        self.kern, self.zeit, self.fenster = kern, zeit, fenster
        self.aktiv = False
        self._text = ""
        self._live_vorher = True
        self._szenen: list[Any] = []
        self._blase: list[Any] | None = None
        self._blase_plot: pg.PlotItem | None = None
        self._ziel: tuple[float, str, float] | None = None  # (Zeit, Schlüssel, y) bis Text da ist
        self._feld: TextFeld | None = None

    # Modus an/aus

    def starten(self, text: str) -> None:
        if self.aktiv:
            return
        self.aktiv = True
        self._text = text.strip()
        self._live_vorher = self.zeit.live
        self.zeit.setze_live(False)  # Ansicht steht still, solange platziert wird
        self._blase = blase(self._text or T.MARKE_BLASE, theme.MARKEN_STIL["bediener"][0])
        self._szenen = []
        for _s, plot in self.zeit.plots():
            szene = plot.scene()
            if szene is not None and szene not in self._szenen:
                self._szenen.append(szene)
                szene.sigMouseMoved.connect(self._bewegt)
                szene.sigMouseClicked.connect(self._geklickt)
                for ansicht in szene.views():
                    ansicht.setCursor(Qt.CursorShape.CrossCursor)
        self.aktiv_geaendert.emit(True)

    def abbrechen(self) -> None:
        if not self.aktiv:
            return
        self.aktiv = False
        for szene in self._szenen:
            try:
                szene.sigMouseMoved.disconnect(self._bewegt)
                szene.sigMouseClicked.disconnect(self._geklickt)
                for ansicht in szene.views():
                    ansicht.unsetCursor()
            except (RuntimeError, TypeError):  # Szene schon abgebaut (Achsmodus gewechselt)
                pass
        self._szenen = []
        self._blase_entfernen()
        if self._feld is not None:
            self._feld.deleteLater()
            self._feld = None
        self._ziel = None
        if self._live_vorher:
            self.zeit.setze_live(True)
        self.aktiv_geaendert.emit(False)

    # Maus

    def _plot_bei(self, szene_pos: QPointF) -> tuple[str, pg.PlotItem] | None:
        for schluessel, plot in self.zeit.plots():
            ansicht = plot.getViewWidget()
            if ansicht is not None and not ansicht.isVisible():
                continue
            if plot.getViewBox().sceneBoundingRect().contains(szene_pos):
                return schluessel, plot
        return None

    def _blase_entfernen(self) -> None:
        if self._blase is not None and self._blase_plot is not None:
            for item in self._blase:
                with contextlib.suppress(RuntimeError):
                    self._blase_plot.removeItem(item)
        self._blase_plot = None

    def _bewegt(self, szene_pos: QPointF) -> None:
        if not self.aktiv or self._blase is None or self._ziel is not None:
            return
        treffer = self._plot_bei(szene_pos)
        if treffer is None:
            self._blase_entfernen()
            return
        _s, plot = treffer
        if plot is not self._blase_plot:
            self._blase_entfernen()
            for item in self._blase:
                plot.addItem(item, ignoreBounds=True)
            self._blase_plot = plot
        p = plot.getViewBox().mapSceneToView(szene_pos)
        blase_setzen(self._blase, p.x(), p.y())

    def _geklickt(self, ereignis: Any) -> None:
        if not self.aktiv or self._ziel is not None:
            return
        if ereignis.button() != Qt.MouseButton.LeftButton:
            return
        treffer = self._plot_bei(ereignis.scenePos())
        if treffer is None:
            return
        ereignis.accept()
        schluessel, plot = treffer
        p = plot.getViewBox().mapSceneToView(ereignis.scenePos())
        self.setzen_bei(float(p.x()), schluessel, float(p.y()))

    def setzen_bei(self, zeit: float, schluessel: str, y: float) -> None:
        """Ziel steht fest; mit Text sofort setzen, sonst nach dem Text fragen."""
        if self._text:
            self._fertig_mit(zeit, schluessel, y, self._text)
            return
        self._ziel = (zeit, schluessel, y)
        feld = self._feld = TextFeld(self.fenster)
        feld.fertig.connect(self._text_da)
        feld.verworfen.connect(self.abbrechen)
        pos = self.fenster.mapFromGlobal(QCursor.pos()) + QPoint(12, -12)
        feld.move(pos)
        feld.show()
        feld.setFocus()

    def _text_da(self, text: str) -> None:
        if self._ziel is None:
            return
        zeit, schluessel, y = self._ziel
        self._fertig_mit(zeit, schluessel, y, text or T.MARKE_BLASE)

    def _fertig_mit(self, zeit: float, schluessel: str, y: float, text: str) -> None:
        self.kern.befehl("marke", MarkenWunsch(text, zeit, schluessel, y))
        self.abbrechen()
