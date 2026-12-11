"""TSI-Partikelmessgerät: Befehle, Befehlswahl, TCP-Verbindung und Auswertung wie in LabVIEW.

Nachbau von `TSI_Data.vi` (TSI-Zweig) und `TSI_ReadValues.vi`. Belege: `partikel/docs/PM_LOGIK.md`
§2.2, §2.3, §3. Modell und Befehlsreferenz des Geräts sind noch offen (F1, F2); die Antwortformate
sind aus dem Diagramm erschlossen.

Bewusste Abweichungen vom LabVIEW-Original
------------------------------------------
* Zahlen werden unabhängig von der Ländereinstellung richtig gelesen (L3, `partikel.labview`).
* Fehler von TCP werden geloggt statt verschluckt (L8); das Verhalten bleibt gleich: Nach einem
  gescheiterten Verbindungsaufbau läuft der Lauf ohne TSI weiter.
* Der Befehl für „Messdaten“ ist einstellbar (Vorgabe wie im Original `RMBINS`, L1).
"""

from __future__ import annotations

import logging
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from typing import Protocol

from partikel.labview import scan_zahl, trim_whitespace, zeitstempel_text

log = logging.getLogger(__name__)

CR = "\r"


class TsiBefehl(IntEnum):
    """Enum `TSI_Commands.ctl` (Werte wie in LabVIEW, Namen in `LABVIEW_NAMEN`)."""

    PROCESSDATA = 0
    ERROR_MESSAGE = 1
    STATUS = 2
    STOP_MESSUNG = 3
    START_MESSUNG = 4
    MESSDATEN = 5
    BIN_CHANNEL_VALUES = 6
    PUMPE_AN = 7
    PUMPE_AUS = 8
    LOGGING_MODE_OFF = 9
    UPDATE = 10


LABVIEW_NAMEN: dict[TsiBefehl, str] = {
    TsiBefehl.PROCESSDATA: "Processdata",
    TsiBefehl.ERROR_MESSAGE: "Error Message",
    TsiBefehl.STATUS: "Status",
    TsiBefehl.STOP_MESSUNG: "Stop Messung",
    TsiBefehl.START_MESSUNG: "Start Messung",
    TsiBefehl.MESSDATEN: "Messdaten",
    TsiBefehl.BIN_CHANNEL_VALUES: "Bin channel values",
    TsiBefehl.PUMPE_AN: "Pumpe an",
    TsiBefehl.PUMPE_AUS: "Pumpe aus",
    TsiBefehl.LOGGING_MODE_OFF: "Logging Mode Off",
    TsiBefehl.UPDATE: "Update",
}

# Case N1051 in TSI_Data.vi (Bilder TSI__Datad2.png … TSI__Datad11.png)
BEFEHLSTEXTE: dict[TsiBefehl, str] = {
    TsiBefehl.BIN_CHANNEL_VALUES: "RMODECHSETUP",
    TsiBefehl.MESSDATEN: "RMBINS",
    TsiBefehl.START_MESSUNG: "MSTART",
    TsiBefehl.STOP_MESSUNG: "MSTOP",
    TsiBefehl.STATUS: "MSTATUS",
    TsiBefehl.ERROR_MESSAGE: "RMMESSAGES",
    TsiBefehl.PROCESSDATA: "RMUNITMEAS",
    TsiBefehl.PUMPE_AN: "MSTARTPUMP",
    TsiBefehl.PUMPE_AUS: "MSTOPPUMP",
    TsiBefehl.LOGGING_MODE_OFF: "WMODELOG 0:0,0/0/0,0:0:0,0,0,0:0:0,0,0,0,0,1,0",
    TsiBefehl.UPDATE: "MUPDATE",
}


def task_aus_name(name: str) -> TsiBefehl:
    """Task aus dem LabVIEW-Namen („Start Messung“) oder dem Enum-Namen (START_MESSUNG)."""
    for befehl, lv in LABVIEW_NAMEN.items():
        if name.strip().lower() in (lv.lower(), befehl.name.lower()):
            return befehl
    raise ValueError(f"unbekannter Task: {name!r}; möglich: {', '.join(LABVIEW_NAMEN.values())}")


class ElapsedTime:
    """Express-VI „Elapsed Time“ mit Auto Reset (N2147): True einmal je abgelaufenem Ziel.

    Der Zeitgeber startet beim ersten Aufruf. `uhr` liefert Sekunden (monoton), für Tests ersetzbar.
    """

    def __init__(self, ziel_s: float, uhr: Callable[[], float] = time.monotonic) -> None:
        self.ziel_s = ziel_s
        self._uhr = uhr
        self._start: float | None = None
        self.vergangen_s = 0.0

    def __call__(self) -> bool:
        jetzt = self._uhr()
        if self._start is None:
            self._start = jetzt
        self.vergangen_s = jetzt - self._start
        if self.vergangen_s >= self.ziel_s:
            self._start = jetzt  # Auto Reset
            return True
        return False


