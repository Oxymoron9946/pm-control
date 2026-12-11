"""PM-Messsoftware: Hauptschleife wie `TSI_Data.vi` und Kommandozeile.

    python -m partikel.pm --sim --task "Start Messung" --dauer 10 --out /tmp/out/partikel-pm/lauf
    python -m partikel.pm --task "Start Messung" --grimm-port COM5 --out C:\\temp      (am Stand)

Ablauf je Durchlauf (`partikel/docs/PM_LOGIK.md` §2.2): Befehl wählen und senden, TSI-Antwort lesen,
bei „Messdaten“ auswerten und in die TSI-Datei schreiben; parallel den Grimm lesen und bei einer
N-Zeile in die Grimm-Datei schreiben; dazu 50 ms warten. Beenden mit Strg+C, `--dauer` oder
`--durchlaeufe`.

Bewusste Abweichungen vom LabVIEW-Original
------------------------------------------
* Kein Graph; der Verlauf (je Gerät höchstens 3600 Punkte) steht in `Lauf.verlauf_tsi`/`verlauf_grimm`.
* Zielordner, serielle Einstellungen und Datumsformat sind Parameter (Original: `C:\\temp\\`, VISA/MAX,
  Windows-Ländereinstellung).
* TSI und Grimm laufen je Durchlauf in zwei Threads, wie die parallelen Zweige in LabVIEW.
* Die Zweige sind eigene Klassen (`TsiSchleife`, `GrimmSchleife`); die App startet sie getrennt
  (`partikel.kern_pm`), dort wartet der TSI-Takt nicht mehr auf das Lesen des Grimm.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, fields
from datetime import datetime
from functools import partial
from importlib.resources import files
from pathlib import Path
from typing import Any

from partikel import aufzeichnung, grimm, tsi
from partikel.labview import trim_whitespace

log = logging.getLogger(__name__)


def vorgaben() -> dict[str, Any]:
    """Vorgaben aus `daten/pm_vorgaben.toml` (Frontpanel von `TSI_Data.vi`)."""
    return tomllib.loads(files("partikel").joinpath("daten/pm_vorgaben.toml").read_text("utf-8"))


@dataclass
class Einstellungen:
    """Einstellungen eines Laufs; Vorgaben in `daten/pm_vorgaben.toml`."""

    tsi_adresse: str
    tsi_port: int
    grimm_port: str
    task: str
    zykluszeit_s: float
    ordner: Path
    warten_ms: int
    grimm_baudrate: int
    datum_format: str
    zeit_format: str
    messdaten_befehl: str

    @classmethod
    def aus_vorgaben(cls, **ueberschreiben: Any) -> Einstellungen:
        werte = vorgaben() | {k: v for k, v in ueberschreiben.items() if v is not None}
        werte["ordner"] = Path(werte["ordner"])
        return cls(**{f.name: werte[f.name] for f in fields(cls)})

    @classmethod
    def felder(cls) -> list[str]:
        """Namen der Einstellungen (für Oberfläche und Kern)."""
        return [f.name for f in fields(cls)]


@dataclass
class Durchlauf:
    """Ergebnis eines Durchlaufs (für Anzeige und Tests)."""

    befehl: tsi.TsiBefehl
    bytes_geschrieben: int
    tsi_antwort: str
    tsi: tsi.TsiErgebnis | None
    grimm_text: str
    grimm: grimm.GrimmErgebnis | None


@dataclass
class TsiSchleife:
    """TSI-Zweig der Hauptschleife (Befehl wählen, senden, lesen, auswerten, schreiben).

    `ausgabe(text)` hängt einen Datensatz an die TSI-Datei an (CLI: `aufzeichnung.anhaengen`, App:
    `datei.Schreiber`).
    """

    einstellungen: Einstellungen
    verbindung: tsi.TsiVerbindung
    ausgabe: Callable[[str], Any]
    verlauf: aufzeichnung.Verlauf = field(default_factory=aufzeichnung.Verlauf)

    def __post_init__(self) -> None:
        e = self.einstellungen
        self.task = tsi.task_aus_name(e.task)
        self.wahl = tsi.Befehlswahl(tsi.ElapsedTime(e.zykluszeit_s))
        self.auswertung = tsi.TsiAuswertung(e.datum_format, e.zeit_format)
        self.befehlstexte = tsi.BEFEHLSTEXTE | {tsi.TsiBefehl.MESSDATEN: e.messdaten_befehl}

    def schritt(self) -> tuple[tsi.TsiBefehl, int, str, tsi.TsiErgebnis | None]:
        """Ein TSI-Durchlauf: (Befehl, gesendete Byte, Antwort, Ergebnis oder None)."""
        befehl = self.wahl.naechster(self.task)
        n = self.verbindung.senden(self.befehlstexte[befehl])
        antwort = trim_whitespace(self.verbindung.lesen())
        if not tsi.auswerten_noetig(befehl, antwort):
            return befehl, n, antwort, None
        erg = self.auswertung.auswerten(antwort)
        self.ausgabe(aufzeichnung.tsi_datensatz(erg.zeit_text, antwort, erg.pm_text))
        if erg.gueltig:
            self.verlauf.hinzufuegen(erg.zeit, erg.pm)
        return befehl, n, antwort, erg


@dataclass
class GrimmSchleife:
    """Grimm-Zweig der Hauptschleife; sendet beim Anlegen den Startbefehl (wie N-Zweig vor der Schleife)."""

    einstellungen: Einstellungen
    verbindung: grimm.GrimmVerbindung
    ausgabe: Callable[[str], Any]
    verlauf: aufzeichnung.Verlauf = field(default_factory=aufzeichnung.Verlauf)

    def __post_init__(self) -> None:
        self.verbindung.schreiben(grimm.START_BEFEHL)

    def schritt(self) -> tuple[str, grimm.GrimmErgebnis | None]:
        """Ein Grimm-Durchlauf: (Lesetext, Ergebnis oder None)."""
        zeit = datetime.now()  # Zeitstempel vor dem Lesen (N4525)
        text = self.verbindung.lesen()
        e = self.einstellungen
        erg = grimm.auswerten(text, zeit, e.datum_format, e.zeit_format)
        if erg is not None:
            self.ausgabe(aufzeichnung.grimm_datensatz(erg.zeit_text, text, erg.pm_text))
            self.verlauf.hinzufuegen(erg.zeit, erg.pm)
        return text, erg


@dataclass
class Lauf:
    """Hauptschleife von `TSI_Data.vi` mit austauschbaren Verbindungen (echt oder Simulator).

    Beide Zweige laufen je Durchlauf parallel (wie in LabVIEW) und schreiben in die Dateien mit den
    LabVIEW-Namen. Die App nutzt die Zweige getrennt (`partikel.kern_pm`).
    """

    einstellungen: Einstellungen
    tsi_verbindung: tsi.TsiVerbindung
    grimm_verbindung: grimm.GrimmVerbindung
    start: datetime = field(default_factory=datetime.now)

    def __post_init__(self) -> None:
        e = self.einstellungen
        self.datei_tsi, self.datei_grimm = aufzeichnung.dateinamen(
            self.start, e.ordner, e.datum_format, e.zeit_format
        )
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pm")
        self.tsi = TsiSchleife(
            e, self.tsi_verbindung, partial(aufzeichnung.anhaengen, self.datei_tsi)
        )
        self.grimm = GrimmSchleife(
            e, self.grimm_verbindung, partial(aufzeichnung.anhaengen, self.datei_grimm)
        )
        self.verlauf_tsi = self.tsi.verlauf
        self.verlauf_grimm = self.grimm.verlauf

    def schritt(self) -> Durchlauf:
        """Ein Durchlauf der Hauptschleife (While N525)."""
        f_tsi = self._pool.submit(self.tsi.schritt)
        f_grimm = self._pool.submit(self.grimm.schritt)
        time.sleep(self.einstellungen.warten_ms / 1000)
        befehl, n, antwort, erg_tsi = f_tsi.result()
        text, erg_grimm = f_grimm.result()
        return Durchlauf(befehl, n, antwort, erg_tsi, text, erg_grimm)

    def schliessen(self) -> None:
        """Wie nach der Schleife: TCP Close, VISA Close; kein MSTOP (L5)."""
        self._pool.shutdown(wait=True)
        self.tsi_verbindung.schliessen()
        self.grimm_verbindung.schliessen()


def _argumente(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="python -m partikel.pm",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--sim", action="store_true", help="Simulatoren statt Geräte")
    ap.add_argument(
        "--task", help="Task wie in LabVIEW, z. B. 'Start Messung' (Vorgabe Processdata)"
    )
    ap.add_argument("--out", type=Path, dest="ordner", help="Ordner der Dateien (Vorgabe C:\\temp)")
    ap.add_argument("--zykluszeit", type=float, dest="zykluszeit_s", help="Time Target in s")
    ap.add_argument("--tsi-adresse")
    ap.add_argument("--tsi-port", type=int)
    ap.add_argument("--grimm-port")
    ap.add_argument("--grimm-baudrate", type=int)
    ap.add_argument("--messdaten-befehl", help="Befehl für 'Messdaten' (Original RMBINS)")
    ap.add_argument("--dauer", type=float, help="nach so vielen Sekunden beenden")
    ap.add_argument("--durchlaeufe", type=int, help="nach so vielen Durchläufen beenden")
    ap.add_argument(
        "--grimm-intervall", type=float, default=6.0, help="nur --sim: Grimm-Intervall in s"
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    a = _argumente(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    e = Einstellungen.aus_vorgaben(
        task=a.task,
        ordner=a.ordner,
        zykluszeit_s=a.zykluszeit_s,
        tsi_adresse=a.tsi_adresse,
        tsi_port=a.tsi_port,
        grimm_port=a.grimm_port,
        grimm_baudrate=a.grimm_baudrate,
        messdaten_befehl=a.messdaten_befehl,
    )
    sim = None
    if a.sim:
        from partikel.simulator import GrimmSimulator, TsiSimulator

        sim = TsiSimulator().__enter__()
        e.tsi_adresse, e.tsi_port = "127.0.0.1", sim.port
        grimm_v: grimm.GrimmVerbindung = GrimmSimulator(intervall_s=a.grimm_intervall)
    else:
        grimm_v = grimm.GrimmSeriell(e.grimm_port, baudrate=e.grimm_baudrate)
    lauf = Lauf(e, tsi.TsiTcp(e.tsi_adresse, e.tsi_port), grimm_v)
    print(f"Task {e.task!r}, Dateien {lauf.datei_tsi} und {lauf.datei_grimm}")
    t0, n = time.monotonic(), 0
    try:
        while not (
            (a.dauer is not None and time.monotonic() - t0 >= a.dauer)
            or (a.durchlaeufe is not None and n >= a.durchlaeufe)
        ):
            d = lauf.schritt()
            n += 1
            if d.tsi or d.grimm:
                pm_t = d.tsi.pm_text if d.tsi else "-"
                pm_g = d.grimm.pm_text if d.grimm else "-"
                print(f"{n:5d} {tsi.LABVIEW_NAMEN[d.befehl]:<14} TSI {pm_t}  Grimm {pm_g}")
    except KeyboardInterrupt:
        pass
    finally:
        lauf.schliessen()
        if sim is not None:
            sim.__exit__()
    print(
        f"{n} Durchläufe, TSI {len(lauf.verlauf_tsi.punkte)} Punkte, Grimm {len(lauf.verlauf_grimm.punkte)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
