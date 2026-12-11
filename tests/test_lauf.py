"""Ablage je Gerät, Marken und ausdrücklicher Lauf: allein und über den Kern im Simulator."""

from __future__ import annotations

import csv
import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from partikel import einstellungen
from partikel.kern import Kern, LaufWunsch, MarkenWunsch
from partikel.lauf import Ablage, LaufOptionen, Marke, Markenbuch, Messlauf, bereinigen
from partikel.programm import Programm, Stufe


def _warten_bis(bedingung: Callable[[], bool], timeout_s: float = 10.0) -> None:
    ende = time.monotonic() + timeout_s
    while not bedingung():
        assert time.monotonic() < ende, "Zeitüberschreitung"
        time.sleep(0.02)


class Uhr:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_bereinigen() -> None:
    assert bereinigen("  Filter A/B: 2. Test ") == "Filter_AB_2_Test"
    assert bereinigen("../../etc") == "etc"


def test_ablage_dateinamen(tmp_path: Path) -> None:
    a = Ablage(tmp_path)
    t = datetime(2026, 12, 11, 14, 2, 3)
    p = a.datei("TSI", t, "Filter A", "Probe 1")
    assert p == tmp_path / "Messungen" / "TSI" / "20261211_140203_Filter_A_Probe_1_TSI.txt"
    p.touch()
    assert a.datei("TSI", t, "Filter A", "Probe 1").name.endswith("_TSI_2.txt")  # gleiche Sekunde
    assert a.datei("Pumpe", t).name == "20261211_140203_Pumpe.csv"


def test_messlauf_json_marken(tmp_path: Path) -> None:
    a = Ablage(tmp_path)
    lauf = Messlauf(a, "Filtertest", optionen=LaufOptionen(tsi=True), start=datetime(2026, 12, 11))
    assert lauf.ordner == tmp_path / "Läufe" / "20261211_000000_Filtertest"
    lauf.marke(Marke(1.0e9, "Bediener", "Filter gewechselt; neu", "bediener", "pm.tsi", 12.5))
    lauf.datei_eroeffnet("TSI", "x_TSI.txt")
    lauf.datei_geschlossen("x_TSI.txt", 7)
    lauf.schliessen()
    zeilen = list(csv.reader((lauf.ordner / "marken.csv").open(encoding="utf-8"), delimiter=";"))
    assert zeilen[0] == ["zeit", "quelle", "art", "text", "diagramm", "y", "gesetzt_um"]
    assert zeilen[1][1:6] == ["Bediener", "bediener", "Filter gewechselt; neu", "pm.tsi", "12.5"]
    meta = json.loads((lauf.ordner / "lauf.json").read_text("utf-8"))
    assert meta["ende"] and meta["optionen"]["tsi"] and meta["name"] == "Filtertest"
    assert meta["dateien"][0] | {"start": "", "ende": ""} == {
        "geraet": "TSI",
        "datei": "x_TSI.txt",
        "start": "",
        "ende": "",
        "datensaetze": 7,
    }


def test_markenbuch_je_tag(tmp_path: Path) -> None:
    buch = Markenbuch(Ablage(tmp_path))
    t1 = datetime(2026, 12, 11, 23, 59).timestamp()
    t2 = datetime(2026, 12, 12, 0, 1).timestamp()
    buch.eintragen(Marke(t1, "Pumpe", "Start", "start", gesetzt=t1))
    buch.eintragen(Marke(t2, "Pumpe", "Stopp", "stopp", gesetzt=t2))
    buch.schliessen()
    ordner = tmp_path / "Messungen" / "Marken"
    assert sorted(p.name for p in ordner.iterdir()) == [
        "2026-12-11_marken.csv",
        "2026-12-12_marken.csv",
    ]


def _kern(tmp_path: Path, uhr: Uhr | None = None) -> Kern:
    einst = einstellungen.vorgaben()
    einst["pumpe"] |= {"takt_s": 0.02}
    einst["pm"] |= {"warten_ms": 20}
    einst["ablage"]["basis"] = str(tmp_path)
    return Kern(einst, simulator=True, warten=lambda s: None, uhr=uhr or time.monotonic)


def _lauf_json(kern: Kern) -> dict:
    ordner = Path(kern.bild().lauf.letzter_ordner)
    return json.loads((ordner / "lauf.json").read_text("utf-8"))


