"""Fehlerpfade aus dem Architektur-Review von 0.3.0 (H1, H2, M3, M4, M5, N12)."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import pytest

from partikel import einstellungen, lauf, orte, pumpe
from partikel.kern import Kern, LaufWunsch, MarkenWunsch
from partikel.programm import Programm, Stufe
from partikel.pumpe import InveorSimulator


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


class Stoerbar(InveorSimulator):
    schreiben_kaputt = False

    def schreiben(self, adresse: int, werte: list[int]) -> None:
        if self.schreiben_kaputt:
            raise pumpe.PumpenFehler("Timeout")
        super().schreiben(adresse, werte)


def _kern(tmp_path: Path, sim: InveorSimulator | None = None, uhr: Uhr | None = None) -> Kern:
    einst = einstellungen.vorgaben()
    einst["pumpe"] |= {"takt_s": 0.02}
    einst["pm"] |= {"warten_ms": 20}
    einst["ablage"]["basis"] = str(tmp_path)
    kern = Kern(einst, simulator=True, warten=lambda s: None, uhr=uhr or time.monotonic)
    if sim is not None:
        kern.pumpe._fabrik = lambda _k: sim
    return kern


def test_h1_lauf_json_gesperrt_geraet_endet_sauber(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scheitert lauf.json (Windows: Scanner, OneDrive), läuft und endet die Messung trotzdem."""
    kern = _kern(tmp_path)
    kern.befehl("lauf_start", LaufWunsch("H1", tsi=True))
    _warten_bis(lambda: kern.bild().tsi.punkte >= 1)
    echt = orte.atomar_schreiben

    def gesperrt(pfad: Path, daten: bytes) -> None:
        if pfad.name == "lauf.json":
            raise PermissionError(13, "gesperrt")
        echt(pfad, daten)

    monkeypatch.setattr(orte, "atomar_schreiben", gesperrt)
    kern.befehl("tsi_stopp")
    _warten_bis(lambda: not kern.bild().tsi.laeuft and kern.bild().tsi.meldung == "gestoppt")
    kern.befehl("tsi_start")  # Port frei, Thread lebt: neuer Start geht
    _warten_bis(lambda: kern.bild().tsi.laeuft and kern.bild().tsi.sitzung == 2)
    monkeypatch.setattr(orte, "atomar_schreiben", echt)
    kern.befehl("lauf_ende")
    _warten_bis(lambda: not kern.bild().lauf.aktiv)
    import json

    meta = json.loads((Path(kern.bild().lauf.letzter_ordner) / "lauf.json").read_text("utf-8"))
    assert len(meta["dateien"]) == 2 and meta["ende"]  # nachgeholt
    kern.beenden()


def test_h2_lauf_schliessen_scheitert_zustand_frei(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kern = _kern(tmp_path)
    kern.befehl("lauf_start", LaufWunsch("H2", grimm=True))
    _warten_bis(lambda: kern.bild().grimm.laeuft)

    def kaputt(self: lauf.Messlauf) -> None:
        raise OSError("Platte voll")

    monkeypatch.setattr(lauf.Messlauf, "schliessen", kaputt)
    kern.befehl("lauf_ende")
    _warten_bis(lambda: not kern.bild().lauf.aktiv and not kern.bild().lauf.endet)
    assert "Lauf schließen" in kern.bild().lauf.meldung
    assert kern.darf_aktualisieren()
    kern.beenden()


def test_m3_lauf_ende_direkt_nach_start_stoppt_pumpe(tmp_path: Path) -> None:
    sim = InveorSimulator()
    kern = _kern(tmp_path, sim)
    kern.befehl("lauf_start", LaufWunsch("M3", "sollwert", 30.0))
    kern.befehl("lauf_ende")  # Start steht evtl. noch in der Warteschlange
    _warten_bis(lambda: not kern.bild().lauf.aktiv)
    time.sleep(0.1)
    assert not kern.bild().pumpe.gestartet
    assert [t for t in sim.telegramme if t[:2] == ("schreiben", 2002)][-1][2] == [0]
    kern.beenden()


def test_m4_m5_programmende_stopp_scheitert_wird_wiederholt(tmp_path: Path) -> None:
    """Stopp am Programmende scheitert: Meldung, Lauf endet trotzdem, Sollwert 0 wird wiederholt."""
    uhr, sim = Uhr(), Stoerbar()
    kern = _kern(tmp_path, sim, uhr)
    prog = Programm((Stufe(20.0, 10.0),), am_ende_stoppen=True)
    kern.befehl("lauf_start", LaufWunsch("M4", "programm", programm=prog, ende_mit_programm=True))
    _warten_bis(lambda: kern.bild().pumpe.programm is not None)
    sim.schreiben_kaputt = True
    uhr.t = 11.0
    _warten_bis(lambda: kern.bild().pumpe.stopp_unbestaetigt)
    assert kern.bild().pumpe.gestartet  # nicht als gestoppt angezeigt
    _warten_bis(lambda: kern.bild().lauf.endet or not kern.bild().lauf.aktiv)  # programm_ende kam
    assert any("NICHT bestätigt" in m.text for m in kern.bild().lauf.marken)
    sim.schreiben_kaputt = False  # Leitung wieder da: Wiederholung im Takt bestätigt den Stopp
    _warten_bis(
        lambda: not kern.bild().pumpe.stopp_unbestaetigt and not kern.bild().pumpe.gestartet
    )
    _warten_bis(lambda: not kern.bild().lauf.aktiv)
    assert [t for t in sim.telegramme if t[:2] == ("schreiben", 2002)][-1][2] == [0]
    kern.beenden()


def test_n12_marke_mit_unsinniger_zeit(tmp_path: Path) -> None:
    kern = _kern(tmp_path)
    kern.befehl("marke", MarkenWunsch("weit weg", 0.0, "uebersicht.pumpe", 1.0))
    m = kern.bild().lauf.marken[-1]
    assert abs(m.zeit - time.time()) < 5
    kern.beenden()
