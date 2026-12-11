"""Lauf der PM-Messsoftware gegen beide Simulatoren (Verdrahtung, Dateien)."""

from __future__ import annotations

from pathlib import Path

from partikel import pm, tsi
from partikel.simulator import GrimmSimulator, TsiSimulator


def test_lauf_start_messung_schreibt_beide_dateien(tmp_path: Path) -> None:
    """Etwa 1 s: 5 Durchläufe mit TCP-Timeouts von 0,2 s."""
    with TsiSimulator() as sim:
        e = pm.Einstellungen.aus_vorgaben(
            task="Start Messung", ordner=tmp_path, tsi_adresse="127.0.0.1", tsi_port=sim.port
        )
        e.warten_ms = 0
        g = GrimmSimulator(intervall_s=0.0, timeout_s=0)
        lauf = pm.Lauf(e, tsi.TsiTcp(e.tsi_adresse, e.tsi_port), g)
        ds = [lauf.schritt() for _ in range(5)]
        lauf.schliessen()
    assert g.geschrieben == ["R\r"]
    assert [d.befehl for d in ds[:3]] == [
        tsi.TsiBefehl.STOP_MESSUNG,
        tsi.TsiBefehl.START_MESSUNG,
        tsi.TsiBefehl.MESSDATEN,
    ]
    assert sim.befehle == ["MSTOP", "MSTART", "RMBINS", "RMBINS", "RMBINS"]
    assert len(lauf.verlauf_tsi.punkte) == 3
    inhalt = lauf.datei_tsi.read_bytes()
    assert inhalt.count(b"Calculated PM\t0.600\t1.000\t1.200\t1.700\r") == 3
    assert lauf.datei_grimm.read_bytes().count(b"PM\t7.0\t12.0\t14.1\t19.7\r") == 5
    assert lauf.datei_tsi.parent == tmp_path


def test_vorgaben_wie_frontpanel() -> None:
    v = pm.vorgaben()
    assert (v["tsi_adresse"], v["tsi_port"], v["grimm_port"]) == ("169.254.19.49", 3602, "COM5")
    assert v["zykluszeit_s"] == 30.0 and v["task"] == "Processdata"


def test_cli_sim(tmp_path: Path) -> None:
    """Etwa 1,5 s: 3 Durchläufe, der Grimm-Simulator wartet wie VISA 0,5 s je Lesen."""
    rc = pm.main(["--sim", "--task", "Start Messung", "--durchlaeufe", "3", "--out", str(tmp_path)])
    assert rc == 0
    assert len(list(tmp_path.glob("*_TSI.txt"))) == 1
