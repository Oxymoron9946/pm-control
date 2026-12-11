"""Kopfzeile über den Reitern: Zeitfenster, Live, Zeitbezug, Marken; darunter die Lauf-Leiste.

Lauf-Leiste (Nutzerentscheid 2026-12-11): Ein Lauf beginnt und endet nur hier. Ohne Lauf: Name,
Geräte (Pumpe mit Sollwert oder Programm aus dem Reiter Pumpe, TSI, Grimm), „endet mit Programm“,
Vorschau des Ordners, „Lauf starten“. Im Lauf: grünes Band mit Name, Beginn und Dauer, „Lauf beenden“
(mit Rückfrage) und „Lauf-Ordner“. Die Geräte-Kästchen zeigen immer, was gerade misst und schreibt.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QToolButton,
    QWidget,
)

from partikel import einstellungen, programm
from partikel.datei import DateiBild
from partikel.gui import texte as T
from partikel.gui.zeitachse import Zeitsteuerung
from partikel.kern import Bild, Kern, LaufWunsch
from partikel.lauf import bereinigen


def ordner_oeffnen(pfad: str) -> None:
    """Ordner im Explorer öffnen (nichts, wenn leer)."""
    if pfad:
        QDesktopServices.openUrl(QUrl.fromLocalFile(pfad))


def rolle(w: QWidget, name: str) -> None:
    """Stilrolle setzen und neu anwenden (Qt übernimmt geänderte Properties sonst nicht)."""
    if w.property("rolle") != name:
        w.setProperty("rolle", name)
        w.style().unpolish(w)
        w.style().polish(w)


class Kopfzeile(QWidget):
    """Zeitfenster, Live, Zeitbezug, Marken-Filter, Text und Knopf „Marke setzen“."""

    marken_filter_geaendert = Signal()
    marke_platzieren = Signal(bool)  # an = Platzier-Modus starten, aus = abbrechen

    def __init__(self, kern: Kern, einst: dict[str, Any], zeit: Zeitsteuerung) -> None:
        super().__init__()
        self.kern, self.einst, self.zeit = kern, einst, zeit
        a = einst["ansicht"]

        self.fenster = QComboBox()
        for minuten, text in T.ZEITFENSTER_WAHL:
            self.fenster.addItem(text, minuten)
        self.fenster.setCurrentIndex(max(0, self.fenster.findData(a["zeitfenster_min"])))
        self.live = QPushButton(T.LIVE)
        self.live.setCheckable(True)
        self.live.setChecked(True)
        self.live.setToolTip(T.LIVE_TIP)
        self.bezug = QComboBox()
        for schl, text in T.ZEITBEZUG_WAHL:
            self.bezug.addItem(text, schl)
        self.bezug.setCurrentIndex(max(0, self.bezug.findData(a["zeitbezug"])))

        self.marken_menue = QToolButton()
        self.marken_menue.setText(T.MARKEN)
        self.marken_menue.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menue = QMenu(self.marken_menue)
        self.marken_arten: dict[str, QAction] = {}
        for art, text in T.MARKEN_ARTEN:
            act = QAction(text, menue)
            act.setCheckable(True)
            act.setChecked(art not in a["marken_aus"])
            act.toggled.connect(self._filter_geaendert)
            menue.addAction(act)
            self.marken_arten[art] = act
        self.marken_menue.setMenu(menue)

        self.marke_text = QLineEdit()
        self.marke_text.setPlaceholderText(T.MARKE_PLATZHALTER)
        self.marke_text.setMinimumWidth(220)
        self.marke = QPushButton(T.MARKE)
        self.marke.setCheckable(True)
        self.marke.setToolTip(T.MARKE_TIP)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for w in (
            QLabel(T.ZEITFENSTER),
            self.fenster,
            self.live,
            QLabel(T.ZEITBEZUG),
            self.bezug,
            self.marken_menue,
        ):
            lay.addWidget(w)
        lay.addStretch()
        lay.addWidget(self.marke_text)
        lay.addWidget(self.marke)

        self.fenster.currentIndexChanged.connect(self._fenster_gewaehlt)
        self.live.toggled.connect(self._live_geklickt)
        self.zeit.live_geaendert.connect(self._live_anzeigen)
        self.bezug.currentIndexChanged.connect(self._bezug_gewaehlt)
        self.marke.toggled.connect(self._marke_geklickt)
        self.marke_text.returnPressed.connect(self._marke_jetzt)
        self.zeit.setze_fenster(int(self.fenster.currentData()))
        self.zeit.setze_bezug(str(self.bezug.currentData()))

    def _speichern(self) -> None:
        self.einst["ansicht"]["zeitfenster_min"] = int(self.fenster.currentData())
        self.einst["ansicht"]["zeitbezug"] = str(self.bezug.currentData())
        self.einst["ansicht"]["marken_aus"] = sorted(self.marken_aus())
        einstellungen.speichern(self.einst)

    def marken_aus(self) -> set[str]:
        return {art for art, act in self.marken_arten.items() if not act.isChecked()}

    def _filter_geaendert(self) -> None:
        self._speichern()
        self.marken_filter_geaendert.emit()

    def _fenster_gewaehlt(self) -> None:
        self.zeit.setze_fenster(int(self.fenster.currentData()))
        self._speichern()

    def _bezug_gewaehlt(self) -> None:
        self.zeit.setze_bezug(str(self.bezug.currentData()))
        self._speichern()

    def _live_geklickt(self, an: bool) -> None:
        self.zeit.setze_live(an)

    def _live_anzeigen(self, an: bool) -> None:
        self.live.blockSignals(True)
        self.live.setChecked(an)
        self.live.blockSignals(False)

    def _marke_geklickt(self, an: bool) -> None:
        self.marke.setText(T.MARKE_ABBRECHEN if an else T.MARKE)
        self.marke_platzieren.emit(an)

    def platzieren_beendet(self, aktiv: bool) -> None:
        """Vom Markierer: Modus zu Ende (gesetzt oder abgebrochen) → Knopf zurück, Text leeren."""
        if not aktiv:
            if self.marke.isChecked():
                self.marke_text.clear()
            self.marke.blockSignals(True)
            self.marke.setChecked(False)
            self.marke.blockSignals(False)
            self.marke.setText(T.MARKE)

    def _marke_jetzt(self) -> None:
        """Enter im Textfeld: Marke sofort auf „jetzt“ (ohne Platzieren)."""
        text = self.marke_text.text().strip()
        if text:
            self.kern.befehl("marke", text)
            self.marke_text.clear()

    def aktualisieren(self, bild: Bild) -> None:
        self.zeit.setze_start(bild.lauf.start)


def _geraet_kaestchen(name: str) -> QLabel:
    lb = QLabel(T.GERAET_AUS.format(geraet=name))
    lb.setProperty("rolle", "geraet_aus")
    return lb


def geraet_text(name: str, laeuft: bool, datei: DateiBild, zusatz: str = "") -> tuple[str, str]:
    """(Text, Stilrolle) eines Geräte-Kästchens: läuft (ok), Datei gesperrt (warnung) oder aus."""
    if not laeuft:
        return T.GERAET_AUS.format(geraet=name), "geraet_aus"
    text = T.GERAET_ZEILEN.format(geraet=f"{name} {zusatz}".strip(), n=datei.zeilen)
    if datei.gesperrt_seit is not None:
        return f"{text} {T.DATEI_GESPERRT_KURZ}", "zustand_warnung"
    return text, "zustand_ok"


class LaufLeiste(QFrame):
    """Lauf starten/beenden und Zustand aller Geräte; Sollwert und Programm aus dem Reiter Pumpe."""

    def __init__(
        self,
        kern: Kern,
        sollwert: Callable[[], float],
        programm_quelle: Callable[[], programm.Programm],
    ) -> None:
        super().__init__()
        self.kern = kern
        self._sollwert = sollwert
        self._programm = programm_quelle
        self.setProperty("rolle", "lauf_leer")

        self.name = QLineEdit()
        self.name.setPlaceholderText(T.LAUF_NAME_PLATZHALTER)
        self.name.setMaximumWidth(220)
        self.pumpe = QComboBox()
        for schl, text in T.LAUF_PUMPE_WAHL:
            self.pumpe.addItem(text, schl)
        self.pumpe.setCurrentIndex(1)
        self.pumpe.setToolTip(T.LAUF_PUMPE_TIP)
        self.tsi = QCheckBox(T.LAUF_TSI)
        self.tsi.setChecked(True)
        self.grimm = QCheckBox(T.LAUF_GRIMM)
        self.grimm.setChecked(True)
        self.ende_mit_programm = QCheckBox(T.LAUF_ENDE_MIT_PROGRAMM)
        self.vorschau = QLabel("")
        self.vorschau.setProperty("rolle", "titel")
        self.starten = QPushButton(T.LAUF_STARTEN)
        self.starten.setProperty("rolle", "start")

        self.band = QLabel("")
        self.band.setProperty("rolle", "lauf")
        self.beenden = QPushButton(T.LAUF_BEENDEN)
        self.beenden.setProperty("rolle", "stopp")
        self.ordner = QPushButton(T.LAUF_ORDNER)
        self.meldung = QLabel("")
        self.meldung.setProperty("rolle", "hinweis")

        self.kaestchen = {g: _geraet_kaestchen(g) for g in ("Pumpe", "TSI", "Grimm")}

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        self._vorher = (
            QLabel(T.LAUF_NAME),
            self.name,
            self.pumpe,
            self.tsi,
            self.grimm,
            self.ende_mit_programm,
            self.vorschau,
            self.starten,
        )
        for w in self._vorher:
            lay.addWidget(w)
        lay.addWidget(self.band)
        lay.addWidget(self.meldung, 1)
        for k in self.kaestchen.values():
            lay.addWidget(k)
        lay.addWidget(self.beenden)
        lay.addWidget(self.ordner)

        self._ordner = ""
        self._name_lauf = ""
        self._aktiv: bool | None = None
        self.name.textChanged.connect(self._vorschau)
        self.pumpe.currentIndexChanged.connect(self._auswahl)
        self.starten.clicked.connect(self._starten)
        self.beenden.clicked.connect(self._beenden)
        self.ordner.clicked.connect(self._ordner_oeffnen)
        self._vorschau()
        self._auswahl()

    def _vorschau(self) -> None:
        name = bereinigen(self.name.text())
        stamm = "JJJJMMTT_hhmmss" + (f"_{name}" if name else "")
        self.vorschau.setText(T.LAUF_VORSCHAU.format(name=stamm))

    def _auswahl(self) -> None:
        mit_programm = self.pumpe.currentData() == "programm"
        self.ende_mit_programm.setEnabled(mit_programm)
        if not mit_programm:
            self.ende_mit_programm.setChecked(False)

    def wunsch(self) -> LaufWunsch:
        art = str(self.pumpe.currentData())
        return LaufWunsch(
            name=self.name.text().strip(),
            pumpe=art,
            sollwert_m3h=self._sollwert() if art == "sollwert" else 0.0,
            programm=self._programm() if art == "programm" else None,
            tsi=self.tsi.isChecked(),
            grimm=self.grimm.isChecked(),
            ende_mit_programm=self.ende_mit_programm.isChecked(),
        )

    def _starten(self) -> None:
        try:
            self.kern.befehl("lauf_start", self.wunsch())
        except programm.ProgrammFehler as e:
            self.meldung.setText(str(e))
            return
        self.starten.setEnabled(False)  # gegen Doppelklick; das nächste Bild gibt ihn frei

    def _beenden(self, ohne_frage: bool = False) -> None:
        if not ohne_frage:
            antwort = QMessageBox.question(
                self, T.TITEL, T.LAUF_BEENDEN_FRAGE.format(name=self._name_lauf)
            )
            if antwort != QMessageBox.StandardButton.Yes:
                return
        self.kern.befehl("lauf_ende")

    def _ordner_oeffnen(self) -> None:
        ordner_oeffnen(self._ordner)

    def aktualisieren(self, bild: Bild) -> None:
        lauf = bild.lauf
        if lauf.aktiv != self._aktiv:
            self._aktiv = lauf.aktiv
            for w in self._vorher:
                w.setVisible(not lauf.aktiv)
            self.band.setVisible(lauf.aktiv)
            self.beenden.setVisible(lauf.aktiv)
            rolle(self, "lauf_band" if lauf.aktiv else "lauf_leer")
            self.meldung.setText("")  # Meldung des vorigen Zustands gilt nicht mehr
        self._ordner = lauf.ordner or lauf.letzter_ordner
        self._name_lauf = lauf.name
        self.ordner.setEnabled(bool(self._ordner))
        if lauf.aktiv and lauf.start is not None:
            start = datetime.fromtimestamp(lauf.start).strftime("%H:%M:%S")
            dauer = T.dauer_text(time.time() - lauf.start)
            self.band.setText(T.LAUF_AKTIV.format(name=lauf.name or "", start=start, dauer=dauer))
            self.beenden.setEnabled(not lauf.endet)
            if lauf.endet:
                self.meldung.setText(T.LAUF_BEENDET_SICH)
        else:
            self.starten.setEnabled(True)
            if lauf.meldung:
                self.meldung.setText(lauf.meldung)
            elif lauf.letzter_ordner and not self.meldung.text():
                self.meldung.setText(T.LAUF_ZULETZT.format(ordner=lauf.letzter_ordner))
        p = bild.pumpe
        zusatz = f"{p.sollwert_m3h:g} m³/h" if p.gestartet else ""
        for name, laeuft, datei, z in (
            ("Pumpe", p.gestartet or p.beschaeftigt, p.datei, zusatz),
            ("TSI", bild.tsi.laeuft, bild.tsi.datei, ""),
            ("Grimm", bild.grimm.laeuft, bild.grimm.datei, ""),
        ):
            text, r = geraet_text(name, laeuft, datei, z)
            if name == "Pumpe" and p.stopp_unbestaetigt:  # nie grün, solange 0 nicht bestätigt
                text, r = f"Pumpe {T.STOPP_NICHT_BESTAETIGT}", "zustand_alarm"
            k = self.kaestchen[name]
            k.setText(text)
            k.setToolTip(datei.pfad)
            rolle(k, r)
