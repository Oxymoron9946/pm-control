"""TSI und Grimm als getrennte Geräte-Kerne (ohne Qt): je Gerät ein Thread, Start/Stopp einzeln.

Jeder Start öffnet eine neue Datei (`datei.Schreiber`, bleibt offen, puffert bei Sperre), jeder Stopp
schließt sie. Der Inhalt der Dateien ist wie in `TSI_Data.vi` (`partikel.pm.TsiSchleife`,
`GrimmSchleife`).

Abweichung von LabVIEW: Dort warten TSI- und Grimm-Zweig in jedem Durchlauf aufeinander. Hier läuft
jedes Gerät in seinem eigenen Takt (Durchlauf + `warten_ms`); der TSI wartet nicht mehr auf das Lesen
des Grimm (bis 0,5 s Stille). Die Befehlsfolge des TSI ist unverändert (`tsi.Befehlswahl`).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from partikel import aufzeichnung, pm, tsi
from partikel.datei import DateiBild, Schreiber
from partikel.grimm import GrimmSeriell
from partikel.simulator import GrimmSimulator, TsiSimulator

log = logging.getLogger(__name__)

Ereignis = Callable[[str, str, str], None]  # (Quelle, Text, Art)
Dateimeldung = Callable[[str, str, bool, int], None]  # (Gerät, Pfad, offen?, Datensätze)

TASK_MIT_DATEI = "Start Messung"


def _still(*_: Any) -> None:
    pass


@dataclass(frozen=True)
class GeraetBild:
    """Zustand eines PM-Geräts für die Anzeige."""

    laeuft: bool = False
    verbunden: bool = False
    sitzung: int = 0  # zählt Starts (Verlauf: Lücke zwischen zwei Sitzungen)
    durchlaeufe: int = 0
    punkte: int = 0  # gültige Punkte (für den Verlauf)
    punkt: tuple[float, float, float, float, float] | None = None  # (Unix-Zeit, PM1 … PM10)
    datei: DateiBild = field(default_factory=DateiBild)
    name: str = ""  # Name der Messung
    befehl: str = ""  # nur TSI: Befehl des letzten Durchlaufs
    antwort: str = ""  # letzte Antwort (gekürzt)
    hinweis: str = ""  # z. B. „bei diesem Task keine Datei“
    meldung: str = ""


class GeraeteKern:
    """Gemeinsamer Ablauf: Thread starten, Verbindung, Datei, Durchläufe, sauber schließen."""

    geraet = ""

    def __init__(
        self, simulator: bool, ereignis: Ereignis = _still, dateimeldung: Dateimeldung = _still
    ) -> None:
        self.simulator = simulator
        self._ereignis = ereignis
        self._dateimeldung = dateimeldung
        self._lock = threading.Lock()
        self._bild = GeraetBild()
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None

    def bild(self) -> GeraetBild:
        with self._lock:
            return self._bild

    def _setzen(self, **kw: Any) -> None:
        with self._lock:
            self._bild = replace(self._bild, **kw)

    def laeuft(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, konfig: dict[str, Any], pfad: Path, name: str = "") -> bool:
        """Messung in neuer Datei `pfad` starten; False, wenn schon eine läuft."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._halt.clear()
            self._bild = GeraetBild(
                laeuft=True,
                sitzung=self._bild.sitzung + 1,
                punkte=self._bild.punkte,
                punkt=self._bild.punkt,
                name=name,
                datei=DateiBild(pfad=str(pfad)),
                meldung="startet …",
            )
            self._thread = threading.Thread(
                target=self._laufen, args=(dict(konfig), Path(pfad)), name=self.geraet, daemon=True
            )
            self._thread.start()
        return True

    def stopp(self, timeout_s: float = 10.0) -> None:
        self._halt.set()
        t = self._thread
        if t is not None:
            t.join(timeout_s)

    # von Unterklassen

    def _oeffnen(self, e: pm.Einstellungen) -> tuple[Any, Callable[[], None]]:
        """(Verbindung, Aufräumen) aufbauen; Aufräumen schließt Verbindung und Simulator."""
        raise NotImplementedError

    def _schleife(self, e: pm.Einstellungen, verbindung: Any, ausgabe: Callable[[str], Any]) -> Any:
        raise NotImplementedError

    def _schritt(self, schleife: Any, b: GeraetBild) -> dict[str, Any]:
        raise NotImplementedError

    def _verbunden(self, verbindung: Any) -> bool:
        return True

    def _start_hinweis(self, e: pm.Einstellungen, verbindung: Any) -> str:
        return ""

    # Ablauf im Thread

    def _sicher(self, fn: Callable[..., Any], *args: Any) -> None:
        """Rückruf an den Kern; ein Fehler darf das Aufräumen nicht abbrechen."""
        try:
            fn(*args)
        except Exception:
            log.exception("%s: Rückruf %s gescheitert", self.geraet, getattr(fn, "__name__", fn))

    def _laufen(self, k: dict[str, Any], pfad: Path) -> None:
        aufraeumen: Callable[[], None] | None = None
        schreiber: Schreiber | None = None
        abgebrochen = ""
        try:
            e = pm.Einstellungen.aus_vorgaben(**{n: k.get(n) for n in pm.Einstellungen.felder()})
            verbindung, aufraeumen = self._oeffnen(e)
            schreiber = Schreiber(pfad, aufzeichnung.KODIERUNG)
            self._dateimeldung(self.geraet, str(pfad), True, 0)
            schleife = self._schleife(e, verbindung, schreiber.schreiben)
            verbunden = self._verbunden(verbindung)
            hinweis = self._start_hinweis(e, verbindung)
            self._setzen(verbunden=verbunden, hinweis=hinweis, meldung="läuft")
            zusatz = "" if verbunden else " (keine Verbindung)"
            self._ereignis(self.geraet, f"{self.geraet} an{zusatz}", "geraet_an")
            n = 0
            while not self._halt.is_set():
                b = self.bild()
                kw = self._schritt(schleife, b)
                n += 1
                self._setzen(durchlaeufe=n, datei=schreiber.bild(), **kw)
                self._halt.wait(e.warten_ms / 1000)
        except Exception as ex:  # jeder Fehler beendet nur diese Messung, nicht die App
            log.exception("%s: Messung abgebrochen", self.geraet)
            abgebrochen = str(ex)
        finally:
            # Jeder Schritt einzeln geschützt: Port und Zustand werden immer freigegeben, auch wenn
            # ein Rückruf (lauf.json, Marken) scheitert (Review 0.3.0 H1).
            zeilen = 0
            if schreiber is not None:
                try:
                    if nachtrag := schreiber.schliessen():
                        self._sicher(self._ereignis, "Fehler", nachtrag, "fehler")
                except Exception:
                    log.exception("%s: Datei schließen gescheitert", self.geraet)
                zeilen = schreiber.zeilen
            if aufraeumen is not None:
                try:
                    aufraeumen()
                except Exception:
                    log.exception("%s: Schließen gescheitert", self.geraet)
            datei = schreiber.bild() if schreiber is not None else self.bild().datei
            meldung = f"abgebrochen: {abgebrochen}" if abgebrochen else "gestoppt"
            self._setzen(laeuft=False, verbunden=False, datei=datei, meldung=meldung)
            if schreiber is not None:
                self._sicher(self._dateimeldung, self.geraet, str(pfad), False, zeilen)
            if abgebrochen:
                self._sicher(
                    self._ereignis, "Fehler", f"{self.geraet} abgebrochen: {abgebrochen}", "fehler"
                )
            else:
                self._sicher(
                    self._ereignis,
                    self.geraet,
                    f"{self.geraet} aus ({zeilen} Datensätze)",
                    "geraet_aus",
                )


