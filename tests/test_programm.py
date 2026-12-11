"""Sollwert-Programm: Prüfung, Datei, Zeitrechnung und Ablauf im Pumpen-Thread mit Kunstuhr."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import pytest

from partikel import einstellungen, pumpe
from partikel.kern import PumpenKern
from partikel.programm import Ablauf, Programm, ProgrammFehler, Stufe, laden, speichern
from partikel.pumpe import InveorSimulator

P2 = Programm((Stufe(20.0, 60.0), Stufe(40.0, 120.0)), am_ende_stoppen=True, name="Zwei")


def _warten_bis(bedingung: Callable[[], bool], timeout_s: float = 5.0) -> None:
    ende = time.monotonic() + timeout_s
    while not bedingung():
        assert time.monotonic() < ende, "Zeitüberschreitung"
        time.sleep(0.01)


def test_pruefen() -> None:
    P2.pruefen(110.0)
    for falsch in (
        Programm(()),
        Programm((Stufe(120.0, 10.0),)),
        Programm((Stufe(10.0, 0.0),)),
        Programm(tuple(Stufe(1.0, 1.0) for _ in range(51))),
    ):
        with pytest.raises(ProgrammFehler):
            falsch.pruefen(110.0)


def test_datei_hin_und_zurueck(tmp_path: Path) -> None:
    speichern(P2, tmp_path / "p.json")
    assert laden(tmp_path / "p.json") == P2
    (tmp_path / "kaputt.json").write_text("{nein", "utf-8")
    with pytest.raises(ProgrammFehler):
        laden(tmp_path / "kaputt.json")


def test_ablauf_zeitrechnung() -> None:
    a = Ablauf(P2, start=100.0)
    assert not a.faellig(159.0) and a.faellig(160.0)
    assert a.weiter(160.5) and a.stufe.sollwert_m3h == 40.0
    b = a.bild(170.0)
    assert (b.stufe, b.anzahl, b.rest_stufe_s) == (2, 2, 110.0)
    assert not a.weiter(400.0)


class Uhr:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _kern(uhr: Uhr, sim: InveorSimulator, tmp_path: Path) -> PumpenKern:
    k = einstellungen.vorgaben()["pumpe"] | {"takt_s": 0.02, "csv_ordner": str(tmp_path)}
    return PumpenKern(k, lambda _k: sim, warten=lambda s: None, uhr=uhr)


@pytest.mark.parametrize("stoppen", [True, False])
def test_programm_im_kern(tmp_path: Path, stoppen: bool) -> None:
    uhr, sim = Uhr(), InveorSimulator()
    pk = _kern(uhr, sim, tmp_path)
    prog = Programm(P2.stufen, am_ende_stoppen=stoppen)
    pk.befehl("programm_start", (prog, tmp_path))
    _warten_bis(lambda: pk.bild().programm is not None)
    assert pk.bild().sollwert_m3h == 20.0 and pk.bild().gestartet
    uhr.t = 61.0
    _warten_bis(lambda: pk.bild().programm is not None and pk.bild().programm.stufe == 2)
    assert pk.bild().sollwert_m3h == 40.0
    assert ("schreiben", 2002, [int(40 * 4.56)]) in sim.telegramme
    uhr.t = 200.0
    _warten_bis(lambda: pk.bild().programm is None)
    assert pk.bild().gestartet is (not stoppen)
    assert pk.bild().sollwert_m3h == (0.0 if stoppen else 40.0)
    pk.beenden()


def test_abbrechen_und_stopp(tmp_path: Path) -> None:
    uhr, sim = Uhr(), InveorSimulator()
    pk = _kern(uhr, sim, tmp_path)
    pk.befehl("programm_start", (P2, tmp_path))
    _warten_bis(lambda: pk.bild().programm is not None)
    pk.befehl("setzen", 55.0)  # während des Programms gesperrt
    _warten_bis(lambda: "Programm läuft" in pk.bild().meldung)
    pk.befehl("programm_abbrechen")
    _warten_bis(lambda: pk.bild().programm is None)
    assert pk.bild().gestartet and pk.bild().sollwert_m3h == 20.0  # Sollwert bleibt
    pk.befehl("programm_start", (P2, tmp_path))
    _warten_bis(lambda: pk.bild().programm is not None)
    pk.befehl("stopp")
    _warten_bis(lambda: not pk.bild().gestartet)
    assert pk.bild().programm is None
    pk.beenden()


def test_fehler_beim_stufenwechsel_stoppt(tmp_path: Path) -> None:
    class Bricht(InveorSimulator):
        brechen = False

        def schreiben(self, adresse: int, werte: list[int]) -> None:
            if self.brechen and adresse == pumpe.REG_SOLLWERT and werte[0] != 0:
                raise pumpe.PumpenFehler("Timeout")
            super().schreiben(adresse, werte)

    uhr, sim = Uhr(), Bricht()
    pk = _kern(uhr, sim, tmp_path)
    pk.befehl("programm_start", (P2, tmp_path))
    _warten_bis(lambda: pk.bild().programm is not None)
    sim.brechen = True
    uhr.t = 61.0
    _warten_bis(lambda: pk.bild().programm is None)
    assert not pk.bild().gestartet and sim.telegramme[-1] == ("schreiben", 2002, [0])
    pk.beenden()
