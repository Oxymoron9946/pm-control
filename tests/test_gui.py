"""Oberfläche offscreen: Verdrahtung Knopf → Kern-Befehl, Bild → Anzeige (keine Numerik)."""

from __future__ import annotations

import csv
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt

from partikel import einstellungen, programm
from partikel.gui.fenster import Fenster
from partikel.kern import Kern


@pytest.fixture
def fenster(qtbot, tmp_path: Path):
    einst = einstellungen.vorgaben()
    einst["pumpe"] |= {"takt_s": 0.05}
    einst["pm"] |= {"warten_ms": 20}
    einst["ablage"]["basis"] = str(tmp_path)
    kern = Kern(einst, simulator=True, warten=lambda s: None)
    f = Fenster(kern, einst, frage_beim_beenden=False)
    qtbot.addWidget(f)
    f.show()  # nur sichtbare Reiter zeichnen und folgen dem Zeitfenster
    qtbot.waitExposed(f)
    yield f
    kern.beenden()


def _pumpe_starten(fenster, qtbot, m3h: float = 40.0, messungen: int = 2) -> None:
    p = fenster.pumpe
    p.sollwert.setValue(m3h)
    p.start.click()
    qtbot.waitUntil(lambda: fenster.kern.bild().pumpe.messungen >= messungen, timeout=5000)
    fenster.bruecke.abfragen()


def test_pumpe_start_zeigt_werte_status_und_datei(fenster, qtbot) -> None:
    p = fenster.pumpe
    p.name.setText("Vorlauf")
    _pumpe_starten(fenster, qtbot)
    qtbot.waitUntil(lambda: p.werte["frequenz"].text() not in ("–", "nan"), timeout=5000)
    fenster.bruecke.abfragen()
    assert not p.start.isEnabled() and p.setzen.isEnabled() and not p.name.isEnabled()
    assert "_Vorlauf_Pumpe.csv" in p.datei.text.text() and p.datei.kopie.isEnabled()
    assert p.zustand.text().startswith("läuft") and p.zustand.property("rolle") == "zustand_ok"
    assert "Bit 9" in p.zustand.toolTip() and p.fehler.text() == "kein Fehler"
    assert fenster.lauf.kaestchen["Pumpe"].text().startswith("Pumpe 40 m³/h")
    p.stopp.click()
    qtbot.waitUntil(lambda: not fenster.kern.bild().pumpe.gestartet, timeout=5000)


def test_simulator_sichtbar_und_update_ohne_aktualisierer(fenster) -> None:
    assert "SIMULATOR" in fenster.windowTitle()
    assert fenster.tabs.tabText(0) == "Übersicht"
    fenster.bruecke.abfragen()
    assert not fenster.info.installieren.isEnabled()
    assert "0.3.0" in fenster.info.aenderungen.toPlainText()


def test_einstellungen_werden_gespeichert(fenster, datenordner: Path) -> None:
    fenster.info.sim.setChecked(True)
    fenster.kopf.fenster.setCurrentIndex(fenster.kopf.fenster.findData(120))
    fenster.kopf.marken_arten["info"].setChecked(False)
    e = einstellungen.laden()
    assert e["app"]["simulator"] is True and e["ansicht"]["zeitfenster_min"] == 120
    assert e["ansicht"]["marken_aus"] == ["info"]
    assert (datenordner / "einstellungen.json").exists()


def test_mehrfachauswahl_und_achsmodi(fenster, qtbot) -> None:
    """Mehrere Größen (wie „Select Display“), Modus je Einheit = ein Teilplot je Einheit."""
    fenster.tabs.setCurrentIndex(1)  # Reiter Pumpe
    d = fenster.pumpe.diagramm
    assert d.gewaehlt() == ["luftstrom"] and list(d.kurven) == ["luftstrom"]
    assert len(d.aktionen) == 28  # Luftstrom + 23 Größen des Skripts + 4 Fehlerwörter
    d.aktionen["frequenz"].setChecked(True)
    d.aktionen["sollfrequenz"].setChecked(True)
    d.aktionen["motorstrom"].setChecked(True)
    assert "(4)" in d.auswahl.text() and len(d.plots) == 1
    d.achsen.setCurrentIndex(d.achsen.findData("je_einheit"))
    assert sorted(d.plots) == ["A", "Hz", "m³/h"]  # Frequenz und Sollfrequenz teilen „Hz“
    assert ("pumpe.Hz", d.plots["Hz"]) in fenster.zeit.plots()
    _pumpe_starten(fenster, qtbot, 30.0, 3)
    for kurve in d.kurven.values():
        assert kurve.xData is not None and len(kurve.xData) >= 1
    d.achsen.setCurrentIndex(d.achsen.findData("normiert"))
    fenster.bruecke.abfragen()
    y = d.kurven["luftstrom"].yData
    assert y is not None and float(y.max()) <= 100.0 + 1e-9
    assert einstellungen.laden()["ansicht"]["achsen"] == "normiert"
    d.alle_abwaehlen()
    assert d.kurven == {} and "(0)" in d.auswahl.text()


