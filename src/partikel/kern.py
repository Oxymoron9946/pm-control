"""Kern von PM-Control ohne Qt: je Gerät ein Thread, Befehle über Warteschlangen.

Regeln (Skill qt-device-gui): Die GUI spricht nie mit Geräten. Sie ruft `Kern.befehl(...)` (kehrt
sofort zurück) und holt `Kern.bild()` per Timer ab (Momentaufnahme, unveränderlich). Je Port besitzt
genau ein Thread die Verbindung (Skript-Fehler F4/F5 vermieden).

- `PumpenKern`: verbinden, Start (Startfolge ~4 s im Thread), Sollwert, Stopp, Lesen im Takt, CSV,
  Sollwert-Programm (`partikel.programm`). Beim Beenden Sollwert 0 (bewusste Abweichung vom Skript, F3).
- `TsiKern`, `GrimmKern` (`partikel.kern_pm`): je Gerät ein Thread, Start/Stopp einzeln.
- `Kern`: alle Geräte, Ablage je Gerät, ausdrücklicher Lauf und Marken (`partikel.lauf`), Update,
  Selbsttest.

Ereignisse: Die Geräte-Kerne melden Zustandswechsel über `ereignis(quelle, text, art)` (Art einer Marke,
`lauf.ARTEN`, dazu `programm_ende`) und Dateien über `dateimeldung(gerät, pfad, offen, datensätze)`.
Der Kern macht daraus Marken und trägt die Dateien in den laufenden Lauf ein.
"""

from __future__ import annotations

import logging
import math
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from partikel import programm, pumpe
from partikel.datei import DateiBild
from partikel.kern_pm import GeraetBild, GrimmKern, TsiKern
from partikel.lauf import Ablage, LaufOptionen, Marke, Markenbuch, Messlauf, stempel

log = logging.getLogger(__name__)

Ereignis = Callable[[str, str, str], None]  # (Quelle, Text, Art einer Marke oder programm_ende)
Dateimeldung = Callable[[str, str, bool, int], None]  # (Gerät, Pfad, offen?, Datensätze)


def _still(*_: Any) -> None:
    pass


# --- Pumpe -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PumpenBild:
    """Zustand der Pumpe für die Anzeige."""

    verbunden: bool = False
    beschaeftigt: bool = False  # Startfolge läuft
    gestartet: bool = False
    sollwert_m3h: float = 0.0
    zeit: datetime | None = None
    werte: dict[str, float] = field(default_factory=dict)
    statuswort: int | None = None
    messungen: int = 0  # zählt jede neue Messung (für die Verlaufsanzeige)
    kommunikation_ok: bool = True  # False: letzter Lesetakt gescheitert, Werte veraltet
    programm: programm.ProgrammBild | None = None
    meldung: str = ""
    datei: DateiBild = field(default_factory=DateiBild)  # CSV der laufenden (oder letzten) Messung
    name: str = ""  # Name der Messung
    sitzung: int = 0  # zählt Verbindungen (Verlauf: Lücke nach Trennen)
    fehler: str = ""  # schwerer Fehler im Pumpen-Thread (Thread lief weiter)
    stopp_unbestaetigt: bool = False  # Sollwert 0 konnte nicht geschrieben werden (Review H2)

    @property
    def aktiv(self) -> bool:
        """Pumpe läuft, startet oder fährt ein Programm."""
        return self.gestartet or self.beschaeftigt or self.programm is not None


def pumpen_fabrik(simulator: bool) -> Callable[[dict[str, Any]], pumpe.InveorVerbindung]:
    """Verbindung aus den Pumpen-Einstellungen bauen (Simulator oder Modbus)."""

    def bauen(k: dict[str, Any]) -> pumpe.InveorVerbindung:
        if simulator:
            return pumpe.InveorSimulator()
        return pumpe.InveorModbus(
            k["port"], k["adresse"], k["baudrate"], k["parity"], k["stopbits"], k["timeout_s"]
        )

    return bauen