def test_lauf_mit_allen_geraeten(tmp_path: Path) -> None:
    """Lauf startet Pumpe, TSI, Grimm; Dateien in den Geräteordnern, Liste in lauf.json (~2 s)."""
    kern = _kern(tmp_path)
    kern.befehl("lauf_start", LaufWunsch("Filter A", "sollwert", 25.0, tsi=True, grimm=True))
    _warten_bis(
        lambda: (
            kern.bild().pumpe.gestartet and kern.bild().tsi.punkte >= 1 and kern.bild().grimm.laeuft
        )
    )
    b = kern.bild()
    assert b.lauf.aktiv and b.lauf.name == "Filter A" and not kern.darf_aktualisieren()
    assert {g for g, _ in b.lauf.dateien} == {"Pumpe", "TSI", "Grimm"}
    kern.befehl("marke", MarkenWunsch("Filter gewechselt", time.time() - 10, "uebersicht.tsi", 3.0))
    n = kern.bild().pumpe.messungen
    _warten_bis(lambda: kern.bild().pumpe.messungen >= n + 3)
    kern.befehl("lauf_ende")
    _warten_bis(lambda: not kern.bild().lauf.aktiv)
    b = kern.bild()
    assert not (b.pumpe.gestartet or b.tsi.laeuft or b.grimm.laeuft)
    meta = _lauf_json(kern)
    assert meta["ende"] and all(d["ende"] for d in meta["dateien"])
    for geraet in ("Pumpe", "TSI", "Grimm"):
        dateien = list((tmp_path / "Messungen" / geraet).iterdir())
        assert len(dateien) == 1 and "_Filter_A_" in dateien[0].name
    tsi_daten = next((tmp_path / "Messungen" / "TSI").iterdir()).read_bytes()
    assert b"Calculated PM" in tsi_daten  # Task „Start Messung“ ist Vorgabe der App
    marken = (Path(b.lauf.letzter_ordner) / "marken.csv").read_text("utf-8")
    assert "Lauf Filter A · Start" in marken and "Filter gewechselt" in marken
    assert "uebersicht.tsi;3" in marken
    pumpe_csv = next((tmp_path / "Messungen" / "Pumpe").iterdir()).read_text("utf-8")
    assert "Bediener: Filter gewechselt @" in pumpe_csv  # in die Vergangenheit gesetzt
    kern.beenden()


def test_geraet_im_lauf_neu_starten_gibt_zwei_dateien(tmp_path: Path) -> None:
    kern = _kern(tmp_path)
    kern.befehl("lauf_start", LaufWunsch("L", tsi=True))
    _warten_bis(lambda: kern.bild().tsi.punkte >= 1)
    kern.befehl("tsi_stopp")
    _warten_bis(lambda: not kern.bild().tsi.laeuft)
    sitzung = kern.bild().tsi.sitzung
    kern.befehl("tsi_start", "zweite")
    _warten_bis(lambda: kern.bild().tsi.sitzung == sitzung + 1 and kern.bild().tsi.laeuft)
    kern.befehl("lauf_ende")
    _warten_bis(lambda: not kern.bild().lauf.aktiv)
    namen = sorted(p.name for p in (tmp_path / "Messungen" / "TSI").iterdir())
    assert len(namen) == 2 and namen[1].endswith("_L_zweite_TSI.txt")
    assert len(_lauf_json(kern)["dateien"]) == 2
    kern.beenden()


def test_einzelmessung_ohne_lauf(tmp_path: Path) -> None:
    kern = _kern(tmp_path)
    kern.befehl("grimm_start", "Nullmessung")
    _warten_bis(lambda: kern.bild().grimm.laeuft)
    assert not kern.bild().lauf.aktiv
    kern.befehl("grimm_stopp")
    _warten_bis(lambda: not kern.bild().grimm.laeuft)
    (datei,) = (tmp_path / "Messungen" / "Grimm").iterdir()
    assert datei.name.endswith("_Nullmessung_Grimm.txt")
    assert not (tmp_path / "Läufe").exists()
    assert (tmp_path / "Messungen" / "Marken").is_dir()
    kern.beenden()


def test_lauf_endet_mit_programm(tmp_path: Path) -> None:
    uhr = Uhr()
    kern = _kern(tmp_path, uhr)
    prog = Programm((Stufe(20.0, 60.0),), am_ende_stoppen=False)
    kern.befehl("lauf_start", LaufWunsch("P", "programm", programm=prog, ende_mit_programm=True))
    _warten_bis(lambda: kern.bild().pumpe.programm is not None)
    uhr.t = 61.0
    _warten_bis(lambda: not kern.bild().lauf.aktiv and kern.bild().lauf.letzter_ordner != "")
    assert not kern.bild().pumpe.gestartet  # Lauf-Ende stoppt die Pumpe, obwohl das Programm hält
    assert _lauf_json(kern)["programme"][0]["stufen"]
    kern.beenden()


def test_lauf_nicht_mit_belegtem_geraet(tmp_path: Path) -> None:
    kern = _kern(tmp_path)
    kern.befehl("tsi_start")
    _warten_bis(lambda: kern.bild().tsi.laeuft)
    kern.befehl("lauf_start", LaufWunsch("X", tsi=True))
    assert not kern.bild().lauf.aktiv and "TSI" in kern.bild().lauf.meldung
    kern.befehl("lauf_start", LaufWunsch("X"))
    assert "Kein Gerät" in kern.bild().lauf.meldung
    kern.beenden()