def test_live_aus_nach_zoom_und_wieder_an(fenster, qtbot) -> None:
    _pumpe_starten(fenster, qtbot)
    plot = fenster.uebersicht.plots["pumpe"]
    vb = plot.getViewBox()
    jetzt = time.time()
    vb.setXRange(jetzt - 3600, jetzt - 1800, padding=0)
    vb.sigRangeChangedManually.emit([True, False])  # wie Mausrad
    assert not fenster.zeit.live and not fenster.kopf.live.isChecked()
    andere = fenster.pm.plots["tsi"].viewRange()[0]  # verborgener Reiter: übernimmt den Bereich
    assert andere[0] == pytest.approx(jetzt - 3600, abs=1)
    fenster.kopf.live.click()
    fenster.bruecke.abfragen()
    x0, x1 = plot.viewRange()[0]
    assert fenster.zeit.live and x1 == pytest.approx(time.time(), abs=2)
    assert x1 - x0 == pytest.approx(30 * 60, abs=1)


class Klick:
    """Wie ein Mausklick der pyqtgraph-Szene (nur, was der Markierer abfragt)."""

    def __init__(self, pos: QPointF) -> None:
        self._pos = pos
        self.angenommen = False

    def button(self) -> Qt.MouseButton:
        return Qt.MouseButton.LeftButton

    def scenePos(self) -> QPointF:
        return self._pos

    def accept(self) -> None:
        self.angenommen = True


def test_marke_platzieren_mit_blase(fenster, qtbot) -> None:
    """Knopf → Blase folgt der Maus → Klick setzt Marke mit Zeit, Höhe und Plot; CSV und Dateien."""
    _pumpe_starten(fenster, qtbot)
    k = fenster.kopf
    k.marke_text.setText("Filter gewechselt")
    k.marke.click()
    assert fenster.markierer.aktiv and k.marke.text() == "Abbrechen (Esc)"
    assert not fenster.zeit.live  # Ansicht steht beim Platzieren
    plot = fenster.uebersicht.plots["pumpe"]
    vb = plot.getViewBox()
    (x0, x1), (y0, y1) = vb.viewRange()
    ziel = QPointF((x0 + x1) / 2, (y0 + y1) / 2)
    szene_pos = vb.mapViewToScene(ziel)
    fenster.markierer._bewegt(szene_pos)
    assert fenster.markierer._blase_plot is plot  # Blase hängt im Plot unter der Maus
    klick = Klick(szene_pos)
    fenster.markierer._geklickt(klick)
    assert klick.angenommen and not fenster.markierer.aktiv
    assert k.marke.text() == "Marke setzen" and k.marke_text.text() == ""
    assert fenster.zeit.live  # Live wieder wie vorher
    n = fenster.kern.bild().pumpe.messungen
    qtbot.waitUntil(lambda: fenster.kern.bild().pumpe.messungen >= n + 3, timeout=5000)
    fenster.bruecke.abfragen()
    (m,) = [m for m in fenster.speicher.marken if m.text == "Filter gewechselt"]
    assert m.diagramm == "uebersicht.pumpe" and m.y == pytest.approx(ziel.y(), rel=1e-3)
    assert m.zeit == pytest.approx(ziel.x(), abs=0.5)
    assert len(fenster.uebersicht._marken["pumpe"][m]) == 3  # Linie + Blase + Pfeil
    assert len(fenster.uebersicht._marken["tsi"][m]) == 1  # andere Plots: nur die Linie
    tag = next((Path(fenster.kern.ablage.basis) / "Messungen" / "Marken").iterdir())
    assert "Filter gewechselt;uebersicht.pumpe;" in tag.read_text("utf-8")
    pumpe_csv = Path(fenster.kern.bild().pumpe.datei.pfad)
    zeilen = list(csv.reader(pumpe_csv.open(encoding="utf-8")))
    assert any("Filter gewechselt" in z[-1] for z in zeilen[1:])


def test_marken_text_nur_beim_ueberfahren(fenster, qtbot) -> None:
    """Linien ohne feste Beschriftung; Überfahren zeigt alle nahen Marken in einem Kasten."""
    _pumpe_starten(fenster, qtbot)  # Pumpe an, Start-Marke
    fenster.kern.befehl("marke", "Filter gewechselt")
    fenster.bruecke.abfragen()
    plot = fenster.uebersicht.plots["pumpe"]
    linien = [teile[0] for teile in fenster.uebersicht._marken["pumpe"].values()]
    assert linien and all(getattr(li, "label", None) is None for li in linien)  # ohne Text
    t = max(m.zeit for m in fenster.speicher.marken)
    vb = plot.getViewBox()
    (_x0, _x1), (y0, y1) = vb.viewRange()
    tipp = fenster.marken_tipp
    tipp.bewegt(vb.mapViewToScene(QPointF(t, (y0 + y1) / 2)))
    assert tipp.kasten.scene() is plot.scene() and tipp.gezeigt
    texte = {m.text for m in tipp.gezeigt}
    assert "Filter gewechselt" in texte and "Start 40 m³/h" in texte  # nah beieinander: ein Kasten
    assert "Filter gewechselt" in tipp.kasten.textItem.toPlainText()
    weit = vb.mapViewToScene(QPointF(t - 0.5 * (vb.viewRange()[0][1] - vb.viewRange()[0][0]), y0))
    tipp.bewegt(weit)
    assert not tipp.gezeigt and tipp.kasten.scene() is None


