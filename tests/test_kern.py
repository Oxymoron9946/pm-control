"""Kern ohne Qt: Befehle über Warteschlange, Pumpe im eigenen Thread, Stopp beim Beenden, PM-Lauf."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from partikel import einstellungen, pumpe
from partikel.kern import Kern, PumpenKern
from partikel.pumpe import InveorSimulator


def _warten_bis(bedingung: Callable[[], bool], timeout_s: float = 5.0) -> None:
    ende = time.monotonic() + timeout_s
    while not bedingung():
        assert time.monotonic() < ende, "Zeitüberschreitung"
        time.sleep(0.02)


def _konfig(tmp_path: Path) -> dict:
    k = einstellungen.vorgaben()["pumpe"]
    return k | {"csv_ordner": str(tmp_path), "takt_s": 0.05}


def test_pumpenkern_start_messen_beenden(tmp_path: Path) -> None:
    """Start im Thread, Messungen im Takt, CSV; Beenden sendet Sollwert 0."""
    sims: list[InveorSimulator] = []

    def fabrik(k: dict) -> InveorSimulator:
        sims.append(InveorSimulator())
        return sims[-1]

    pk = PumpenKern(_konfig(tmp_path), fabrik, warten=lambda s: None)
    pk.befehl("start", 30.0)
    _warten_bis(lambda: pk.bild().gestartet and pk.bild().messungen >= 3)
    b = pk.bild()
    assert b.verbunden and b.sollwert_m3h == 30.0 and b.datei.pfad.endswith("_Pumpe.csv")
    assert "frequenz" in b.werte
    pk.befehl("setzen", 50.0)
    _warten_bis(lambda: pk.bild().sollwert_m3h == 50.0)
    pk.beenden()
    assert sims[0].telegramme[-1] == ("schreiben", 2002, [0])
    assert not pk.bild().verbunden
    assert len(Path(b.datei.pfad).read_text().splitlines()) >= 3


def test_pumpenkern_fehler_wird_meldung(tmp_path: Path) -> None:
    def fabrik(k: dict) -> InveorSimulator:
        raise OSError("COM9 gibt es nicht")

    pk = PumpenKern(_konfig(tmp_path), fabrik, warten=lambda s: None)
    pk.befehl("verbinden", "COM9")
    _warten_bis(lambda: "COM9" in pk.bild().meldung)
    assert not pk.bild().verbunden
    pk.beenden()


def test_kern_pm_lauf_sim(tmp_path: Path) -> None:
    """TSI und Grimm im Simulator: starten, TSI-Punkte, stoppen; Dateien danach zu (etwa 2 s)."""
    einst = einstellungen.vorgaben()
    einst["ablage"]["basis"] = str(tmp_path)
    kern = Kern(einst, simulator=True, warten=lambda s: None)
    kern.befehl("pm_start")
    _warten_bis(lambda: kern.bild().tsi.punkte >= 1 and kern.bild().grimm.laeuft, timeout_s=10)
    assert not kern.darf_aktualisieren()
    assert kern.bild().tsi.hinweis == ""  # verbunden, Task „Start Messung“
    kern.befehl("pm_stopp")
    _warten_bis(lambda: not (kern.bild().tsi.laeuft or kern.bild().grimm.laeuft), timeout_s=10)
    assert kern.darf_aktualisieren()
    b = kern.bild().tsi
    assert Path(b.datei.pfad).exists() and b.datei.zeilen >= 1 and b.meldung == "gestoppt"
    kern.beenden()


def test_tsi_hinweis_bei_anderem_task(tmp_path: Path) -> None:
    einst = einstellungen.vorgaben()
    einst["ablage"]["basis"] = str(tmp_path)
    einst["pm"]["task"] = "Processdata"
    kern = Kern(einst, simulator=True, warten=lambda s: None)
    kern.befehl("tsi_start")
    _warten_bis(lambda: "Start Messung" in kern.bild().tsi.hinweis)
    kern.beenden()


class _SimMitFehler(InveorSimulator):
    """Simulator, der ab einem Zeitpunkt beim Schreiben oder Lesen scheitert."""

    def __init__(self) -> None:
        super().__init__()
        self.schreib_fehler_ab: int | None = None  # Index des Schreibtelegramms
        self.lese_fehler: type[BaseException] | None = None
        self._geschrieben = 0

    def schreiben(self, adresse: int, werte: list[int]) -> None:
        self._geschrieben += 1
        if self.schreib_fehler_ab is not None and self._geschrieben == self.schreib_fehler_ab:
            raise pumpe.PumpenFehler("Timeout beim Schreiben")
        super().schreiben(adresse, werte)

    def lesen(self, adresse: int, anzahl: int) -> list[int]:
        if self.lese_fehler is not None and adresse == pumpe.REG_PROZESS:
            raise self.lese_fehler("Leitung weg")
        return super().lesen(adresse, anzahl)


def test_start_bricht_nach_freigabe_ab_sollwert_0(tmp_path: Path) -> None:
    """Review high: Fehler nach Steuerwort LAUF → Sollwert 0 trotzdem gesendet."""
    sim = _SimMitFehler()
    sim.schreib_fehler_ab = 4  # 1 Sollwert, 2 0x0FF7, 3 0x045F, 4 Sollwert → Fehler
    pk = PumpenKern(_konfig(tmp_path), lambda k: sim, warten=lambda s: None)
    pk.befehl("start", 40.0)
    _warten_bis(lambda: "Timeout" in pk.bild().meldung)
    assert not pk.bild().gestartet
    assert ("schreiben", 2002, [0]) in sim.telegramme[-2:]
    pk.beenden()


def test_unerwarteter_fehler_thread_lebt_weiter(tmp_path: Path) -> None:
    """Review high: TypeError im Takt beendet den Thread nicht; Beenden stoppt trotzdem."""
    sim = _SimMitFehler()
    pk = PumpenKern(_konfig(tmp_path), lambda k: sim, warten=lambda s: None)
    pk.befehl("start", 40.0)
    _warten_bis(lambda: pk.bild().gestartet)
    sim.lese_fehler = TypeError
    _warten_bis(lambda: pk.bild().fehler != "")
    sim.lese_fehler = None
    _warten_bis(lambda: pk.bild().messungen >= 1)
    assert pk.beenden()
    assert sim.telegramme[-1] == ("schreiben", 2002, [0])


def test_verbindungsverlust_kennzeichnet_werte(tmp_path: Path) -> None:
    sim = _SimMitFehler()
    pk = PumpenKern(_konfig(tmp_path), lambda k: sim, warten=lambda s: None)
    pk.befehl("start", 40.0)
    _warten_bis(lambda: pk.bild().messungen >= 1)
    sim.lese_fehler = pumpe.PumpenFehler
    _warten_bis(lambda: not pk.bild().kommunikation_ok)
    sim.lese_fehler = None
    _warten_bis(lambda: pk.bild().kommunikation_ok)
    pk.beenden()


def test_beenden_hat_vorrang(tmp_path: Path) -> None:
    """Wartende Startbefehle verfallen beim Beenden; am Ende Sollwert 0."""
    sim = InveorSimulator()
    pk = PumpenKern(_konfig(tmp_path), lambda k: sim, warten=lambda s: time.sleep(0.05))
    for _ in range(5):
        pk.befehl("start", 40.0)
    time.sleep(0.05)
    assert pk.beenden(timeout_s=5)
    starts = [t for t in sim.telegramme if t == ("schreiben", 2001, [pumpe.STEUERWORT_LAUF])]
    assert len(starts) <= 1
    assert sim.telegramme[-1] == ("schreiben", 2002, [0])
