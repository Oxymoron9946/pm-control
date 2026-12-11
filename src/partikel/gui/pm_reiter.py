"""Reiter PM-Messung: TSI und Grimm je als Karte, einzeln oder zusammen start- und stoppbar.

Jede Karte zeigt Zustand (läuft, Verbindung, Hinweise wie „bei diesem Task keine Datei“), Name der
Messung, Datensätze und die Datei samt Sperre und „Kopie öffnen“. Jeder Start beginnt eine neue Datei
(`partikel.kern_pm`). Darunter die Verläufe beider Geräte.
"""

from __future__ import annotations

from typing import Any

import pyqtgraph as pg
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from partikel import einstellungen, tsi
from partikel.gui import texte as T
from partikel.gui import theme
from partikel.gui.diagramm import marken_zeichnen
from partikel.gui.kopf import rolle
from partikel.gui.reiter import DateiZeile, PortAuswahl, _name_feld
from partikel.gui.verlauf import PM_SPALTEN, VerlaufSpeicher
from partikel.gui.zeitachse import Zeitsteuerung, zeit_plot
from partikel.kern import Bild, Kern
from partikel.kern_pm import GeraetBild


class GeraetKarte(QGroupBox):
    """Start/Stopp, Name, Zustand, Einstellungen (`form`) und Datei eines PM-Geräts."""

    def __init__(self, titel: str, form: QFormLayout) -> None:
        super().__init__(titel)
        self.name = _name_feld()
        self.start = QPushButton(T.GERAET_START)
        self.start.setProperty("rolle", "start")
        self.stopp = QPushButton(T.GERAET_STOPP)
        self.stopp.setProperty("rolle", "stopp")
        self.zustand = QLabel(T.GERAET_STEHT)
        self.zustand.setProperty("rolle", "zustand_neutral")
        self.hinweis = QLabel("")
        self.hinweis.setWordWrap(True)
        self.hinweis.setProperty("rolle", "hinweis")
        self.meldung = QLabel("")
        self.meldung.setProperty("rolle", "titel")
        self.datei = DateiZeile()

        kopf = QHBoxLayout()
        kopf.addWidget(self.zustand)
        kopf.addWidget(QLabel(T.NAME_MESSUNG))
        kopf.addWidget(self.name)
        kopf.addWidget(self.start)
        kopf.addWidget(self.stopp)
        kopf.addStretch()
        lay = QVBoxLayout(self)
        lay.addLayout(kopf)
        lay.addLayout(form)
        lay.addWidget(self.hinweis)
        lay.addWidget(self.meldung)
        lay.addWidget(self.datei)
        self._eingaben: list[QWidget] = [self.name]
        for i in range(form.rowCount()):
            item = form.itemAt(i, QFormLayout.ItemRole.FieldRole)
            if item is not None and item.widget() is not None:
                self._eingaben.append(item.widget())

    def aktualisieren(self, g: GeraetBild, lauf_name: str) -> None:
        self.start.setEnabled(not g.laeuft)
        self.stopp.setEnabled(g.laeuft)
        for w in self._eingaben:
            w.setEnabled(not g.laeuft)
        if g.laeuft and not g.verbunden:
            text, stufe = T.GERAET_KEINE_VERBINDUNG, "alarm"
        elif g.laeuft:
            text, stufe = T.GERAET_LAEUFT, "warnung" if g.hinweis else "ok"
        else:
            text, stufe = T.GERAET_STEHT, "neutral"
        self.zustand.setText(text)
        rolle(self.zustand, f"zustand_{stufe}")
        self.hinweis.setText(g.hinweis if g.laeuft else "")
        teile = [g.meldung]
        if g.laeuft:
            teile.append(T.DURCHLAEUFE.format(n=g.durchlaeufe))
            if g.befehl:
                teile.append(g.befehl)
            if lauf_name:
                teile.append(T.IM_LAUF.format(name=lauf_name))
        self.meldung.setText(" · ".join(t for t in teile if t))
        self.datei.aktualisieren(g.datei)