class TsiKern(GeraeteKern):
    geraet = "TSI"

    def _oeffnen(self, e: pm.Einstellungen) -> tuple[Any, Callable[[], None]]:
        sim: TsiSimulator | None = None
        if self.simulator:
            sim = TsiSimulator().__enter__()
            e.tsi_adresse, e.tsi_port = "127.0.0.1", sim.port
        try:
            v = tsi.TsiTcp(e.tsi_adresse, e.tsi_port)
        except BaseException:
            if sim is not None:
                sim.__exit__()
            raise
        self._ziel = f"{e.tsi_adresse}:{e.tsi_port}"

        def zu() -> None:
            try:
                v.schliessen()
            finally:
                if sim is not None:
                    sim.__exit__()

        return v, zu

    def _verbunden(self, verbindung: Any) -> bool:
        return bool(verbindung.verbunden)

    def _start_hinweis(self, e: pm.Einstellungen, verbindung: Any) -> str:
        teile = []
        if not verbindung.verbunden:
            teile.append(f"keine Verbindung zu {self._ziel}")
        if tsi.task_aus_name(e.task) != tsi.task_aus_name(TASK_MIT_DATEI):
            teile.append(f"Task „{e.task}“: der TSI schreibt nur bei „{TASK_MIT_DATEI}“ Messdaten")
        return " · ".join(teile)

    def _schleife(self, e: pm.Einstellungen, verbindung: Any, ausgabe: Callable[[str], Any]) -> Any:
        return pm.TsiSchleife(e, verbindung, ausgabe)

    def _schritt(self, schleife: Any, b: GeraetBild) -> dict[str, Any]:
        befehl, _n, antwort, erg = schleife.schritt()
        kw: dict[str, Any] = {"befehl": tsi.LABVIEW_NAMEN[befehl], "antwort": antwort[:500]}
        if erg is not None and erg.gueltig:
            kw |= {"punkte": b.punkte + 1, "punkt": (erg.zeit.timestamp(), *erg.pm)}
        return kw


class GrimmKern(GeraeteKern):
    geraet = "Grimm"

    def _oeffnen(self, e: pm.Einstellungen) -> tuple[Any, Callable[[], None]]:
        if self.simulator:
            v: Any = GrimmSimulator(intervall_s=6.0)
        else:
            v = GrimmSeriell(e.grimm_port, baudrate=e.grimm_baudrate)
        self._port = "Simulator" if self.simulator else e.grimm_port
        return v, v.schliessen

    def _verbunden(self, verbindung: Any) -> bool:
        return getattr(verbindung, "_ser", True) is not None

    def _start_hinweis(self, e: pm.Einstellungen, verbindung: Any) -> str:
        return "" if self._verbunden(verbindung) else f"Port {self._port} nicht geöffnet"

    def _schleife(self, e: pm.Einstellungen, verbindung: Any, ausgabe: Callable[[str], Any]) -> Any:
        return pm.GrimmSchleife(e, verbindung, ausgabe)

    def _schritt(self, schleife: Any, b: GeraetBild) -> dict[str, Any]:
        text, erg = schleife.schritt()
        kw: dict[str, Any] = {"antwort": text[:500]} if text else {}
        if erg is not None:
            kw |= {"punkte": b.punkte + 1, "punkt": (erg.zeit.timestamp(), *erg.pm)}
        return kw
