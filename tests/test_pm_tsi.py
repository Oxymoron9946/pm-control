"""TSI-Teil der PM-Messsoftware gegen die Logik von TSI_Data.vi / TSI_ReadValues.vi (PM_LOGIK.md)."""

from __future__ import annotations

from datetime import datetime

import pytest

from partikel import tsi
from partikel.simulator import TsiSimulator, tsi_messdaten
from partikel.tsi import TsiBefehl

ZEIT = datetime(2026, 12, 9, 14, 38, 5)


class Uhr:
    """Steuerbare Uhr für ElapsedTime."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_befehlstexte_wie_case_n1051() -> None:
    assert len(tsi.BEFEHLSTEXTE) == 11
    assert tsi.BEFEHLSTEXTE[TsiBefehl.MESSDATEN] == "RMBINS"  # L1
    assert tsi.BEFEHLSTEXTE[TsiBefehl.PROCESSDATA] == "RMUNITMEAS"
    assert tsi.task_aus_name("Start Messung") is TsiBefehl.START_MESSUNG
    with pytest.raises(ValueError):
        tsi.task_aus_name("gibt es nicht")


def test_befehlswahl_start_messung_mit_zyklus() -> None:
    """Stop, Start, dann Messdaten; nach Ablauf der Zykluszeit wieder Stop, Start (§2.3, L9)."""
    uhr = Uhr()
    wahl = tsi.Befehlswahl(tsi.ElapsedTime(30.0, uhr))
    folge = []
    for t in (0, 1, 2, 3, 30, 31, 32, 33):
        uhr.t = t
        folge.append(wahl.naechster(TsiBefehl.START_MESSUNG))
    S, A, M = TsiBefehl.STOP_MESSUNG, TsiBefehl.START_MESSUNG, TsiBefehl.MESSDATEN
    assert folge == [S, A, M, M, M, S, A, M]


def test_befehlswahl_anderer_task_jeder_durchlauf() -> None:
    wahl = tsi.Befehlswahl(tsi.ElapsedTime(30.0, Uhr()))
    assert [wahl.naechster(TsiBefehl.STATUS) for _ in range(3)] == [TsiBefehl.STATUS] * 3


def test_pm_summen_6_10_12_17() -> None:
    werte = [float(i + 1) for i in range(17)]
    assert tsi.pm_aus_bins(werte) == (21.0, 55.0, 78.0, 153.0)  # Handrechnung Σ1..n


def test_auswertung_dm_zeile() -> None:
    a = tsi.TsiAuswertung()
    erg = a.auswerten(tsi_messdaten(7).strip(), ZEIT)
    assert erg.gueltig and not erg.set_end
    assert erg.pm == pytest.approx((0.6, 1.0, 1.2, 1.7))
    assert erg.pm_text == ("0.600", "1.000", "1.200", "1.700")
    assert erg.zeit_text == "Timestamp: 09.12.2026 14:38:05"


def test_auswertung_0_0_0_behaelt_alte_texte() -> None:
    """L6: bei „0,0,0“ PM = −1, Textwerte vom vorigen Aufruf."""
    a = tsi.TsiAuswertung()
    a.auswerten(tsi_messdaten(1).strip(), ZEIT)
    erg = a.auswerten("0,0,0", ZEIT)
    assert erg.pm == (-1.0, -1.0, -1.0, -1.0) and not erg.gueltig
    assert erg.pm_text == ("0.600", "1.000", "1.200", "1.700")


def test_auswertung_set_end_beendet_zeilen() -> None:
    erg = tsi.TsiAuswertung().auswerten("5,5,1\n0,0,1\n1,2,3", ZEIT)
    assert erg.set_end and erg.zeilen == ["5,5,1", "0,0,1"]


def test_auswerten_noetig() -> None:
    assert tsi.auswerten_noetig(TsiBefehl.MESSDATEN, "12,12,1")
    assert not tsi.auswerten_noetig(TsiBefehl.MESSDATEN, "0,0,0")
    assert not tsi.auswerten_noetig(TsiBefehl.STATUS, "12,12,1")
    assert tsi.auswerten_noetig(TsiBefehl.MESSDATEN, "")  # leere Antwort wird ausgewertet (L10)


def test_tcp_gegen_simulator() -> None:
    """Befehl + CR senden, Antwort bis 200 ms Stille lesen."""
    with TsiSimulator() as sim:
        v = tsi.TsiTcp("127.0.0.1", sim.port)
        assert v.senden("MSTART") == len("MSTART\r")
        assert v.lesen() == "OK\r\n"
        v.senden("RMBINS")
        antwort = v.lesen()
        v.schliessen()
    assert sim.befehle == ["MSTART", "RMBINS"]
    assert antwort == tsi_messdaten(1)
    assert len(antwort) > 50  # mehrere 50-Byte-Stücke


def test_tcp_ohne_gegenstelle_laeuft_weiter() -> None:
    """L8: gescheiterter Aufbau → senden/lesen ohne Wirkung."""
    with TsiSimulator() as sim:
        port = sim.port
    v = tsi.TsiTcp("127.0.0.1", port, aufbau_timeout_s=0.5)
    assert not v.verbunden
    assert v.senden("MSTART") == 0 and v.lesen() == ""