class PmReiter(QWidget):
    def __init__(
        self, kern: Kern, einst: dict[str, Any], speicher: VerlaufSpeicher, zeit: Zeitsteuerung
    ) -> None:
        super().__init__()
        self.kern, self.einst, self.speicher = kern, einst, speicher
        k = einst["pm"]

        hinweis = QLabel(T.PM_HINWEIS)
        hinweis.setWordWrap(True)
        hinweis.setProperty("rolle", "hinweis")

        self.task = QComboBox()
        self.task.addItems(list(tsi.LABVIEW_NAMEN.values()))
        self.task.setCurrentText(k["task"])
        self.zyklus = QSpinBox()
        self.zyklus.setRange(1, 3600)
        self.zyklus.setSuffix(" s")
        self.zyklus.setValue(int(k["zykluszeit_s"]))
        self.tsi_adresse = QLineEdit(k["tsi_adresse"])
        self.tsi_port = QSpinBox()
        self.tsi_port.setRange(1, 65535)
        self.tsi_port.setValue(int(k["tsi_port"]))
        f_tsi = QFormLayout()
        f_tsi.addRow(T.TASK, self.task)
        f_tsi.addRow(T.ZYKLUS, self.zyklus)
        f_tsi.addRow(T.TSI_ADRESSE, self.tsi_adresse)
        f_tsi.addRow(T.TSI_PORT, self.tsi_port)
        self.grimm_port = PortAuswahl(k["grimm_port"])
        f_grimm = QFormLayout()
        f_grimm.addRow(T.GRIMM_PORT, self.grimm_port)
        self.karten = {"tsi": GeraetKarte(T.TSI, f_tsi), "grimm": GeraetKarte(T.GRIMM, f_grimm)}

        self.beide_start = QPushButton(T.BEIDE_STARTEN)
        self.beide_stopp = QPushButton(T.BEIDE_STOPPEN)
        knoepfe = QHBoxLayout()
        knoepfe.addWidget(self.beide_start)
        knoepfe.addWidget(self.beide_stopp)
        knoepfe.addWidget(hinweis, 1)

        self.flaeche = pg.GraphicsLayoutWidget()
        self.flaeche.setBackground(theme.HINTERGRUND)
        self.plots: dict[str, pg.PlotItem] = {}
        self.kurven: dict[str, list[Any]] = {}
        self._marken: dict[str, dict[Any, Any]] = {}
        for zeile, (schl, titel, einheit) in enumerate(
            (("tsi", T.TSI, T.EINHEIT_TSI), ("grimm", T.GRIMM, T.EINHEIT_GRIMM))
        ):
            p, achse = zeit_plot(titel, einheit)
            if zeile == 0:
                p.setLabel("bottom", "")
            self.flaeche.addItem(p, row=zeile, col=0)
            zeit.registrieren(p, achse, f"pm.{schl}")
            self.plots[schl] = p
            self._marken[schl] = {}
            self.kurven[schl] = [
                p.plot(name=n, pen=pg.mkPen(theme.KURVEN[i], width=2))
                for i, n in enumerate(T.PM_KURVEN)
            ]

        karten = QVBoxLayout()
        karten.addWidget(self.karten["tsi"])
        karten.addWidget(self.karten["grimm"])
        karten.addStretch()
        mitte = QHBoxLayout()
        mitte.addLayout(karten)
        mitte.addWidget(self.flaeche, 1)
        lay = QVBoxLayout(self)
        lay.addLayout(knoepfe)
        lay.addLayout(mitte, 1)

        self.karten["tsi"].start.clicked.connect(self._tsi_start)
        self.karten["tsi"].stopp.clicked.connect(self._tsi_stopp)
        self.karten["grimm"].start.clicked.connect(self._grimm_start)
        self.karten["grimm"].stopp.clicked.connect(self._grimm_stopp)
        self.beide_start.clicked.connect(self._beide_start)
        self.beide_stopp.clicked.connect(self._beide_stopp)

    def konfig(self) -> dict[str, Any]:
        k = dict(self.einst["pm"])
        k |= {
            "task": self.task.currentText(),
            "zykluszeit_s": float(self.zyklus.value()),
            "tsi_adresse": self.tsi_adresse.text().strip(),
            "tsi_port": int(self.tsi_port.value()),
            "grimm_port": self.grimm_port.port(),
        }
        return k

    def _uebernehmen(self) -> None:
        """Eingaben in die Einstellungen (der Kern liest sie beim Start)."""
        self.einst["pm"] = self.konfig()
        einstellungen.speichern(self.einst)

    def _starten(self, geraet: str) -> None:
        self._uebernehmen()
        karte = self.karten[geraet]
        karte.start.setEnabled(False)  # gegen Doppelklick
        self.kern.befehl(f"{geraet}_start", karte.name.text().strip())

    def _tsi_start(self) -> None:
        self._starten("tsi")

    def _grimm_start(self) -> None:
        self._starten("grimm")

    def _tsi_stopp(self) -> None:
        self.kern.befehl("tsi_stopp")

    def _grimm_stopp(self) -> None:
        self.kern.befehl("grimm_stopp")

    def _beide_start(self) -> None:
        for geraet in ("tsi", "grimm"):
            if self.karten[geraet].start.isEnabled():
                self._starten(geraet)

    def _beide_stopp(self) -> None:
        self.kern.befehl("pm_stopp")

    def zeichnen(self, neu: set[str]) -> None:
        for schl in ("tsi", "grimm"):
            if schl in neu:
                ring = getattr(self.speicher, schl)
                t = ring.zeit()
                for kurve, spalte in zip(self.kurven[schl], PM_SPALTEN, strict=True):
                    kurve.setData(t, ring.spalte(spalte), connect="finite")
        if "marken" in neu:
            for schl, p in self.plots.items():
                marken_zeichnen(p, self.speicher.marken, self._marken[schl], f"pm.{schl}")

    def aktualisieren(self, bild: Bild) -> None:
        lauf_name = bild.lauf.name if bild.lauf.aktiv else ""
        self.karten["tsi"].aktualisieren(bild.tsi, lauf_name)
        self.karten["grimm"].aktualisieren(bild.grimm, lauf_name)
        self.beide_start.setEnabled(not (bild.tsi.laeuft and bild.grimm.laeuft))
        self.beide_stopp.setEnabled(bild.tsi.laeuft or bild.grimm.laeuft)