@dataclass
class Befehlswahl:
    """Befehlswahl je Durchlauf (§2.3): gestapeltes Schieberegister i−1/i−2, anfangs False.

    Bei Task „Start Messung“: i−1 False → Stop Messung, sonst i−2 False → Start Messung, sonst
    Messdaten. Gespeichert wird `Time has Elapsed ? False : (Task = Start Messung)` (N4863).
    """

    zeitgeber: ElapsedTime
    vorher1: bool = False
    vorher2: bool = False

    def naechster(self, task: TsiBefehl) -> TsiBefehl:
        """Befehl dieses Durchlaufs; schiebt das Register weiter."""
        start = task == TsiBefehl.START_MESSUNG
        if start:
            if not self.vorher1:
                befehl = TsiBefehl.STOP_MESSUNG
            elif not self.vorher2:
                befehl = TsiBefehl.START_MESSUNG
            else:
                befehl = TsiBefehl.MESSDATEN
            abgelaufen = self.zeitgeber()  # läuft nur im Fall „Start Messung“ (Case N2502)
        else:
            befehl = task
            abgelaufen = False
        neu = False if abgelaufen else start
        self.vorher2, self.vorher1 = self.vorher1, neu
        return befehl


class TsiVerbindung(Protocol):
    """Schnittstelle zum TSI (echt: `TsiTcp`; Simulator: TCP auf localhost)."""

    def senden(self, text: str) -> int: ...

    def lesen(self) -> str: ...

    def schliessen(self) -> None: ...


