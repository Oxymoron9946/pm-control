"""Fehlerpfade aus dem Architektur-Review von 0.2.0 (H1, H2, M1–M4, M6, N1, N5)."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from partikel import einstellungen, pumpe
from partikel.kern import Kern, LaufWunsch, PumpenKern
from partikel.lauf import Marke
from partikel.programm import Programm, ProgrammFehler, Stufe
from partikel.pumpe import InveorSimulator


def _warten_bis(bedingung: Callable[[], bool], timeout_s: float = 5.0) -> None:
    ende = time.monotonic() + timeout_s
    while not bedingung():
        assert time.monotonic() < ende, "Zeitüberschreitung"
        time.sleep(0.01)


class Uhr:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class Stoerbar(InveorSimulator):
    """Simulator, bei dem Lesen und/oder Schreiben auf Wunsch scheitern."""

    lesen_kaputt = False
    schreiben_kaputt = False
    status_fehler = False

    def lesen(self, adresse: int, anzahl: int) -> list[int]:
        if self.lesen_kaputt:
            raise pumpe.PumpenFehler("Leitung weg")
        werte = super().lesen(adresse, anzahl)
        if self.status_fehler and adresse == pumpe.REG_STATUS:
            return [werte[0] | 1 << pumpe.BIT_FEHLER]
        return werte

    def schreiben(self, adresse: int, werte: list[int]) -> None:
        if self.schreiben_kaputt:
            raise pumpe.PumpenFehler("Timeout")
        super().schreiben(adresse, werte)


P = Programm((Stufe(20.0, 600.0), Stufe(30.0, 600.0)), am_ende_stoppen=True)


def _pk(sim: InveorSimulator, uhr: Uhr, tmp_path: Path) -> PumpenKern:
    k = einstellungen.vorgaben()["pumpe"] | {"takt_s": 0.02, "csv_ordner": str(tmp_path)}
    return PumpenKern(k, lambda _k: sim, warten=lambda s: None, uhr=uhr)


def test_h1_programm_bricht_bei_verbindungsverlust_ab(tmp_path: Path) -> None:
    uhr, sim = Uhr(), Stoerbar()
    pk = _pk(sim, uhr, tmp_path)
    pk.befehl("programm_start", (P, tmp_path))
    _warten_bis(lambda: pk.bild().programm is not None and pk.bild().messungen >= 1)
    sim.lesen_kaputt = True
    _warten_bis(lambda: not pk.bild().kommunikation_ok)
    uhr.t += 3.0
    time.sleep(0.1)
    assert pk.bild().programm is not None  # unter 5 s: Programm läuft weiter
    uhr.t += 3.0
    _warten_bis(lambda: pk.bild().programm is None)
    assert not pk.bild().gestartet and "keine Verbindung" in pk.bild().meldung
    assert sim.telegramme[-1] == ("schreiben", 2002, [0])  # Schreiben ging noch
    pk.beenden()


def test_h1_programm_bricht_bei_geraetefehler_ab(tmp_path: Path) -> None:
    uhr, sim = Uhr(), Stoerbar()
    sim.status_fehler = True  # schon vor dem Start: darf das Programm nicht sofort beenden
    pk = _pk(sim, uhr, tmp_path)
    pk.befehl("programm_start", (P, tmp_path))
    _warten_bis(lambda: pk.bild().programm is None and pk.bild().messungen >= 1)
    assert "Umrichter meldet Fehler" in pk.bild().meldung and not pk.bild().gestartet
    pk.beenden()


def test_h2_stopp_nicht_bestaetigt(tmp_path: Path) -> None:
    uhr, sim = Uhr(), Stoerbar()
    pk = _pk(sim, uhr, tmp_path)
    pk.befehl("start", (25.0, tmp_path))
    _warten_bis(lambda: pk.bild().gestartet)
    sim.schreiben_kaputt = True
    pk.befehl("stopp")
    _warten_bis(lambda: pk.bild().stopp_unbestaetigt)
    assert pk.bild().gestartet  # nicht als gestoppt angezeigt
    assert "NICHT BESTÄTIGT" in pk.bild().meldung
    sim.schreiben_kaputt = False
    pk.befehl("stopp")
    _warten_bis(lambda: not pk.bild().gestartet and not pk.bild().stopp_unbestaetigt)
    pk.beenden()


def _kern(tmp_path: Path, sim: InveorSimulator | None = None, fabrik=None) -> Kern:
    einst = einstellungen.vorgaben()
    einst["pumpe"] |= {"takt_s": 0.02}
    einst["ablage"]["basis"] = str(tmp_path)
    kern = Kern(einst, simulator=True, warten=lambda s: None)
    if fabrik is not None or sim is not None:
        kern.pumpe._fabrik = fabrik or (lambda _k: sim)
    return kern


def test_m1a_start_scheitert_beim_verbinden_keine_datei(tmp_path: Path) -> None:
    def kaputt(_k: dict) -> InveorSimulator:
        raise pumpe.PumpenFehler("Port COM9 nicht geöffnet")

    kern = _kern(tmp_path, fabrik=kaputt)
    kern.befehl("pumpe_start", 20.0)
    _warten_bis(lambda: "COM9" in kern.bild().pumpe.meldung)
    assert not list((tmp_path / "Messungen" / "Pumpe").glob("*.csv"))
    kern.beenden()


def test_m1b_startfolge_scheitert_datei_zu(tmp_path: Path) -> None:
    """Scheitert die Startfolge, wird die CSV geschlossen und im Lauf mit Ende eingetragen."""
    sim = Stoerbar()
    sim.schreiben_kaputt = True
    kern = _kern(tmp_path, sim)
    kern.befehl("lauf_start", LaufWunsch("M1b", "sollwert", 20.0))
    _warten_bis(lambda: kern.bild().pumpe.datei.pfad != "" and not kern.bild().pumpe.beschaeftigt)
    assert not kern.bild().pumpe.gestartet
    kern.befehl("lauf_ende")
    _warten_bis(lambda: not kern.bild().lauf.aktiv)
    meta = json.loads((Path(kern.bild().lauf.letzter_ordner) / "lauf.json").read_text("utf-8"))
    assert meta["dateien"][0]["ende"] is not None
    kern.beenden()


def test_m2_marken_ohne_laufende_pumpe_sammeln_sich_nicht(tmp_path: Path) -> None:
    sim = InveorSimulator()
    pk = _pk(sim, Uhr(), tmp_path)
    pk.befehl("verbinden", "COM3")
    for i in range(5):
        pk.befehl("marke", f"vorher {i}")
    pk.befehl("start", (20.0, tmp_path))
    _warten_bis(lambda: pk.bild().gestartet and pk.bild().messungen >= 2)
    pk.beenden()
    text = next(tmp_path.glob("*_Pumpe.csv")).read_text("utf-8")
    assert "vorher" not in text


def test_m4_verbinden_waehrend_lauf_abgelehnt(tmp_path: Path) -> None:
    sim = InveorSimulator()
    pk = _pk(sim, Uhr(), tmp_path)
    pk.befehl("start", (20.0, tmp_path))
    _warten_bis(lambda: pk.bild().gestartet)
    pk.befehl("verbinden", "COM7")
    _warten_bis(lambda: "erst stoppen" in pk.bild().meldung)
    assert pk.bild().gestartet and pk.konfig["port"] != "COM7"
    pk.beenden()


def test_n5_nan_im_programm() -> None:
    with pytest.raises(ProgrammFehler):
        Programm((Stufe(20.0, math.nan),)).pruefen(110.0)
    with pytest.raises(ProgrammFehler):
        Programm((Stufe(math.inf, 10.0),)).pruefen(110.0)


def test_m6_und_n1_gui(qtbot, tmp_path: Path) -> None:
    """Alte Marken-Linien verschwinden; Zoom nur auf y lässt Live an."""
    pytest.importorskip("PySide6")
    import pyqtgraph as pg

    from partikel.gui.diagramm import marken_zeichnen
    from partikel.gui.fenster import Fenster

    plot = pg.PlotItem()
    vorhanden: dict = {}
    a, b = Marke(1.0, "Bediener", "a"), Marke(2.0, "Pumpe", "b")
    marken_zeichnen(plot, [a, b], vorhanden)
    assert set(vorhanden) == {a, b}
    marken_zeichnen(plot, [b], vorhanden)
    assert set(vorhanden) == {b}

    kern = _kern(tmp_path)
    f = Fenster(kern, kern.einstellungen, frage_beim_beenden=False)
    qtbot.addWidget(f)
    vb = f.uebersicht.plots["pumpe"].getViewBox()
    vb.sigRangeChangedManually.emit([False, True])
    assert f.zeit.live
    vb.sigRangeChangedManually.emit([True, False])
    assert not f.zeit.live
    kern.beenden()
