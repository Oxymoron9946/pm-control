"""Pumpe (INVEOR): Startfolge wie frequency_converter.py, Umrechnungen nach Handbuch, Simulator, CSV."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from partikel import pumpe
from partikel.pumpe import InveorSimulator, Pumpe


class Uhr:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _pumpe(uhr: Uhr | None = None, **kw: object) -> tuple[Pumpe, InveorSimulator]:
    sim = InveorSimulator(uhr=uhr or Uhr())
    return Pumpe(sim, warten=lambda s: None, **kw), sim  # type: ignore[arg-type]


def test_startfolge_wie_skript() -> None:
    """Sollwert, Statuswort, 0x0FF7, 0x045F, Sollwert (set_initial_frequency)."""
    p, sim = _pumpe()
    p.start(40.0)
    assert sim.telegramme == [
        ("schreiben", 2002, [182]),  # int(40 × 4,56)
        ("lesen", 1999, [1]),
        ("schreiben", 2001, [0x0FF7]),
        ("schreiben", 2001, [0x045F]),
        ("schreiben", 2002, [182]),
    ]
    assert sim.sollwert == 182 and p.gestartet


def test_sollwert_grenzen() -> None:
    assert pumpe.sollwert_register(110.0, 4.56, 110.0) == 501  # 50,1 Hz
    with pytest.raises(ValueError):
        pumpe.sollwert_register(111.0, 4.56, 110.0)
    with pytest.raises(ValueError):
        pumpe.sollwert_register(-1.0, 4.56, 110.0)


def test_umrechnen_handrechnung() -> None:
    """INT16 / 2¹⁵ × Maximum; Spannung 1000 V, Drehzahl 20000 (berichtigt), Luftstrom × 11,55."""
    r = [0] * pumpe.ANZAHL_PROZESS
    r[0] = 4096  # 4096/32768 × 400 = 50 Hz
    r[1] = 7536  # 7536/32768 × 1000 = 229,98 V
    r[16] = 16384  # 5 V → 57,75 m³/h
    r[30] = 4915  # 4915/32768 × 20000 = 2999,9 1/min
    r[3] = 65536 - 3277  # −3277 → −20,0 °C
    w = pumpe.umrechnen(r, 11.55)
    assert w["frequenz"] == pytest.approx(50.0)
    assert w["spannung"] == pytest.approx(229.98, abs=0.01)
    assert w["analogeingang_1"] == pytest.approx(5.0)
    assert w["luftstrom"] == pytest.approx(57.75)
    assert w["drehzahl"] == pytest.approx(2999.9, abs=0.1)
    assert w["igbt_temperatur"] == pytest.approx(-20.0, abs=0.01)


def test_simulator_rampe_und_stopp() -> None:
    uhr = Uhr()
    p, _ = _pumpe(uhr)
    p.start(40.0)
    for t in range(1, 4):
        uhr.t = float(t)
        m = p.messen()
    assert m.werte["frequenz"] == pytest.approx(18.2, abs=0.05)  # 182 × 0,1 Hz, Rampe 10 Hz/s
    assert m.werte["luftstrom"] == pytest.approx(80 * 18.2 / 50, rel=1e-3)
    p.stopp()
    uhr.t = 10.0
    assert p.messen().werte["frequenz"] == pytest.approx(0.0, abs=0.01)


def test_sollwert_ohne_freigabe_verworfen() -> None:
    """[MB S. 21]: Sollwert gilt erst mit Bit 6 und 10 im Steuerwort."""
    p, sim = _pumpe()
    p.setzen(40.0)
    assert sim.sollwert == 0


def test_bus_timeout_im_simulator() -> None:
    uhr = Uhr()
    p, sim = _pumpe(uhr)
    p.start(40.0)
    uhr.t = 7.0  # > 5 s ohne Telegramm
    m = p.messen()
    assert m.werte["fehlerwort"] == 1 << InveorSimulator.FEHLERBIT_SIM and sim.steuerwort == 0
    assert "Fehler aktiv" in pumpe.status_texte(m.statuswort)


def test_stopp_steuerwort_optional() -> None:
    p, sim = _pumpe(stopp_steuerwort=True)
    p.start(10.0)
    p.stopp()
    assert sim.telegramme[-2:] == [("schreiben", 2002, [0]), ("schreiben", 2001, [0x045E])]


def test_csv_kopf_passt_zu_zeilen(tmp_path: Path) -> None:
    p, _ = _pumpe()
    log = pumpe.CsvProtokoll(tmp_path / "20261211_140000_Pumpe.csv")
    p.start(20.0)
    log.schreiben(p.messen(), p.sollwert_m3h)
    log.schliessen()
    zeilen = list(csv.reader(log.pfad.open(encoding="utf-8")))
    assert len(zeilen) == 2 and len(zeilen[0]) == len(zeilen[1]) == len(pumpe.CSV_KOPF)
    assert log.schreiber.zeilen == 1


def test_status_texte_und_fehlerbits() -> None:
    """Statuswort nach [MB S. 16, Tab. 3]; Fehlerwörter bitkodiert."""
    assert pumpe.status_texte(0x0237) == ["einschaltbereit", "betriebsbereit", "läuft", "Feldbus"]
    assert pumpe.status_texte(0x0008) == [
        "nicht einschaltbereit",
        "nicht betriebsbereit",
        "Fehler aktiv",
        "AUS 2 aktiv",
        "Schnellhalt aktiv",
        "nicht über Feldbus",
    ]
    werte = {"fehlerwort": float(0b100001), "fehler_leist_high": float(0x8000)}
    assert pumpe.fehler_bits(werte) == {1041: [0, 5], 1044: [15]}
    assert pumpe.fehler_bits({}) == {}
    assert pumpe.ANZAHL_PROZESS == 46 and pumpe.CSV_KOPF[-1] == "marke"


def test_status_kurz_ein_zustand() -> None:
    """Ein Zustand nach Vorrang statt aller Bits (Rückmeldung des Nutzers 2026-12-11)."""
    assert pumpe.status_kurz(0x0237) == ("läuft", "ok")  # einschaltbereit, betriebsbereit, läuft
    assert pumpe.status_kurz(0x0237 | 1 << 10) == ("läuft · Soll erreicht", "ok")
    assert pumpe.status_kurz(0x0233) == ("bereit", "neutral")
    assert pumpe.status_kurz(0x0237 | 1 << 3) == ("Fehler", "alarm")
    assert pumpe.status_kurz(0x0237 | 1 << 7) == ("Warnung", "warnung")
    assert pumpe.status_kurz(0x0037) == ("läuft · kein Feldbus", "warnung")
    assert "✓ Bit 2: läuft" in pumpe.status_tabelle(0x0237)