class TsiTcp:
    """TCP-Verbindung wie in `TSI_Data.vi`: Befehl + CR schreiben; lesen bis 200 ms Stille.

    Lesen (While N809): TCP Read „standard“, 50 Byte, Timeout 200 ms, Stücke aneinanderhängen, Ende
    beim ersten Timeout oder Fehler. Scheitert der Verbindungsaufbau, bleibt die Verbindung tot und
    `senden`/`lesen` tun nichts (wie das Original, L8).
    """

    def __init__(
        self,
        adresse: str,
        port: int,
        timeout_s: float = 0.2,
        stueck: int = 50,
        aufbau_timeout_s: float = 5.0,
    ) -> None:
        self.timeout_s = timeout_s
        self.stueck = stueck
        self._sock: socket.socket | None = None
        try:
            self._sock = socket.create_connection((adresse, port), timeout=aufbau_timeout_s)
        except OSError as e:
            log.error("TSI: Verbindung zu %s:%s gescheitert (%s); Lauf ohne TSI", adresse, port, e)

    @property
    def verbunden(self) -> bool:
        return self._sock is not None

    def senden(self, text: str) -> int:
        """Text + CR senden; Rückgabe = geschriebene Byte (`bytes written`), 0 ohne Verbindung."""
        if self._sock is None:
            return 0
        daten = (text + CR).encode("latin-1")
        try:
            self._sock.sendall(daten)
        except OSError as e:
            log.error("TSI: Senden gescheitert (%s)", e)
            return 0
        return len(daten)

    def _stueck_lesen(self) -> tuple[bytes, bool]:
        """Ein TCP Read „standard“: bis `stueck` Byte oder Timeout. (Daten, Ende?)"""
        assert self._sock is not None
        daten = b""
        frist = time.monotonic() + self.timeout_s
        while len(daten) < self.stueck:
            rest = frist - time.monotonic()
            if rest <= 0:
                return daten, True
            self._sock.settimeout(rest)
            try:
                neu = self._sock.recv(self.stueck - len(daten))
            except TimeoutError:
                return daten, True
            except OSError as e:
                log.error("TSI: Lesen gescheitert (%s)", e)
                return daten, True
            if not neu:  # Gegenstelle hat geschlossen (LabVIEW-Fehler 66)
                return daten, True
            daten += neu
        return daten, False

    def lesen(self) -> str:
        """Antwort lesen, bis ein Lesen mit Timeout/Fehler endet oder nach Daten leer bleibt."""
        if self._sock is None:
            return ""
        gesamt = b""
        while True:
            daten, ende = self._stueck_lesen()
            if not daten and gesamt:
                break
            gesamt += daten
            if ende:
                break
        return gesamt.decode("latin-1")

    def schliessen(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None


# --- Auswertung wie TSI_ReadValues.vi ------------------------------------------------------------

ZEILEN_NAMEN = (
    "Current second in set, Current second in sample, Valid sample",
    "Live Bin 1 dC ...  Live Bin 16 dC, Live Bin > than Bin 16 dC",
    "Live Bin 1 dN ...  Live Bin 16 dN, Live Bin > than Bin 16 dN",
    "Live Bin 1 dn/dD ...  Live Bin 16 dn/dD, Live Bin > than Bin 16 dn/dD",
    "Live Bin 1 dN/dlogD ...  Live Bin 16 dN/dlogD, Live Bin > than Bin 16 dN/dlogD",
    "Live Bin 1 dM ...  Live Bin 16 dM, Live Bin > than Bin 16 dM",
    "Live Bin 1 dM/dD ...  Live Bin 16 dM/dD, Live Bin > than Bin 16 dM/dD",
    "Live Bin 1 dM/dlogD ...  Live Bin 16 dM/dlogD, Live Bin > than Bin 16 dM/dlogD",
    "Live Total dC, Live Total dN, Live Total dM",
)
ZEILE_DM = 5
# Anzahl summierter Bins ab Bin 1 (Array Subset N878, N1181, N1972, N2055)
PM_ANZAHL_BINS = {"PM 1": 6, "PM 2.5": 10, "PM 4": 12, "PM 10": 17}
KEIN_WERT = -1.0


def pm_aus_bins(werte: list[float]) -> tuple[float, float, float, float]:
    """PM1, PM2.5, PM4, PM10 als Summe der ersten 6/10/12/17 Werte der dM-Zeile (Einheit wie Gerät).

    Wie Array Subset + Add Array Elements: Sind weniger Werte da, wird über die vorhandenen summiert.
    """
    s = [sum(werte[:n]) for n in PM_ANZAHL_BINS.values()]
    return s[0], s[1], s[2], s[3]


def zeilen_wie_labview(text: str) -> list[str]:
    """Zeilen wie While N139: an `\\n` trennen, Ende bei Zeile „0,0,1“ (getrimmt) oder Textende."""
    zeilen: list[str] = []
    for zeile in text.split("\n"):
        zeilen.append(zeile)
        if trim_whitespace(zeile) == "0,0,1":
            break
    return zeilen


@dataclass
class TsiErgebnis:
    """Ergebnis von `TsiAuswertung.auswerten` (Ausgänge von `TSI_ReadValues.vi`)."""

    zeit: datetime
    zeit_text: str
    pm: tuple[float, float, float, float]
    pm_text: tuple[str, str, str, str]
    set_end: bool
    zeilen: list[str] = field(default_factory=list)

    @property
    def gueltig(self) -> bool:
        """PM1 ≠ −1 (nur dann geht der Punkt in den Graphen, N1899)."""
        return self.pm[0] != KEIN_WERT


@dataclass
class TsiAuswertung:
    """`TSI_ReadValues.vi` mit Zustand: `pm_text` bleibt bei ungültiger Antwort stehen (L6)."""

    datum_format: str = "%d.%m.%Y"
    zeit_format: str = "%H:%M:%S"
    pm_text: tuple[str, str, str, str] = ("0.000", "0.000", "0.000", "0.000")

    def auswerten(self, antwort: str, zeit: datetime | None = None) -> TsiErgebnis:
        """Getrimmte TSI-Antwort auswerten.

        Ist die letzte gelesene Zeile „0,0,0“ oder „0,0,1“, ist PM = (−1, −1, −1, −1) und die Textwerte
        bleiben die des vorigen Aufrufs. Sonst PM aus der dM-Zeile (Index 5), Werte an `,` getrennt.
        """
        zeit = zeit or datetime.now()
        zeilen = zeilen_wie_labview(antwort)
        letzte = trim_whitespace(zeilen[-1])
        set_end = letzte == "0,0,1"
        if set_end or letzte == "0,0,0":
            pm = (KEIN_WERT,) * 4
        else:
            dm = zeilen[ZEILE_DM] if len(zeilen) > ZEILE_DM else ""
            werte = [scan_zahl(t) for t in dm.split(",")]
            pm = pm_aus_bins(werte)
            self.pm_text = tuple(f"{x:.3f}" for x in pm)  # type: ignore[assignment]
        return TsiErgebnis(
            zeit=zeit,
            zeit_text=zeitstempel_text(zeit, self.datum_format, self.zeit_format),
            pm=pm,  # type: ignore[arg-type]
            pm_text=self.pm_text,
            set_end=set_end,
            zeilen=zeilen,
        )


def auswerten_noetig(befehl: TsiBefehl, antwort: str) -> bool:
    """`x .and. y?` (N2920): Befehl „Messdaten“ und erstes Zeichen der Antwort nicht `0`."""
    return befehl == TsiBefehl.MESSDATEN and antwort[:1] != "0"