class PumpenKern:
    """Thread mit der Pumpe.

    Befehle: verbinden(port), trennen, start(m³/h oder (m³/h, csv_pfad, name)), setzen(m³/h), stopp,
    programm_start((Programm, csv_pfad, name)), programm_abbrechen, marke(text).
    `uhr` (monoton, s) steuert nur das Programm; für Tests ersetzbar. Ohne `csv_pfad` liegt die CSV in
    `konfig["csv_ordner"]`.

    Die CSV ist offen, solange die Pumpe läuft; danach wird sie geschlossen. Jeder Start beginnt eine
    neue Datei. Ein laufendes Programm bricht ab und stoppt die Pumpe, wenn die Verbindung länger als
    `PROGRAMM_OHNE_VERBINDUNG_S` fehlt oder das Statuswort „Fehler aktiv“ meldet (Review H1).
    """

    PROGRAMM_OHNE_VERBINDUNG_S = pumpe.BUS_TIMEOUT_S

    def __init__(
        self,
        konfig: dict[str, Any],
        fabrik: Callable[[dict[str, Any]], pumpe.InveorVerbindung],
        warten: Callable[[float], None] = time.sleep,
        uhr: Callable[[], float] = time.monotonic,
        ereignis: Ereignis = _still,
        dateimeldung: Dateimeldung = _still,
    ) -> None:
        self.konfig = dict(konfig)
        self._fabrik = fabrik
        self._warten = warten
        self._uhr = uhr
        self._ereignis = ereignis
        self._dateimeldung = dateimeldung
        self._befehle: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._lock = threading.Lock()
        self._bild = PumpenBild()
        self._pumpe: pumpe.Pumpe | None = None
        self._csv: pumpe.CsvProtokoll | None = None
        self._ablauf: programm.Ablauf | None = None
        self._marken_offen: list[str] = []
        self._ohne_verbindung_seit: float | None = None  # Uhr (s) des ersten gescheiterten Takts
        self._messung_bei_start = 0  # Messzähler beim Programmstart
        self._ende = threading.Event()
        self._thread = threading.Thread(target=self._laufen, name="Pumpe", daemon=True)
        self._thread.start()

    def bild(self) -> PumpenBild:
        with self._lock:
            return self._bild

    def befehl(self, name: str, wert: Any = None) -> None:
        self._befehle.put((name, wert))

    def beenden(self, timeout_s: float = 15.0) -> bool:
        """Vorrangig beenden: wartende Befehle verfallen, Sollwert 0, Port zu. True = sauber beendet."""
        self._ende.set()
        self._befehle.put(("ende", None))
        self._thread.join(timeout_s)
        if self._thread.is_alive():
            log.error("Pumpen-Thread nach %.0f s nicht beendet; Sollwert 0 unsicher", timeout_s)
            return False
        return True

    def _setzen(self, **kw: Any) -> None:
        with self._lock:
            self._bild = replace(self._bild, **kw)

    def _laufen(self) -> None:
        naechste = time.monotonic()
        try:
            while not self._ende.is_set():
                try:
                    name, wert = self._befehle.get(timeout=max(0.0, naechste - time.monotonic()))
                except queue.Empty:
                    name, wert = "takt", None
                if name == "ende" or self._ende.is_set():
                    break
                try:
                    self._ausfuehren(name, wert)
                except (pumpe.PumpenFehler, ValueError, OSError) as e:
                    log.warning("Pumpe %s: %s", name, e)
                    kw: dict[str, Any] = {"meldung": str(e), "beschaeftigt": False}
                    if name == "takt":
                        if self.bild().kommunikation_ok:
                            self._ereignis("Fehler", f"Pumpe: Verbindung verloren ({e})", "fehler")
                        if self._ohne_verbindung_seit is None:
                            self._ohne_verbindung_seit = self._uhr()
                        kw["kommunikation_ok"] = False
                    self._setzen(**kw)
                except Exception as e:  # Thread darf nicht still sterben
                    log.exception("Pumpe %s: unerwarteter Fehler", name)
                    self._setzen(meldung=f"Fehler: {e!r}", fehler=repr(e), beschaeftigt=False)
                try:  # Programm auch prüfen, wenn der Befehl oben gescheitert ist (Review H1)
                    self._programm_takt()
                except Exception as e:
                    log.exception("Pumpe: Programm-Takt")
                    self._setzen(meldung=f"Programm: {e}", beschaeftigt=False)
                try:
                    if name == "takt":
                        self._stopp_wiederholen()
                    self._csv_pruefen()
                except Exception as e:  # Thread darf nicht sterben (Review 0.3.0 H1)
                    log.exception("Pumpe: Stopp-Wiederholung/CSV")
                    self._setzen(meldung=f"Fehler: {e!r}", fehler=repr(e))
                if name == "takt":
                    naechste = time.monotonic() + float(self.konfig["takt_s"])
        finally:
            try:
                self._trennen(stoppen=True)
            finally:
                self._csv_pruefen(ende=True)

    def _stopp_wiederholen(self) -> None:
        """Solange ein Stopp nicht bestätigt ist, Sollwert 0 in jedem Takt erneut senden (Review M5)."""
        if self._pumpe is None or not self.bild().stopp_unbestaetigt:
            return
        if self._sicher_stoppen("Wiederholung"):
            self._setzen(gestartet=False, sollwert_m3h=0.0, meldung="Stopp nachträglich bestätigt")
            self._ereignis("Pumpe", "Stopp nachträglich bestätigt (Sollwert 0)", "stopp")

    def _csv_pruefen(self, ende: bool = False) -> None:
        """CSV schließen, sobald die Pumpe nicht mehr läuft (oder der Thread endet).

        Ist der Stopp nicht bestätigt, gilt die Pumpe weiter als gestartet und die CSV bleibt offen.
        """
        if self._csv is None:
            return
        if self._pumpe is not None and self._pumpe.gestartet and not ende:
            return
        csv, self._csv = self._csv, None
        try:
            if nachtrag := csv.schliessen():
                self._ereignis("Fehler", nachtrag, "fehler")
        except Exception:
            log.exception("Pumpe: CSV schließen gescheitert")
        self._setzen(datei=csv.schreiber.bild())
        self._dateimeldung("Pumpe", str(csv.pfad), False, csv.schreiber.zeilen)

    def _ausfuehren(self, name: str, wert: Any) -> None:
        if name == "verbinden":
            self._verbinden(wert)
        elif name == "trennen":
            self._trennen(stoppen=True)
        elif name == "start":
            m3h, pfad, mname = (
                (*wert, None, "")[:3] if isinstance(wert, tuple) else (wert, None, "")
            )
            self._start(float(m3h), pfad, mname or "")
        elif name == "setzen" and self._pumpe is not None:
            if self._ablauf is not None:
                self._setzen(meldung="Programm läuft; erst abbrechen, dann Sollwert setzen")
                return
            self._pumpe.setzen(float(wert))
            self._setzen(sollwert_m3h=float(wert), meldung=f"Sollwert {float(wert):g} m³/h gesetzt")
            self._ereignis("Pumpe", f"Sollwert {float(wert):g} m³/h", "stufe")
        elif name == "stopp" and self._pumpe is not None:
            abgebrochen = self._ablauf is not None
            self._ablauf = None
            self._marken_offen.clear()
            self._setzen(programm=None)  # Programmanzeige weg, auch wenn der Stopp scheitert (M3)
            ok = self._sicher_stoppen("Stopp")
            text = "Stopp (Programm abgebrochen)" if abgebrochen else "Stopp"
            if ok:
                self._setzen(gestartet=False, sollwert_m3h=0.0, meldung="gestoppt (Sollwert 0)")
                self._ereignis("Pumpe", text, "stopp")
            else:
                self._ereignis("Fehler", f"{text} NICHT bestätigt", "fehler")
        elif name == "programm_start":
            prog, pfad, mname = wert if len(wert) == 3 else (*wert, "")
            self._programm_start(prog, pfad, mname)
        elif name == "programm_abbrechen" and self._ablauf is not None:
            self._ablauf = None
            self._setzen(programm=None, meldung="Programm abgebrochen, Sollwert bleibt")
            self._ereignis("Programm", "Programm abgebrochen, Sollwert bleibt", "info")
        elif name == "marke":
            # nur in die Pumpen-CSV, solange die Pumpe läuft; alle Marken stehen in den Markendateien
            if self._pumpe is not None and self._pumpe.gestartet:
                self._marken_offen.append(str(wert))
        elif name == "takt" and self._pumpe is not None:
            self._messen()

    def _verbinden(self, port: str | None) -> None:
        if self._pumpe is not None and (self._pumpe.gestartet or self._ablauf is not None):
            self._setzen(meldung="Pumpe läuft; zum Umverbinden erst stoppen")  # Review M4
            return
        self._trennen(stoppen=False)
        if port:
            self.konfig["port"] = port
        k = self.konfig
        self._pumpe = pumpe.Pumpe(
            self._fabrik(k),
            k["faktor_sollwert"],
            k["faktor_luftstrom"],
            k["luftstrom_max"],
            k["stopp_steuerwort"],
            warten=self._warten,
        )
        self._setzen(
            verbunden=True, sitzung=self.bild().sitzung + 1, meldung=f"verbunden ({k['port']})"
        )
        # der Umrichter kann noch laufen: erst Sollwert 0 (Review 0.3.0 M6)
        if self.bild().stopp_unbestaetigt and self._sicher_stoppen("Neu verbunden"):
            self._ereignis("Pumpe", "Stopp nach Neuverbinden bestätigt (Sollwert 0)", "stopp")

    def _start(self, m3h: float, pfad: Path | str | None, name: str = "") -> None:
        if self._pumpe is not None and self._pumpe.gestartet:
            self._setzen(meldung="läuft schon; neuer Sollwert über „Sollwert setzen“")
            return
        # schon vor dem Verbinden „beschäftigt“: ein Lauf-Ende sieht den Start (Review 0.3.0 M3)
        self._setzen(beschaeftigt=True, meldung="Startfolge läuft …")
        if self._pumpe is None:
            self._verbinden(None)
        assert self._pumpe is not None
        self._marken_offen.clear()
        if pfad is None or Path(pfad).is_dir():  # nur Ordner: Name mit Zeitstempel
            ordner = Path(pfad or self.konfig["csv_ordner"]).expanduser()
            ordner.mkdir(parents=True, exist_ok=True)
            pfad = ordner / f"{stempel(datetime.now())}_Pumpe.csv"
        if self._csv is not None:  # Rest einer vorigen Messung (Stopp nicht bestätigt)
            self._csv_pruefen(ende=True)
        csv = self._csv = pumpe.CsvProtokoll(Path(pfad))
        self._dateimeldung("Pumpe", str(csv.pfad), True, 0)
        self._setzen(datei=csv.schreiber.bild(), name=name)
        try:
            self._pumpe.start(m3h)
        except BaseException as e:
            # Nach Steuerwort LAUF kann der Umrichter schon freigegeben sein: sicherheitshalber Sollwert 0
            self._sicher_stoppen("Startfolge abgebrochen")
            self._setzen(beschaeftigt=False, gestartet=False)  # vor dem Ereignis (Review M1b)
            self._ereignis("Fehler", f"Startfolge abgebrochen: {e}", "fehler")
            raise
        self._setzen(
            beschaeftigt=False,
            gestartet=True,
            sollwert_m3h=m3h,
            meldung=f"gestartet mit {m3h:g} m³/h",
        )
        self._ereignis("Pumpe", f"Start {m3h:g} m³/h", "start")

    def _programm_start(
        self, prog: programm.Programm, pfad: Path | str | None, name: str = ""
    ) -> None:
        prog.pruefen(float(self.konfig["luftstrom_max"]))
        erste = prog.stufen[0].sollwert_m3h
        if self._pumpe is None or not self._pumpe.gestartet:
            self._start(erste, pfad, name)
        else:
            self._pumpe.setzen(erste)
            self._setzen(sollwert_m3h=erste)
        self._ablauf = programm.Ablauf(prog, self._uhr())
        self._ohne_verbindung_seit = None  # nur Zustände nach dem Programmstart zählen
        self._messung_bei_start = self.bild().messungen
        pname = f"„{prog.name}“ " if prog.name else ""
        self._setzen(meldung=f"Programm {pname}läuft")
        self._ereignis(
            "Programm", f"Programm {pname}Stufe 1/{len(prog.stufen)} · {erste:g} m³/h", "stufe"
        )

    def _programm_takt(self) -> None:
        """Stufenwechsel prüfen (springend) und den Stand ins Bild schreiben."""
        a = self._ablauf
        if a is None:
            return
        if self._pumpe is None:
            self._ablauf = None
            self._setzen(programm=None)
            self._ereignis("Fehler", "Programm abgebrochen: Pumpe getrennt", "fehler")
            return
        jetzt = self._uhr()
        b = self.bild()
        fehler_aktiv = (
            b.messungen > self._messung_bei_start
            and b.statuswort is not None
            and bool(b.statuswort >> pumpe.BIT_FEHLER & 1)
        )
        ohne = self._ohne_verbindung_seit
        if fehler_aktiv or (ohne is not None and jetzt - ohne > self.PROGRAMM_OHNE_VERBINDUNG_S):
            grund = "Umrichter meldet Fehler" if fehler_aktiv else "keine Verbindung"
            self._ablauf = None
            self._setzen(programm=None)
            ok = self._sicher_stoppen(f"Programm: {grund}")
            if ok:
                self._setzen(
                    gestartet=False, sollwert_m3h=0.0, meldung=f"Programm abgebrochen: {grund}"
                )
            text = f"Programm abgebrochen ({grund}), " + (
                "Sollwert 0" if ok else "Stopp NICHT bestätigt"
            )
            self._ereignis("Fehler", text, "fehler")
            return
        if a.faellig(jetzt):
            if a.weiter(jetzt):
                s = a.stufe
                try:
                    self._pumpe.setzen(s.sollwert_m3h)
                except Exception as e:  # Fehler beim Wechsel: Programm ab, Pumpe sicher stoppen
                    self._ablauf = None
                    self._sicher_stoppen("Programm-Stufe gescheitert")
                    self._setzen(gestartet=False, sollwert_m3h=0.0, programm=None)
                    self._ereignis("Fehler", f"Programm abgebrochen: {e}", "fehler")
                    raise
                self._setzen(sollwert_m3h=s.sollwert_m3h)
                self._ereignis(
                    "Programm",
                    f"Stufe {a.index + 1}/{len(a.programm.stufen)} · {s.sollwert_m3h:g} m³/h",
                    "stufe",
                )
            else:
                self._ablauf = None
                try:
                    if a.programm.am_ende_stoppen:
                        self._setzen(programm=None)
                        if self._sicher_stoppen("Programmende"):  # Review 0.3.0 M4
                            self._setzen(gestartet=False, sollwert_m3h=0.0)
                            self._setzen(meldung="Programm beendet, Pumpe gestoppt")
                            self._ereignis("Programm", "Programm Ende · Stopp", "stopp")
                        else:
                            self._ereignis(
                                "Fehler", "Programmende: Stopp NICHT bestätigt", "fehler"
                            )
                    else:
                        self._setzen(programm=None, meldung="Programm beendet, Sollwert bleibt")
                        self._ereignis("Programm", "Programm Ende · Sollwert bleibt", "info")
                finally:
                    self._ereignis("Programm", "", "programm_ende")
                return
        self._setzen(programm=a.bild(jetzt))

    def _messen(self) -> None:
        assert self._pumpe is not None
        m = self._pumpe.messen()
        b = self.bild()
        if not b.kommunikation_ok:
            self._ereignis("Pumpe", "Verbindung wieder da", "info")
        self._ohne_verbindung_seit = None
        self._setzen(
            zeit=m.zeit,
            werte=m.werte,
            statuswort=m.statuswort,
            messungen=b.messungen + 1,
            kommunikation_ok=True,
        )
        if self._csv is not None and self._pumpe.gestartet:
            marke = " | ".join(self._marken_offen)
            self._csv.schreiben(m, self._pumpe.sollwert_m3h, marke)  # gesperrt: wartet im Puffer
            self._marken_offen.clear()
            self._setzen(datei=self._csv.schreiber.bild())

    def _sicher_stoppen(self, grund: str) -> bool:
        """Sollwert 0 (und ggf. Steuerwort Stopp) versuchen, unabhängig vom bekannten Zustand.

        True = geschrieben. Bei False steht „STOPP NICHT BESTÄTIGT“ im Bild (Review H2); dann greift
        nur noch der Bus-Timeout am Gerät (6.062).
        """
        if self._pumpe is None:
            return False
        try:
            self._pumpe.stopp()
        except Exception as e:  # noqa: BLE001 – Stopp ist bestmöglich, Fehler melden
            log.error("Pumpe: Stopp (%s) gescheitert: %s", grund, e)
            self._setzen(
                stopp_unbestaetigt=True,
                meldung=f"STOPP NICHT BESTÄTIGT ({grund}: {e}); Bus-Timeout am Gerät greift",
            )
            return False
        self._setzen(stopp_unbestaetigt=False)
        return True

    def _trennen(self, stoppen: bool) -> None:
        if self._pumpe is None:
            return
        war_an = self._pumpe.gestartet or self._ablauf is not None
        self._ablauf = None
        self._marken_offen.clear()
        ok = self._sicher_stoppen("Trennen/Beenden") if stoppen else True
        try:
            self._pumpe.v.schliessen()
        except Exception as e:  # noqa: BLE001
            log.warning("Pumpe: Port schließen gescheitert: %s", e)
        self._pumpe = None
        self._setzen(
            verbunden=False,
            gestartet=False,
            beschaeftigt=False,
            sollwert_m3h=0.0,
            programm=None,
            meldung="getrennt" if ok else self.bild().meldung,
        )
        if war_an and not ok:
            self._ereignis("Fehler", "getrennt, Stopp NICHT bestätigt", "fehler")
        elif war_an:
            self._ereignis("Pumpe", "getrennt · Sollwert 0", "stopp")


