"""Hauptfenster: Kopfzeile, Lauf-Leiste, vier Reiter, Statuszeile mit Version, Modus und Update-Hinweis.

Das Fenster besitzt den gemeinsamen `VerlaufSpeicher`, die `Zeitsteuerung` und den `Markierer`
(Marke platzieren). Jedes Bild der `Bruecke` (5 Hz) füllt erst den Speicher, dann zeichnen die
Ansichten nur, was neu ist, und die Zeitsteuerung setzt bei Live das Zeitfenster.

Speicherbereinigung: Die automatische GC von Python ist abgeschaltet und läuft per Timer im GUI-Thread
(`pyqtgraph.util.garbage_collector.GarbageCollector`). Sonst kann sie in einem Gerätethread
Qt-Objekte abräumen, z. B. alte Teilplots nach einem Umbau, und Qt stürzt ab (Segmentation fault,
gesehen 2026-12-10 im Testlauf).
"""

from __future__ import annotations

import time
from typing import Any

from pyqtgraph.util.garbage_collector import GarbageCollector
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QLabel, QMainWindow, QMessageBox, QTabWidget, QVBoxLayout, QWidget

from partikel import __version__
from partikel.gui import texte as T
from partikel.gui import theme
from partikel.gui.bruecke import Bruecke
from partikel.gui.kopf import Kopfzeile, LaufLeiste
from partikel.gui.marken_tipp import MarkenTipp
from partikel.gui.markieren import Markierer
from partikel.gui.pm_reiter import PmReiter
from partikel.gui.reiter import InfoReiter, PumpenReiter
from partikel.gui.uebersicht import UebersichtReiter
from partikel.gui.verlauf import VerlaufSpeicher
from partikel.gui.zeitachse import Zeitsteuerung
from partikel.kern import Bild, Kern
from partikel.lauf import Marke


