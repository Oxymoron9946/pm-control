"""Reiter Pumpe, PM-Messung und Info. Nur Anzeige und Befehle an den Kern, keine Gerätezugriffe."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from partikel import __version__, datei, einstellungen, orte, ports, programm, pumpe
from partikel.gui import texte as T
from partikel.gui.diagramm import GroessenDiagramm
from partikel.gui.kopf import ordner_oeffnen, rolle
from partikel.gui.verlauf import VerlaufSpeicher
from partikel.gui.zeitachse import Zeitsteuerung
from partikel.kern import Bild, Kern

PUMPEN_GROESSEN = [("luftstrom", T.LUFTSTROM, "m³/h")] + [
    (g.name, g.text, g.einheit) for g in pumpe.GROESSEN
]


def _wert_label() -> QLabel:
    lb = QLabel("–")
    lb.setProperty("rolle", "wert")
    return lb


def _rolle(lb: QWidget, name: str) -> None:
    rolle(lb, name)


def _name_feld() -> QLineEdit:
    feld = QLineEdit()
    feld.setPlaceholderText(T.NAME_MESSUNG_PLATZHALTER)
    feld.setToolTip(T.NAME_MESSUNG_TIP)
    feld.setMaximumWidth(220)
    return feld


class DateiZeile(QWidget):
    """Messdatei: Pfad, Datensätze, Sperre (Excel), „Kopie öffnen“ und „Ordner“."""

    def __init__(self) -> None:
        super().__init__()
        self.text = QLabel(T.KEINE_DATEI)
        self.text.setProperty("rolle", "titel")
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.kopie = QPushButton(T.KOPIE_OEFFNEN)
        self.kopie.setToolTip(T.KOPIE_TIP)
        self.ordner = QPushButton(T.DATEI_ORDNER)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(T.DATEI))
        lay.addWidget(self.text, 1)
        lay.addWidget(self.kopie)
        lay.addWidget(self.ordner)
        self._pfad = ""
        self._vorhanden = False
        self.kopie.clicked.connect(self._kopie)
        self.ordner.clicked.connect(self._ordner)
        self.kopie.setEnabled(False)
        self.ordner.setEnabled(False)

    def _kopie(self) -> None:
        if not self._pfad:
            return
        try:
            kopie = datei.kopie_anlegen(self._pfad)
        except OSError as e:
            self.text.setText(str(e))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(kopie)))

    def _ordner(self) -> None:
        if self._pfad:
            ordner_oeffnen(str(Path(self._pfad).parent))

    def aktualisieren(self, d: datei.DateiBild) -> None:
        if d.pfad != self._pfad:  # Dateisystem nur bei neuem Pfad fragen, nicht je Bild (M7)
            self._pfad = d.pfad
            self._vorhanden = bool(d.pfad) and Path(d.pfad).exists()
        vorhanden = self._vorhanden or d.zeilen > 0
        self.kopie.setEnabled(vorhanden)
        self.ordner.setEnabled(bool(d.pfad))
        if not d.pfad:
            self.text.setText(T.KEINE_DATEI)
            _rolle(self.text, "titel")
            return
        teile = [Path(d.pfad).name, T.DATEI_ZEILEN.format(n=d.zeilen)]
        if d.gesperrt_seit is not None:
            teile.append(T.DATEI_GESPERRT.format(n=d.im_puffer))
        self.text.setText(" · ".join(teile))
        self.text.setToolTip(d.pfad)
        _rolle(self.text, "hinweis" if d.gesperrt_seit is not None else "titel")


class Wartesperre:
    """Sperrt einen Startknopf nach dem Klick, bis sich die Meldung im Bild ändert.

    Der Kern arbeitet Befehle nacheinander ab; bei langsamen Modbus-Takten kann das länger als ein
    Bild (200 ms) dauern. Ohne Sperre würde ein zweiter Klick einen zweiten Start auslösen.
    Spätestens nach `HOECHSTENS_S` ist der Knopf wieder frei (falls die Meldung gleich bleibt).
    """

    HOECHSTENS_S = 10.0

    def __init__(self) -> None:
        self._meldung: str | None = None
        self._bis = 0.0

    def setzen(self, meldung: str) -> None:
        self._meldung = meldung
        self._bis = time.monotonic() + self.HOECHSTENS_S

    def aktiv(self, meldung: str) -> bool:
        if self._meldung is not None and (meldung != self._meldung or time.monotonic() > self._bis):
            self._meldung = None
        return self._meldung is not None


class PortAuswahl(QWidget):
    """Bearbeitbare Liste der seriellen Ports mit Knopf zum Neueinlesen."""

    def __init__(self, port: str) -> None:
        super().__init__()
        self.liste = QComboBox()
        self.liste.setEditable(True)
        self.liste.setMinimumWidth(220)
        self.neu = QPushButton(T.PORTS_NEU)
        self.neu.setToolTip(T.PORTS_NEU_TIP)
        self.neu.setMaximumWidth(36)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.liste)
        lay.addWidget(self.neu)
        self.neu.clicked.connect(self.einlesen)
        self.einlesen()
        self.setze(port)

    def einlesen(self) -> None:
        aktuell = self.port()
        self.liste.clear()
        for name, beschreibung in ports.verfuegbare_ports():
            self.liste.addItem(f"{name} – {beschreibung}" if beschreibung else name, name)
        self.setze(aktuell)

    def setze(self, port: str) -> None:
        if not port:
            return
        i = self.liste.findData(port)
        if i >= 0:
            self.liste.setCurrentIndex(i)
        else:
            self.liste.setEditText(port)

    def port(self) -> str:
        """Gewählter oder eingetragener Port (nur der Name, z. B. COM3)."""
        text = self.liste.currentText().strip()
        daten = self.liste.currentData()
        if daten and text.startswith(str(daten)):
            return str(daten)
        return text.split(" – ")[0].strip()


class ProgrammEditor(QGroupBox):
    """Stufen (Sollwert, Dauer) bearbeiten, laden, speichern, starten, abbrechen."""

    def __init__(
        self, kern: Kern, luftstrom_max: float, name_quelle: Callable[[], str] | None = None
    ) -> None:
        super().__init__(T.PROGRAMM)
        self.kern = kern
        self._name_quelle = name_quelle
        self.luftstrom_max = luftstrom_max
        self.tabelle = QTableWidget(0, 2)
        self.tabelle.setHorizontalHeaderLabels(list(T.PROGRAMM_SPALTEN))
        self.tabelle.horizontalHeader().setStretchLastSection(True)
        self.tabelle.setMinimumWidth(260)
        self.plus = QPushButton(T.ZEILE_PLUS)
        self.minus = QPushButton(T.ZEILE_MINUS)
        self.am_ende = QCheckBox(T.AM_ENDE_STOPPEN)
        self.am_ende.setChecked(True)
        self.laden = QPushButton(T.PROGRAMM_LADEN)
        self.speichern = QPushButton(T.PROGRAMM_SPEICHERN)
        self.start = QPushButton(T.PROGRAMM_START)
        self.abbrechen = QPushButton(T.PROGRAMM_ABBRECHEN)
        self.stand = QLabel("")
        self.stand.setWordWrap(True)
        self.name = ""
        self._sperre = Wartesperre()

        z1 = QHBoxLayout()
        for w in (self.plus, self.minus, self.am_ende):
            z1.addWidget(w)
        z1.addStretch()
        z2 = QHBoxLayout()
        for w in (self.laden, self.speichern):
            z2.addWidget(w)
        z2.addStretch()
        z3 = QHBoxLayout()
        for w in (self.start, self.abbrechen):
            z3.addWidget(w)
        z3.addStretch()
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabelle, 1)
        lay.addLayout(z1)
        lay.addLayout(z2)
        lay.addLayout(z3)
        lay.addWidget(self.stand)

        self.plus.clicked.connect(self._zeile_plus)
        self.minus.clicked.connect(self._zeile_minus)
        self.laden.clicked.connect(self._laden)
        self.speichern.clicked.connect(self._speichern)
        self.start.clicked.connect(self._starten)
        self.abbrechen.clicked.connect(self._abbrechen)
        self.setze_programm(programm.Programm((programm.Stufe(20.0, 600.0),)))

    def _zelle(self, zeile: int, spalte: int, wert: float) -> None:
        sb = QDoubleSpinBox()
        if spalte == 0:
            sb.setRange(0.0, self.luftstrom_max)
            sb.setDecimals(1)
        else:
            sb.setRange(0.1, 10000.0)
            sb.setDecimals(1)
        sb.setValue(wert)
        self.tabelle.setCellWidget(zeile, spalte, sb)

    def _zeile_plus(self) -> None:
        z = self.tabelle.rowCount()
        if z >= programm.MAX_STUFEN:
            return
        vorher = self.programm().stufen[-1] if z else programm.Stufe(20.0, 600.0)
        self.tabelle.insertRow(z)
        self._zelle(z, 0, vorher.sollwert_m3h)
        self._zelle(z, 1, vorher.dauer_s / 60.0)

    def _zeile_minus(self) -> None:
        if self.tabelle.rowCount() > 1:
            zeile = self.tabelle.currentRow()
            self.tabelle.removeRow(zeile if zeile >= 0 else self.tabelle.rowCount() - 1)

    def programm(self) -> programm.Programm:
        stufen = []
        for z in range(self.tabelle.rowCount()):
            soll = self.tabelle.cellWidget(z, 0)
            dauer = self.tabelle.cellWidget(z, 1)
            stufen.append(programm.Stufe(soll.value(), dauer.value() * 60.0))  # type: ignore[union-attr]
        return programm.Programm(tuple(stufen), self.am_ende.isChecked(), self.name)

    def setze_programm(self, p: programm.Programm) -> None:
        self.tabelle.setRowCount(0)
        for z, s in enumerate(p.stufen):
            self.tabelle.insertRow(z)
            self._zelle(z, 0, s.sollwert_m3h)
            self._zelle(z, 1, s.dauer_s / 60.0)
        self.am_ende.setChecked(p.am_ende_stoppen)
        self.name = p.name

    def _laden(self) -> None:
        ordner = programm.programm_ordner()
        ordner.mkdir(parents=True, exist_ok=True)
        pfad, _ = QFileDialog.getOpenFileName(
            self, T.PROGRAMM_LADEN, str(ordner), T.PROGRAMM_DATEIEN
        )
        if pfad:
            try:
                self.setze_programm(programm.laden(Path(pfad)))
                self.stand.setText(Path(pfad).name)
            except programm.ProgrammFehler as e:
                self.stand.setText(str(e))

    def _speichern(self) -> None:
        ordner = programm.programm_ordner()
        ordner.mkdir(parents=True, exist_ok=True)
        pfad, _ = QFileDialog.getSaveFileName(
            self, T.PROGRAMM_SPEICHERN, str(ordner), T.PROGRAMM_DATEIEN
        )
        if pfad:
            pfad = pfad if pfad.endswith(".json") else pfad + ".json"
            self.name = Path(pfad).stem
            try:
                programm.speichern(self.programm(), Path(pfad))
                self.stand.setText(Path(pfad).name)
            except OSError as e:
                self.stand.setText(str(e))

    def _starten(self) -> None:
        p = self.programm()
        try:
            p.pruefen(self.luftstrom_max)
        except programm.ProgrammFehler as e:
            self.stand.setText(str(e))
            return
        self.start.setEnabled(False)  # gegen Doppelklick, bis der Kern reagiert
        self._sperre.setzen(self.kern.bild().pumpe.meldung)
        name = self._name_quelle() if self._name_quelle is not None else ""
        self.kern.befehl("programm_start", (p, name))

    def _abbrechen(self) -> None:
        self.kern.befehl("programm_abbrechen")

    def aktualisieren(self, bild: Bild) -> None:
        b = bild.pumpe
        pb = b.programm
        laeuft = pb is not None
        for w in (self.tabelle, self.plus, self.minus, self.am_ende, self.laden):
            w.setEnabled(not laeuft)
        self.start.setEnabled(
            not laeuft and not b.beschaeftigt and not self._sperre.aktiv(b.meldung)
        )
        self.abbrechen.setEnabled(laeuft)
        if pb is not None:
            self.stand.setText(
                T.PROGRAMM_STAND.format(
                    stufe=pb.stufe,
                    anzahl=pb.anzahl,
                    soll=pb.sollwert_m3h,
                    rest=T.dauer_text(pb.rest_stufe_s),
                    gesamt=T.dauer_text(pb.rest_gesamt_s),
                )
            )
            self.tabelle.selectRow(pb.stufe - 1)


class PumpenReiter(QWidget):
    def __init__(
        self, kern: Kern, einst: dict[str, Any], speicher: VerlaufSpeicher, zeit: Zeitsteuerung
    ) -> None:
        super().__init__()
        self.kern, self.einst, self.speicher = kern, einst, speicher
        k = einst["pumpe"]
        self._letzte_messung = -1
        self._sperre = Wartesperre()

        self.port = PortAuswahl(k["port"])
        self.verbinden = QPushButton(T.VERBINDEN)
        self.trennen = QPushButton(T.TRENNEN)
        self.sollwert = QDoubleSpinBox()
        self.sollwert.setRange(0.0, float(k["luftstrom_max"]))
        self.sollwert.setDecimals(1)
        self.sollwert.setSuffix(T.SOLLWERT_EINHEIT)
        self.start = QPushButton(T.START)
        self.setzen = QPushButton(T.SETZEN)
        self.stopp = QPushButton(T.STOPP)
        self.stopp.setProperty("rolle", "stopp")
        self.name = _name_feld()
        self.meldung = QLabel("")
        self.datei = DateiZeile()
        self.zustand = QLabel("–")
        self.zustand.setProperty("rolle", "zustand_neutral")

        zeile1 = QHBoxLayout()
        for w in (QLabel(T.PORT), self.port, self.verbinden, self.trennen):
            zeile1.addWidget(w)
        zeile1.addStretch()
        zeile1.addWidget(QLabel(T.STATUS))
        zeile1.addWidget(self.zustand)
        zeile2 = QHBoxLayout()
        for w in (
            QLabel(T.SOLLWERT),
            self.sollwert,
            QLabel(T.NAME_MESSUNG),
            self.name,
            self.start,
            self.setzen,
            self.stopp,
        ):
            zeile2.addWidget(w)
        zeile2.addStretch()

        raster = QGridLayout()
        self.werte: dict[str, QLabel] = {}
        for i, (name, text, einheit, _) in enumerate(T.PUMPEN_WERTE):
            titel = QLabel(f"{text} [{einheit}]" if einheit else text)
            titel.setProperty("rolle", "titel")
            self.werte[name] = _wert_label()
            raster.addWidget(titel, 0, i)
            raster.addWidget(self.werte[name], 1, i)
        self.fehler = QLabel("–")
        self.fehler.setToolTip(T.FEHLER_BITS_TIP)
        titel = QLabel(T.FEHLER)
        titel.setProperty("rolle", "titel")
        raster.addWidget(titel, 2, 0)
        raster.addWidget(self.fehler, 2, 1, 1, len(T.PUMPEN_WERTE) - 1)

        self.diagramm = GroessenDiagramm(
            PUMPEN_GROESSEN, zeit, einst["ansicht"]["groessen"], einst["ansicht"]["achsen"]
        )
        self.diagramm.daten_quelle(self._daten)
        self.diagramm.auswahl_geaendert.connect(self._ansicht_speichern)
        self.programm = ProgrammEditor(kern, float(k["luftstrom_max"]), self._name)

        oben = QVBoxLayout()
        oben.addLayout(zeile1)
        oben.addLayout(zeile2)
        oben.addWidget(self.meldung)
        oben.addLayout(raster)
        links = QVBoxLayout()
        links.addLayout(oben)
        links.addWidget(self.diagramm, 1)
        links.addWidget(self.datei)
        lay = QHBoxLayout(self)
        lay.addLayout(links, 1)
        lay.addWidget(self.programm)

        self.verbinden.clicked.connect(self._verbinden)
        self.trennen.clicked.connect(self._trennen)
        self.start.clicked.connect(self._start)
        self.setzen.clicked.connect(self._setzen)
        self.stopp.clicked.connect(self._stopp)

    def _daten(self) -> tuple[Any, Any]:
        return self.speicher.pumpe.zeit(), self.speicher.pumpe.spalte

    def _ansicht_speichern(self) -> None:
        self.einst["ansicht"]["groessen"] = self.diagramm.gewaehlt()
        self.einst["ansicht"]["achsen"] = self.diagramm.modus
        einstellungen.speichern(self.einst)

    def _verbinden(self) -> None:
        self.einst["pumpe"]["port"] = self.port.port()
        einstellungen.speichern(self.einst)
        self.kern.befehl("pumpe_verbinden", self.port.port())

    def _trennen(self) -> None:
        self.kern.befehl("pumpe_trennen")

    def _start(self) -> None:
        self.start.setEnabled(False)  # gegen Doppelklick, bis der Kern reagiert
        b = self.kern.bild().pumpe
        self._sperre.setzen(b.meldung)
        if not b.verbunden:  # gewählten Port verwenden, nicht den zuletzt gespeicherten (N4)
            self._verbinden()
        self.kern.befehl("pumpe_start", (self.sollwert.value(), self._name()))

    def _name(self) -> str:
        return self.name.text().strip()

    def _setzen(self) -> None:
        self.kern.befehl("pumpe_setzen", self.sollwert.value())

    def _stopp(self) -> None:
        self.kern.befehl("pumpe_stopp")

    def zeichnen(self, neu: set[str]) -> None:
        if "pumpe" in neu:
            self.diagramm.zeichnen()
        if "marken" in neu:
            self.diagramm.marken(self.speicher.marken)

    def aktualisieren(self, bild: Bild) -> None:
        b = bild.pumpe
        meldung = b.meldung if b.kommunikation_ok else f"{T.KEINE_VERBINDUNG} – {b.meldung}"
        if b.stopp_unbestaetigt and T.STOPP_NICHT_BESTAETIGT not in meldung:
            meldung = f"{T.STOPP_NICHT_BESTAETIGT} · {meldung}"  # Text, nicht nur Farbe (M6)
        self.meldung.setText(f"{meldung}  [{b.fehler}]" if b.fehler else meldung)
        _rolle(self.meldung, "alarm" if b.stopp_unbestaetigt or b.fehler else "")
        self.datei.aktualisieren(b.datei)
        self.name.setEnabled(not b.gestartet)
        frei = not b.beschaeftigt
        programm_laeuft = b.programm is not None
        self.verbinden.setEnabled(frei and not b.verbunden)
        self.trennen.setEnabled(frei and b.verbunden)
        self.port.setEnabled(not b.verbunden)
        self.start.setEnabled(
            frei and not b.gestartet and not programm_laeuft and not self._sperre.aktiv(b.meldung)
        )
        self.setzen.setEnabled(frei and b.gestartet and not programm_laeuft)
        self.stopp.setEnabled(b.verbunden or b.beschaeftigt)  # Stopp wirkt nach der Startfolge
        self.programm.aktualisieren(bild)
        if not b.verbunden or not b.kommunikation_ok:
            for lb in (*self.werte.values(), self.fehler):
                lb.setText("–")  # veraltete Werte nicht als aktuell zeigen
            self.zustand.setText(T.GERAET_KEINE_VERBINDUNG if b.verbunden else "–")
            _rolle(self.zustand, "zustand_alarm" if b.verbunden else "zustand_neutral")
            self.zustand.setToolTip("")
            self._letzte_messung = -1
            return
        if b.messungen == self._letzte_messung or b.zeit is None:
            return
        self._letzte_messung = b.messungen
        for name, _t, _e, fmt in T.PUMPEN_WERTE:
            self.werte[name].setText(fmt.format(b.werte.get(name, math.nan)))
        if b.statuswort is not None:
            text, stufe = pumpe.status_kurz(b.statuswort)
            self.zustand.setText(text)
            _rolle(self.zustand, f"zustand_{stufe}")
            self.zustand.setToolTip(pumpe.status_tabelle(b.statuswort))
        bits = pumpe.fehler_bits(b.werte)
        fehler_aktiv = b.statuswort is not None and bool(b.statuswort >> pumpe.BIT_FEHLER & 1)
        if bits or fehler_aktiv:
            teile = [T.FEHLER_AKTIV] + [
                f"{reg}: Bit {', '.join(map(str, bs))}" for reg, bs in bits.items()
            ]
            self.fehler.setText(" · ".join(teile))
            _rolle(self.fehler, "alarm")
        else:
            self.fehler.setText(T.KEIN_FEHLER)
            _rolle(self.fehler, "ok")


class InfoReiter(QWidget):
    neu_starten = Signal(str)

    def __init__(self, kern: Kern, einst: dict[str, Any]) -> None:
        super().__init__()
        self.kern, self.einst = kern, einst
        self.modus = QLabel(T.SIMULATOR if kern.simulator else T.GERAET)
        self.sim = QCheckBox(T.SIM_NAECHSTER_START)
        self.sim.setChecked(bool(einst["app"]["simulator"]))
        self.upd_start = QCheckBox(T.UPDATE_BEIM_START)
        self.upd_start.setChecked(bool(einst["app"]["update_pruefen"]))
        form = QFormLayout()
        form.addRow(T.VERSION, QLabel(__version__))
        form.addRow(T.MODUS, self.modus)
        form.addRow("", self.sim)
        form.addRow("", self.upd_start)
        daten = QLabel(str(orte.daten_ordner()))
        daten.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(T.DATENORDNER, daten)
        self.log_oeffnen = QPushButton(T.LOG_OEFFNEN)
        self.daten_oeffnen = QPushButton(T.DATENORDNER_OEFFNEN)
        self.messungen_oeffnen = QPushButton(T.MESSUNGEN_OEFFNEN)
        self.laeufe_oeffnen = QPushButton(T.LAEUFE_OEFFNEN)
        ordner = QHBoxLayout()
        for w in (
            self.log_oeffnen,
            self.daten_oeffnen,
            self.messungen_oeffnen,
            self.laeufe_oeffnen,
        ):
            ordner.addWidget(w)
        ordner.addStretch()
        form.addRow("", ordner)

        self.upd_text = QLabel("")
        self.upd_text.setWordWrap(True)
        self.suchen = QPushButton(T.UPDATE_SUCHEN)
        self.installieren = QPushButton(T.UPDATE_INSTALLIEREN)
        self.neustart = QPushButton(T.NEU_STARTEN)
        self.releases = QLabel("")
        self.releases.setOpenExternalLinks(True)
        upd = QGroupBox(T.UPDATE_GRUPPE)
        ul = QVBoxLayout(upd)
        ul.addWidget(self.upd_text)
        zeile = QHBoxLayout()
        for w in (self.suchen, self.installieren, self.neustart):
            zeile.addWidget(w)
        zeile.addStretch()
        zeile.addWidget(self.releases)
        ul.addLayout(zeile)

        self.selbsttest = QPushButton(T.SELBSTTEST_STARTEN)
        self.selbsttest_text = QPlainTextEdit()
        self.selbsttest_text.setReadOnly(True)
        self.selbsttest_text.setMaximumHeight(140)
        st = QGroupBox(T.SELBSTTEST)
        sl = QVBoxLayout(st)
        sl.addWidget(self.selbsttest)
        sl.addWidget(self.selbsttest_text)

        self.aenderungen = QTextBrowser()
        self.aenderungen.setMarkdown(orte.changelog())
        ae = QGroupBox(T.AENDERUNGEN)
        QVBoxLayout(ae).addWidget(self.aenderungen)

        links = QVBoxLayout()
        links.addLayout(form)
        links.addWidget(upd)
        links.addWidget(st)
        links.addStretch()
        lay = QHBoxLayout(self)
        lay.addLayout(links, 1)
        lay.addWidget(ae, 1)

        self.sim.toggled.connect(self._optionen)
        self.upd_start.toggled.connect(self._optionen)
        self.suchen.clicked.connect(self._suchen)
        self.installieren.clicked.connect(self._installieren)
        self.neustart.clicked.connect(self._neu_starten)
        self.selbsttest.clicked.connect(self._selbsttest)
        self.log_oeffnen.clicked.connect(self._log)
        self.daten_oeffnen.clicked.connect(self._daten)
        self.messungen_oeffnen.clicked.connect(self._messungen)
        self.laeufe_oeffnen.clicked.connect(self._laeufe)
        self._exe = ""
        repo = orte.app_konfig()["github_repo"]
        if not repo.startswith("KONTO/"):
            url = f"https://github.com/{repo}/releases"
            self.releases.setText(f'<a href="{url}">{T.RELEASES}</a>')

    def _optionen(self) -> None:
        self.einst["app"]["simulator"] = self.sim.isChecked()
        self.einst["app"]["update_pruefen"] = self.upd_start.isChecked()
        einstellungen.speichern(self.einst)

    def _suchen(self) -> None:
        self.kern.befehl("update_pruefen")

    def _installieren(self) -> None:
        self.installieren.setEnabled(False)  # gegen Doppelklick
        if self.kern.darf_aktualisieren():
            self.kern.befehl("update_installieren")

    def _neu_starten(self) -> None:
        if self._exe:
            self.neu_starten.emit(self._exe)

    def _selbsttest(self) -> None:
        self.selbsttest.setEnabled(False)
        self.kern.befehl("selbsttest")

    def _log(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(orte.log_ordner() / "pm-control.log")))

    def _daten(self) -> None:
        ordner_oeffnen(str(orte.daten_ordner()))

    def _messungen(self) -> None:
        ordner = self.kern.ablage.messungen
        ordner.mkdir(parents=True, exist_ok=True)
        ordner_oeffnen(str(ordner))

    def _laeufe(self) -> None:
        ordner = self.kern.ablage.laeufe
        ordner.mkdir(parents=True, exist_ok=True)
        ordner_oeffnen(str(ordner))

    def aktualisieren(self, bild: Bild) -> None:
        frei = self.kern.darf_aktualisieren(bild)
        st = bild.selbsttest
        self.selbsttest.setEnabled(frei and not st.laeuft)
        self.selbsttest.setToolTip("" if frei else T.SELBSTTEST_GESPERRT)
        if st.text and st.text != self.selbsttest_text.toPlainText():
            self.selbsttest_text.setPlainText(st.text)
        u = bild.update
        if u is None:
            self.upd_text.setText("")
            for w in (self.suchen, self.installieren, self.neustart):
                w.setEnabled(False)
            return
        text = u.meldung
        if u.zustand == "neu" and not frei:
            text += "\n" + T.UPDATE_GESPERRT
        self.upd_text.setText(text)
        self.suchen.setEnabled(u.zustand not in ("prueft", "laedt", "bereit"))
        self.installieren.setEnabled(u.zustand == "neu" and frei)
        self._exe = u.exe
        self.neustart.setEnabled(u.zustand == "bereit" and frei)