# --- Selbsttest ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SelbsttestBild:
    laeuft: bool = False
    ok: bool | None = None
    text: str = ""


# --- Lauf ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LaufWunsch:
    """Was „Lauf starten“ tun soll. `pumpe`: "" (nicht), "sollwert" oder "programm"."""

    name: str = ""
    pumpe: str = ""
    sollwert_m3h: float = 0.0
    programm: programm.Programm | None = None
    tsi: bool = False
    grimm: bool = False
    ende_mit_programm: bool = False


@dataclass(frozen=True)
class MarkenWunsch:
    """Vom Bediener platzierte Marke (Zeit und Höhe im Plot `diagramm`)."""

    text: str
    zeit: float | None = None  # Unix-Zeit; None = jetzt
    diagramm: str = ""
    y: float | None = None


@dataclass(frozen=True)
class LaufBild:
    """Laufender (oder letzter) Lauf und die letzten Marken für die Anzeige."""

    aktiv: bool = False
    endet: bool = False  # „Lauf beenden“ läuft (Geräte werden gestoppt)
    name: str = ""
    start: float | None = None  # Unix-Zeit des Laufbeginns
    ordner: str = ""
    letzter_ordner: str = ""  # zuletzt beendeter Lauf
    optionen: LaufOptionen = field(default_factory=LaufOptionen)
    dateien: tuple[tuple[str, str], ...] = ()  # (Gerät, Pfad) der Dateien des Laufs
    meldung: str = ""
    marken: tuple[Marke, ...] = ()
    marken_zahl: int = 0  # zählt alle Marken (für die Anzeige)