class Fenster(QMainWindow):
    def __init__(self, kern: Kern, einst: dict[str, Any], frage_beim_beenden: bool = True) -> None:
        super().__init__()
        self._gc = GarbageCollector(interval=1.0)  # GC nur im GUI-Thread (s. Moduldoku)
        self.kern = kern
        self.neue_exe = ""
        self._frage = frage_beim_beenden
        self.setWindowTitle(
            f"{T.TITEL} {__version__}" + (f" – {T.SIMULATOR}" if kern.simulator else "")
        )
        self.setStyleSheet(theme.STIL)
        self.resize(1400, 900)

        self.speicher = VerlaufSpeicher()
        a = einst["ansicht"]
        self.speicher.setze_marken_aus(set(a["marken_aus"]))
        self.zeit = Zeitsteuerung(a["zeitfenster_min"], a["zeitbezug"], self.speicher.umfang)
        self.kopf = Kopfzeile(kern, einst, self.zeit)
        self.uebersicht = UebersichtReiter(self.speicher, self.zeit)
        self.pumpe = PumpenReiter(kern, einst, self.speicher, self.zeit)
        self.pm = PmReiter(kern, einst, self.speicher, self.zeit)
        self.info = InfoReiter(kern, einst)
        self.lauf = LaufLeiste(kern, self.pumpe.sollwert.value, self.pumpe.programm.programm)
        self.markierer = Markierer(kern, self.zeit, self)
        self.marken_tipp = MarkenTipp(
            self.zeit,
            self._sichtbare_marken,
            self._tipp_aus,
            (self.uebersicht.flaeche, self.pumpe.diagramm.flaeche, self.pm.flaeche),
        )
        self.tabs = QTabWidget()
        self.tabs.addTab(self.uebersicht, T.REITER_UEBERSICHT)
        self.tabs.addTab(self.pumpe, T.REITER_PUMPE)
        self.tabs.addTab(self.pm, T.REITER_PM)
        self.tabs.addTab(self.info, T.REITER_INFO)
        self.tabs.currentChanged.connect(self._reiter_gewechselt)
        self._ansichten = {0: self.uebersicht, 1: self.pumpe, 2: self.pm}
        self._offen: set[str] = set()  # Neues, das verborgene Reiter noch nicht gezeichnet haben
        mitte = QWidget()
        lay = QVBoxLayout(mitte)
        lay.addWidget(self.kopf)
        lay.addWidget(self.lauf)
        lay.addWidget(self.tabs, 1)
        self.setCentralWidget(mitte)

        self.modus = QLabel(T.SIMULATOR if kern.simulator else T.GERAET)
        if kern.simulator:
            self.modus.setProperty("rolle", "simulator")
        self.update_hinweis = QLabel("")
        self.statusBar().addPermanentWidget(self.update_hinweis)
        self.statusBar().addPermanentWidget(QLabel(f"{T.VERSION} {__version__}"))
        self.statusBar().addPermanentWidget(self.modus)

        self.bruecke = Bruecke(kern, parent=self)
        self.bruecke.bild.connect(self.aktualisieren)
        self.info.neu_starten.connect(self.fuer_update_beenden)
        self.kopf.marke_platzieren.connect(self._marke_platzieren)
        self.kopf.marken_filter_geaendert.connect(self._marken_filter)
        self.markierer.aktiv_geaendert.connect(self._markierer_geaendert)
        self.esc = QShortcut(QKeySequence("Esc"), self)
        self.esc.activated.connect(self.markierer.abbrechen)

    def aktualisieren(self, bild: Bild) -> None:
        neu = self.speicher.aufnehmen(bild)
        if neu:  # nur der sichtbare Reiter zeichnet; die anderen holen es beim Wechsel nach
            self._offen |= neu
            ansicht = self._ansichten.get(self.tabs.currentIndex())
            if ansicht is not None:
                ansicht.zeichnen(neu)
        self.kopf.aktualisieren(bild)
        self.lauf.aktualisieren(bild)
        self.zeit.anwenden(time.time())
        self.uebersicht.aktualisieren(bild)
        self.pumpe.aktualisieren(bild)
        self.pm.aktualisieren(bild)
        self.info.aktualisieren(bild)
        u = bild.update
        self.update_hinweis.setText(u.meldung if u is not None and u.zustand == "neu" else "")

    def _sichtbare_marken(self) -> list[Marke]:
        return self.speicher.marken

    def _tipp_aus(self) -> bool:
        return self.markierer.aktiv  # beim Platzieren nur die Blase zeigen

    def _reiter_gewechselt(self, index: int) -> None:
        self.marken_tipp.verbergen()
        ansicht = self._ansichten.get(index)
        if ansicht is not None and self._offen:
            ansicht.zeichnen(set(self._offen) | {"pumpe", "tsi", "grimm", "marken"})
        self.zeit.anwenden(time.time())

    def _marken_filter(self) -> None:
        self.speicher.setze_marken_aus(self.kopf.marken_aus())
        self._offen.add("marken")
        ansicht = self._ansichten.get(self.tabs.currentIndex())
        if ansicht is not None:
            ansicht.zeichnen({"marken"})

    def _marke_platzieren(self, an: bool) -> None:
        if an:
            self.markierer.starten(self.kopf.marke_text.text())
            self.statusBar().showMessage(T.MARKE_PLATZIEREN)
        else:
            self.markierer.abbrechen()

    def _markierer_geaendert(self, aktiv: bool) -> None:
        self.kopf.platzieren_beendet(aktiv)
        if not aktiv:
            self.statusBar().clearMessage()

    def fuer_update_beenden(self, exe: str) -> None:
        """Für die neue Version beenden, nur im sicheren Zustand (nichts misst, kein Lauf)."""
        if not self.kern.darf_aktualisieren():
            self.statusBar().showMessage(T.UPDATE_GESPERRT, 5000)
            return
        self.neue_exe = exe
        self._frage = False
        self.statusBar().showMessage(T.BEENDE)
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt-Name
        if self._frage and not self.kern.darf_aktualisieren():  # Lauf oder ein Gerät läuft
            antwort = QMessageBox.question(self, T.TITEL, T.BEENDEN_FRAGE)
            if antwort != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.markierer.abbrechen()
        self.bruecke.anhalten()
        event.accept()
