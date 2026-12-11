"""Grimm-Teil und Dateien der PM-Messsoftware (PM_LOGIK.md §4, §5)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from partikel import aufzeichnung, grimm
from partikel.simulator import GrimmSimulator

ZEIT = datetime(2026, 12, 9, 14, 38, 5)
# Beispiel „Intervall 1 Minute“ aus dem Handbuchauszug im Diagramm (TSI__Datad.png), mit P-Zeile davor
BEISPIEL = (
    "P  synthetisch\r\n"
    "N_     29.0     19.2     13.6     12.0      7.0      7.2     59.2     20.6     13.8     18.5"
    "     11.3      6.3   204769\r\n"
    "C_:  204769   140529    94035    60195    35394    17221     9465     6251\r\n"
)


def test_n_zeile_teile_5_4_3_2() -> None:
    erg = grimm.auswerten(BEISPIEL, ZEIT)
    assert erg is not None
    assert erg.pm_text == ("7.0", "12.0", "13.6", "19.2")  # PM1, PM2.5, PM4, PM10
    assert erg.pm == pytest.approx((7.0, 12.0, 13.6, 19.2))
    assert erg.zeit_text == "Timestamp: 09.12.2026 14:38:05"


def test_nur_zeile_1_zaehlt() -> None:
    """L7: ohne P-Zeile steht die N-Zeile in Zeile 0 und wird nicht ausgewertet."""
    ohne_p = BEISPIEL.split("\r\n", 1)[1]
    assert grimm.auswerten(ohne_p, ZEIT) is None
    assert grimm.auswerten("", ZEIT) is None


def test_dateinamen_wie_labview(tmp_path: Path) -> None:
    tsi_d, grimm_d = aufzeichnung.dateinamen(ZEIT, tmp_path)
    assert tsi_d.name == "20261209_143805_TSI.txt"
    assert grimm_d.name == "20261209_143805_Grimm.txt"


def test_datensaetze_nur_cr(tmp_path: Path) -> None:
    pfad = tmp_path / "x_Grimm.txt"
    erg = grimm.auswerten(BEISPIEL, ZEIT)
    assert erg is not None
    satz = aufzeichnung.grimm_datensatz(erg.zeit_text, BEISPIEL, erg.pm_text)
    aufzeichnung.anhaengen(pfad, satz)
    aufzeichnung.anhaengen(pfad, satz)
    roh = pfad.read_bytes()
    assert roh.count(b"Timestamp: 09.12.2026 14:38:05\r") == 2
    assert b"PM\t7.0\t12.0\t13.6\t19.2\r" in roh
    t = aufzeichnung.tsi_datensatz(
        "Timestamp: a b", "12,12,1", ("1.000", "2.000", "3.000", "4.000")
    )
    assert t == "Timestamp: a b\r12,12,1\rCalculated PM\t1.000\t2.000\t3.000\t4.000\r"
    assert "\n" not in t


def test_verlauf_hoechstens_3600() -> None:
    v = aufzeichnung.Verlauf()
    for i in range(3605):
        v.hinzufuegen(ZEIT, (float(i), 0.0, 0.0, 0.0))
    assert len(v.punkte) == 3600 and v.punkte[0][1] == 3604.0  # neueste zuerst


def test_simulator_nach_r_je_intervall() -> None:
    t = [0.0]
    sim = GrimmSimulator(intervall_s=6.0, timeout_s=0, uhr=lambda: t[0])
    assert sim.lesen() == ""
    sim.schreiben(grimm.START_BEFEHL)
    t[0] = 5.0
    assert sim.lesen() == ""
    t[0] = 6.0
    erg = grimm.auswerten(sim.lesen(), ZEIT)
    assert erg is not None and erg.pm_text == ("7.0", "12.0", "14.1", "19.7")