def test_marke_abbrechen_durch_zweiten_klick(fenster) -> None:
    k = fenster.kopf
    k.marke.click()
    assert fenster.markierer.aktiv
    k.marke.click()
    assert not fenster.markierer.aktiv and k.marke.text() == "Marke setzen"
    assert fenster.markierer._blase_plot is None


def test_marken_filter_blendet_arten_aus(fenster, qtbot) -> None:
    _pumpe_starten(fenster, qtbot)
    fenster.bruecke.abfragen()
    assert any(m.art == "start" for m in fenster.speicher.marken)
    fenster.kopf.marken_arten["start"].setChecked(False)
    assert not any(m.art == "start" for m in fenster.speicher.marken)
    assert not any(m.art == "start" for m in fenster.uebersicht._marken["pumpe"])


def test_lauf_leiste_start_und_ende(fenster, qtbot) -> None:
    """Lauf mit Pumpe (Sollwert) und TSI: Band mit Name, Kästchen, danach zuletzt-Ordner (~2 s)."""
    ll = fenster.lauf
    ll.name.setText("Filter A")
    assert "_Filter_A" in ll.vorschau.text()
    ll.pumpe.setCurrentIndex(ll.pumpe.findData("sollwert"))
    ll.grimm.setChecked(False)
    fenster.pumpe.sollwert.setValue(25.0)
    ll.starten.click()
    qtbot.waitUntil(lambda: fenster.kern.bild().tsi.datei.zeilen >= 1, timeout=10000)
    fenster.bruecke.abfragen()
    assert ll.band.isVisible() and "LAUF Filter A" in ll.band.text()
    assert not ll.name.isVisible() and ll.property("rolle") == "lauf_band"
    assert ll.kaestchen["TSI"].property("rolle") == "zustand_ok"
    assert ll.kaestchen["Grimm"].text() == "Grimm aus"
    assert "Lauf „Filter A“" in fenster.pm.karten["tsi"].meldung.text()
    ll._beenden(ohne_frage=True)
    qtbot.waitUntil(lambda: not fenster.kern.bild().lauf.aktiv, timeout=10000)
    fenster.bruecke.abfragen()
    assert ll.name.isVisible() and not ll.band.isVisible()
    assert "zuletzt" in ll.meldung.text()


def test_pm_karten_einzeln(fenster, qtbot) -> None:
    fenster.tabs.setCurrentIndex(2)
    karte = fenster.pm.karten["tsi"]
    karte.name.setText("Null")
    karte.start.click()
    qtbot.waitUntil(lambda: fenster.kern.bild().tsi.datei.zeilen >= 1, timeout=10000)
    fenster.bruecke.abfragen()
    assert karte.zustand.text() == "läuft" and not karte.start.isEnabled()
    assert "_Null_TSI.txt" in karte.datei.text.text()
    assert not fenster.kern.bild().grimm.laeuft  # Grimm bleibt aus
    karte.stopp.click()
    qtbot.waitUntil(lambda: not fenster.kern.bild().tsi.laeuft, timeout=10000)
    fenster.bruecke.abfragen()
    assert karte.zustand.text() == "steht" and karte.start.isEnabled()


def test_programm_editor(fenster, qtbot) -> None:
    ed = fenster.pumpe.programm
    ed.setze_programm(
        programm.Programm((programm.Stufe(20.0, 600.0), programm.Stufe(35.0, 60.0)), False, "P")
    )
    p = ed.programm()
    assert [s.sollwert_m3h for s in p.stufen] == [20.0, 35.0] and not p.am_ende_stoppen
    ed.plus.click()
    assert ed.tabelle.rowCount() == 3
    ed.minus.click()
    ed.start.click()
    qtbot.waitUntil(lambda: fenster.kern.bild().pumpe.programm is not None, timeout=5000)
    fenster.bruecke.abfragen()
    assert ed.stand.text().startswith("Stufe 1/2") and not ed.tabelle.isEnabled()
    assert not fenster.pumpe.setzen.isEnabled() and fenster.pumpe.stopp.isEnabled()
    ed.abbrechen.click()
    qtbot.waitUntil(lambda: fenster.kern.bild().pumpe.programm is None, timeout=5000)
    assert fenster.kern.bild().pumpe.gestartet  # Abbrechen hält den Sollwert


def test_selbsttest_im_info_reiter(fenster, qtbot) -> None:
    """Etwa 3 s: Selbsttest ohne Fenster im Hintergrund (Lauf mit allen Simulatoren)."""
    fenster.bruecke.abfragen()
    fenster.info.selbsttest.click()
    qtbot.waitUntil(lambda: fenster.kern.bild().selbsttest.ok is not None, timeout=30000)
    fenster.bruecke.abfragen()
    assert "Ergebnis: OK" in fenster.info.selbsttest_text.toPlainText()