@dataclass(frozen=True)
class Bild:
    pumpe: PumpenBild
    tsi: GeraetBild
    grimm: GeraetBild
    update: Any
    simulator: bool
    lauf: LaufBild = field(default_factory=LaufBild)
    selbsttest: SelbsttestBild = field(default_factory=SelbsttestBild)


class Kern:
    """Pumpe, TSI, Grimm, Lauf, Marken, Update und Selbsttest; `befehl(name, wert)` kehrt sofort zurück."""

    LAUF_ENDE_TIMEOUT_S = 20.0

    def __init__(
        self,
        einstellungen: dict[str, dict[str, Any]],
        simulator: bool,
        aktualisierer: Any = None,
        warten: Callable[[float], None] = time.sleep,
        uhr: Callable[[], float] = time.monotonic,
    ) -> None:
        self.einstellungen = einstellungen
        self.simulator = simulator
        self.aktualisierer = aktualisierer
        self.ablage = Ablage(einstellungen.get("ablage", {}).get("basis", "."))
        self._markenbuch = Markenbuch(self.ablage)
        self._lock = threading.RLock()
        self._lauf: Messlauf | None = None
        self._lauf_endet = False
        self._lauf_meldung = ""
        self._letzter_ordner = ""
        self._datei_lauf: dict[str, Messlauf] = {}  # Pfad → Lauf, zu dem die Datei gehört
        self._lauf_dateien: tuple[tuple[str, str], ...] = ()  # (Gerät, Pfad) für das Bild
        self._ende_thread: threading.Thread | None = None
        self._marken: deque[Marke] = deque(maxlen=200)
        self._marken_zahl = 0
        self._selbsttest = SelbsttestBild()
        self.pumpe = PumpenKern(
            einstellungen["pumpe"],
            pumpen_fabrik(simulator),
            warten,
            uhr,
            self._ereignis,
            self._dateimeldung,
        )
        self.tsi = TsiKern(simulator, self._ereignis, self._dateimeldung)
        self.grimm = GrimmKern(simulator, self._ereignis, self._dateimeldung)

    # Marken

    def marke(
        self,
        quelle: str,
        text: str,
        art: str = "info",
        zeit: float | None = None,
        diagramm: str = "",
        y: float | None = None,
    ) -> Marke:
        """Marke setzen: Tagesdatei, Lauf (falls einer läuft), Anzeige, Spalte der Pumpen-CSV.

        Wirft nie: Fehler beim Schreiben werden geloggt und in der Lauf-Leiste gemeldet (die Marke
        steht trotzdem in der Anzeige). Aufrufer sind auch Gerätethreads (Review 0.3.0 H1).
        """
        jetzt = time.time()
        if zeit is None or not math.isfinite(zeit) or abs(zeit - jetzt) > 86400.0:
            zeit = jetzt  # Klick außerhalb plausibler Zeiten (Review 0.3.0 N12)
        m = Marke(zeit, quelle, text, art, diagramm, y, jetzt)
        with self._lock:
            lauf = self._lauf
        # Dateien außerhalb des Kern-Locks schreiben (Lauf und Markenbuch haben eigene Locks)
        try:
            self._markenbuch.eintragen(m)
            if lauf is not None:
                lauf.marke(m)
        except Exception as e:  # noqa: BLE001 – Anzeige geht vor, Fehler melden
            self._fehler_melden("Marke nicht geschrieben", e)
        with self._lock:
            self._marken.append(m)
            self._marken_zahl += 1
        csv_text = f"{quelle}: {text}"
        if abs(m.zeit - jetzt) > 2.0:
            csv_text += f" @{datetime.fromtimestamp(m.zeit):%H:%M:%S}"
        self.pumpe.befehl("marke", csv_text)
        return m

    def _fehler_melden(self, was: str, e: BaseException) -> None:
        log.error("%s: %r", was, e, exc_info=e)
        with self._lock:
            self._lauf_meldung = f"{was}: {e}"

    def _ereignis(self, quelle: str, text: str, art: str = "info") -> None:
        """Rückruf der Geräte-Kerne (deren Threads); wirft nie."""
        try:
            if art == "programm_ende":
                with self._lock:
                    lauf = self._lauf
                    endet = self._lauf_endet
                if lauf is not None and lauf.optionen.ende_mit_programm and not endet:
                    self.marke("Lauf", "Programm fertig: Lauf endet", "lauf")
                    self._lauf_beenden()
                return
            self.marke(quelle, text, art)
        except Exception as e:  # noqa: BLE001
            self._fehler_melden(f"Ereignis {quelle}", e)

    def _dateimeldung(self, geraet: str, pfad: str, offen: bool, zeilen: int) -> None:
        """Rückruf der Geräte-Kerne: Datei offen/zu in den Lauf eintragen; wirft nie."""
        try:
            self._datei_eintragen(geraet, pfad, offen, zeilen)
        except Exception as e:  # noqa: BLE001
            self._fehler_melden(f"lauf.json ({geraet})", e)

    def _datei_eintragen(self, geraet: str, pfad: str, offen: bool, zeilen: int) -> None:
        with self._lock:
            if offen:
                lauf = self._lauf
                if lauf is not None:
                    self._datei_lauf[pfad] = lauf
                    self._lauf_dateien += ((geraet, pfad),)
            else:
                lauf = self._datei_lauf.pop(pfad, None)
        if lauf is None:
            return
        if offen:
            lauf.datei_eroeffnet(geraet, pfad)
        else:
            lauf.datei_geschlossen(pfad, zeilen)

    # Lauf

    def _laufname(self) -> str:
        with self._lock:
            return self._lauf.name if self._lauf is not None else ""

    def _pfad(self, geraet: str, name: str = "") -> Path:
        return self.ablage.datei(geraet, datetime.now(), self._laufname(), name)

    def _lauf_starten(self, w: LaufWunsch) -> None:
        if w.pumpe == "programm":
            if w.programm is None:
                raise programm.ProgrammFehler("kein Programm gewählt")
            w.programm.pruefen(float(self.einstellungen["pumpe"]["luftstrom_max"]))
        belegt = [
            n
            for n, gewaehlt, laeuft in (
                ("Pumpe", bool(w.pumpe), self.pumpe.bild().aktiv),
                ("TSI", w.tsi, self.tsi.laeuft()),
                ("Grimm", w.grimm, self.grimm.laeuft()),
            )
            if gewaehlt and laeuft
        ]
        with self._lock:
            if self._lauf is not None:
                self._lauf_meldung = "Es läuft schon ein Lauf; erst beenden"
                return
            if belegt:  # harte Grenze: ein Gerät gehört ganz oder gar nicht zum Lauf
                self._lauf_meldung = f"{', '.join(belegt)} läuft schon einzeln; erst stoppen"
                return
            if not (w.pumpe or w.tsi or w.grimm):
                self._lauf_meldung = "Kein Gerät für den Lauf gewählt"
                return
            optionen = LaufOptionen(
                pumpe=w.pumpe,
                sollwert_m3h=w.sollwert_m3h if w.pumpe == "sollwert" else None,
                tsi=w.tsi,
                grimm=w.grimm,
                ende_mit_programm=w.ende_mit_programm and w.pumpe == "programm",
            )
            try:
                lauf = Messlauf(
                    self.ablage,
                    w.name,
                    self.simulator,
                    {k: self.einstellungen.get(k, {}) for k in ("pumpe", "pm")},
                    optionen,
                )
            except OSError as e:  # Ordner nicht anlegbar: melden, kein Gerät starten (Review N8)
                self._fehler_melden("Lauf nicht angelegt", e)
                return
            self._lauf = lauf
            self._lauf_dateien = ()
            self._lauf_meldung = ""
            log.info("Lauf gestartet: %s", lauf.ordner)
        self.marke("Lauf", f"Lauf {w.name}".strip() + " · Start", "lauf")
        if w.pumpe == "programm" and w.programm is not None:
            self.befehl("programm_start", w.programm)
        elif w.pumpe == "sollwert":
            self.befehl("pumpe_start", w.sollwert_m3h)
        if w.tsi:
            self.befehl("tsi_start")
        if w.grimm:
            self.befehl("grimm_start")

    def _lauf_beenden(self) -> None:
        """Alle Geräte stoppen, auf das Schließen der Dateien warten, dann den Lauf schließen (Thread)."""
        with self._lock:
            if self._lauf is None or self._lauf_endet:
                return
            self._lauf_endet = True
            lauf = self._lauf

        def ablauf() -> None:
            try:
                # Stopp auch, wenn ein Start der Pumpe noch in der Warteschlange steht: sie ist FIFO,
                # der Stopp kommt also nach dem Start an (Review 0.3.0 M3)
                if self.pumpe.bild().aktiv or lauf.optionen.pumpe:
                    self.pumpe.befehl("stopp")
                stopper = [
                    threading.Thread(target=g.stopp, name=f"{g.geraet}-Stopp", daemon=True)
                    for g in (self.tsi, self.grimm)
                ]
                for t in stopper:
                    t.start()
                frist = time.monotonic() + self.LAUF_ENDE_TIMEOUT_S
                for t in stopper:
                    t.join(max(0.0, frist - time.monotonic()))
                gemeldet = False
                while time.monotonic() < frist:
                    p = self.pumpe.bild()
                    if p.stopp_unbestaetigt and not gemeldet:  # sofort sichtbar (Review M5)
                        self.marke("Fehler", "Lauf-Ende: Pumpe Stopp NICHT bestätigt", "fehler")
                        gemeldet = True
                    with self._lock:
                        offen = [d for d, lf in self._datei_lauf.items() if lf is lauf]
                    if not p.aktiv and not offen:
                        break
                    time.sleep(0.05)
                with self._lock:
                    offen = [d for d, lf in self._datei_lauf.items() if lf is lauf]
                if offen:
                    self.marke(
                        "Fehler", f"Lauf beendet, {len(offen)} Datei(en) noch offen", "fehler"
                    )
                self.marke("Lauf", f"Lauf {lauf.name}".strip() + " · Ende", "lauf")
            except Exception as e:  # noqa: BLE001 – der Zustand unten wird trotzdem zurückgesetzt
                self._fehler_melden("Lauf-Ende", e)
            finally:
                try:
                    lauf.schliessen()
                except Exception as e:  # noqa: BLE001 (Review 0.3.0 H2)
                    self._fehler_melden("Lauf schließen", e)
                finally:
                    with self._lock:
                        self._letzter_ordner = str(lauf.ordner)
                        if self._lauf is lauf:
                            self._lauf = None
                        self._lauf_endet = False
                log.info("Lauf beendet: %s", lauf.ordner)

        t = threading.Thread(target=ablauf, name="Lauf-Ende", daemon=True)
        with self._lock:
            self._ende_thread = t
        t.start()

    # Bild und Befehle

    def bild(self) -> Bild:
        upd = self.aktualisierer.bild() if self.aktualisierer is not None else None
        with self._lock:
            lf = self._lauf
            lauf = LaufBild(
                aktiv=lf is not None,
                endet=self._lauf_endet,
                name=lf.name if lf else "",
                start=lf.start.timestamp() if lf else None,
                ordner=str(lf.ordner) if lf else "",
                letzter_ordner=self._letzter_ordner,
                optionen=lf.optionen if lf else LaufOptionen(),
                dateien=self._lauf_dateien if lf else (),  # ohne I/O-Lock des Laufs (Review M7)
                meldung=self._lauf_meldung,
                marken=tuple(self._marken),
                marken_zahl=self._marken_zahl,
            )
            st = self._selbsttest
        return Bild(
            self.pumpe.bild(), self.tsi.bild(), self.grimm.bild(), upd, self.simulator, lauf, st
        )

    @staticmethod
    def _mit_name(wert: Any) -> tuple[Any, str]:
        """`wert` oder `(wert, name)` → (wert, name)."""
        if isinstance(wert, tuple) and len(wert) == 2 and isinstance(wert[1], str):
            return wert[0], wert[1].strip()
        return wert, ""

    def befehl(self, name: str, wert: Any = None) -> None:
        """Befehle: lauf_start(LaufWunsch), lauf_ende, pumpe_start(m³/h | (m³/h, Name)),
        programm_start(Programm | (Programm, Name)), programm_abbrechen, pumpe_<befehl>,
        tsi_start/grimm_start/pm_start(Name | None), tsi_stopp/grimm_stopp/pm_stopp,
        marke(Text | MarkenWunsch), selbsttest, update_*.

        Ungültige Programme und Läufe lösen `programm.ProgrammFehler` aus (vor jedem Start).
        """
        if name == "lauf_start":
            self._lauf_starten(wert)
        elif name == "lauf_ende":
            self._lauf_beenden()
        elif name == "pumpe_start":
            m3h, mname = self._mit_name(wert)
            self.pumpe.befehl("start", (float(m3h), self._pfad("Pumpe", mname), mname))
        elif name == "programm_start":
            prog, mname = self._mit_name(wert)
            prog.pruefen(float(self.einstellungen["pumpe"]["luftstrom_max"]))
            with self._lock:
                lauf = self._lauf
            if lauf is not None:
                lauf.programm_merken(prog.als_dict())
            # Pfad nur genutzt, wenn die Pumpe noch nicht läuft (sonst bleibt die laufende CSV)
            self.pumpe.befehl("programm_start", (prog, self._pfad("Pumpe", mname), mname))
        elif name == "programm_abbrechen":
            self.pumpe.befehl("programm_abbrechen")
        elif name.startswith("pumpe_"):
            self.pumpe.befehl(name.removeprefix("pumpe_"), wert)
        elif name in ("tsi_start", "grimm_start", "pm_start"):
            geraete = {"tsi_start": (self.tsi,), "grimm_start": (self.grimm,)}.get(
                name, (self.tsi, self.grimm)
            )
            mname = str(wert or "").strip()
            for g in geraete:
                if not g.laeuft():
                    g.start(self.einstellungen["pm"], self._pfad(g.geraet, mname), mname)
        elif name in ("tsi_stopp", "grimm_stopp", "pm_stopp"):
            geraete = {"tsi_stopp": (self.tsi,), "grimm_stopp": (self.grimm,)}.get(
                name, (self.tsi, self.grimm)
            )
            for g in geraete:
                threading.Thread(target=g.stopp, name=f"{g.geraet}-Stopp", daemon=True).start()
        elif name == "marke":
            if isinstance(wert, MarkenWunsch):
                y = wert.y if wert.y is not None and math.isfinite(wert.y) else None
                self.marke("Bediener", wert.text.strip(), "bediener", wert.zeit, wert.diagramm, y)
            elif str(wert or "").strip():
                self.marke("Bediener", str(wert).strip(), "bediener")
        elif name == "selbsttest":
            self._selbsttest_starten()
        elif name == "update_pruefen" and self.aktualisierer is not None:
            self.aktualisierer.pruefen()
        elif name == "update_installieren" and self.aktualisierer is not None:
            self.aktualisierer.installieren()
        else:
            log.warning("unbekannter Befehl %s", name)

    def _selbsttest_starten(self) -> None:
        with self._lock:
            if self._selbsttest.laeuft or not self.darf_aktualisieren():
                return
            self._selbsttest = SelbsttestBild(laeuft=True, text="Selbsttest läuft …")

        def lauf() -> None:
            from partikel import selbsttest

            try:
                ok, text = selbsttest.pruefen(mit_gui=False)
            except Exception as e:
                log.exception("Selbsttest gescheitert")
                ok, text = False, f"Selbsttest gescheitert: {e!r}"
            with self._lock:
                self._selbsttest = SelbsttestBild(False, ok, text)

        threading.Thread(target=lauf, name="Selbsttest", daemon=True).start()

    def darf_aktualisieren(self, bild: Bild | None = None) -> bool:
        """Update, Neustart und Selbsttest nur, wenn kein Gerät misst und kein Lauf läuft."""
        b = bild or self.bild()
        return not (b.pumpe.aktiv or b.tsi.laeuft or b.grimm.laeuft or b.lauf.aktiv)

    def beenden(self) -> bool:
        """Zuerst die Pumpe (Sollwert 0, Port zu), dann TSI und Grimm stoppen, Lauf schließen.

        False, wenn der Pumpen-Thread nicht rechtzeitig endete (Sollwert 0 unsicher, geloggt).
        """
        log.info("beende: Pumpe auf Sollwert 0, TSI und Grimm stoppen")
        sauber = self.pumpe.beenden() and not self.pumpe.bild().stopp_unbestaetigt
        self.tsi.stopp()
        self.grimm.stopp()
        with self._lock:
            ende_thread = self._ende_thread
        if ende_thread is not None:  # laufendes Lauf-Ende abwarten (Review 0.3.0 N9)
            ende_thread.join(self.LAUF_ENDE_TIMEOUT_S + 5.0)
        with self._lock:
            lauf = self._lauf
        if lauf is not None:
            self.marke("Lauf", "PM-Control beendet: Lauf endet", "lauf")
            with self._lock:
                self._lauf = None
                self._letzter_ordner = str(lauf.ordner)
            try:
                lauf.schliessen()
            except Exception as e:  # noqa: BLE001
                self._fehler_melden("Lauf schließen", e)
        self._markenbuch.schliessen()
        return sauber
