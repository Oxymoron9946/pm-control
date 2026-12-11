"""Luftstrom-Pumpe: KOSTAL INVEOR über Modbus RTU (pymodbus 3) und Simulator.

Nachbau des Skripts `frequency_converter.py` (Original unverändert im Arbeits-Repo). Startfolge,
Register und Faktoren wie im Skript; Belege aus den Handbüchern Feldbus MODBUS V1.80 [MB] und INVEOR M
V3.40 [BA].

Startfolge (`Pumpe.start`, wie `set_initial_frequency`): Sollwert 2002 schreiben, Statuswort 1999
lesen, Steuerwort 2001 = 0x0FF7 (Fehler quittieren, PWM aus), Steuerwort 2001 = 0x045F (Lauf),
Sollwert 2002 schreiben; dazwischen 1 s / 0,5 s Pause. Danach je Takt 45 Register ab 999 lesen.

Bewusste Abweichungen vom Skript
--------------------------------
* pymodbus 3 (`device_id=`) statt 2.x (`unit=`).
* Umrechnungen nach [MB S. 17–18] berichtigt: Ausgangsspannung × 1000 V (Skript 400 V), Drehzahl ×
  20000 min⁻¹ / 2¹⁵ (Skript roh); Register 1040 heißt „Ausgänge“ (Skript „error“); dazu das aktuelle
  Fehlerwort 1041 und das Statuswort 1999 (Skript liest es, wertet es nicht aus).
* CSV mit passender Kopfzeile, gleich langen Zeilen und Millisekunden (Skript-Fehler F1, F2, F10).
* `stopp()`: Sollwert 0, optional Steuerwort 0x045E (`stopp_steuerwort`, am Gerät ungeprüft). Das
  Skript hatte keinen Stopp (F3).
* Antworten auf Schreibbefehle werden geprüft; ein Fehler wird gemeldet statt verschluckt (F6–F8).
"""

from __future__ import annotations

import csv
import io
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from partikel.datei import Schreiber

log = logging.getLogger(__name__)

REG_PROZESS = 999  # Prozessdaten Out, 45 Register [MB S. 17–18]
ANZAHL_PROZESS = 46  # 999–1044, mit allen vier aktuellen Fehlerwörtern 1041–1044
REG_STATUS = 1999  # Statuswort [MB S. 15–16]
REG_STEUERWORT = 2001  # [MB S. 22]
REG_SOLLWERT = 2002  # Frequenzsollwert in 0,1 Hz [MB S. 21]

STEUERWORT_QUITTIEREN = 0x0FF7  # Skript „approval_status“
STEUERWORT_LAUF = 0x045F  # Skript „frequency_approval“, laut [MB S. 22] Anlauf
STEUERWORT_STOPP = 0x045E  # Bit 0 = 0: AUS 1, Stillsetzen über Rampe (am Gerät ungeprüft)
BUS_TIMEOUT_S = 5.0  # 6.062, Werkseinstellung [BA S. 95]


class PumpenFehler(RuntimeError):
    """Kommunikation mit dem Umrichter gescheitert."""


@dataclass(frozen=True)
class Groesse:
    """Eine Istgröße aus den Prozessdaten: Index ab 999, Maximum für INT16-Normierung oder None (roh)."""

    name: str
    text: str
    einheit: str
    index: int
    maximum: float | None


# Reihenfolge wie die Spalten des Skripts; Maxima nach [MB S. 17–18]
GROESSEN: tuple[Groesse, ...] = (
    Groesse("frequenz", "Ausgangsfrequenz", "Hz", 0, 400.0),
    Groesse("spannung", "Ausgangsspannung", "V", 1, 1000.0),
    Groesse("motorstrom", "Motorstrom", "A", 2, 100.0),
    Groesse("igbt_temperatur", "IGBT-Temperatur", "°C", 3, 200.0),
    Groesse("zk_spannung", "Zwischenkreisspannung", "V", 4, 1000.0),
    Groesse("sollfrequenz", "Sollfrequenz", "Hz", 5, 400.0),
    Groesse("netzspannung", "Netzspannung", "V", 6, 1000.0),
    Groesse("zk_strom", "Zwischenkreisstrom", "A", 7, 100.0),
    Groesse("innentemperatur", "Innentemperatur", "°C", 8, 200.0),
    Groesse("digitaleingaenge", "Digitaleingänge", "Bits", 15, None),
    Groesse("analogeingang_1", "Analogeingang 1", "V", 16, 10.0),
    Groesse("f_target_ramp", "f_target_ramp", "roh", 18, None),
    Groesse("f_target", "f_target", "roh", 19, None),
    Groesse("pid_istwert", "PID-Istwert", "%", 20, 100.0),
    Groesse("pid_sollwert", "PID-Sollwert", "%", 21, 100.0),
    Groesse("leistung", "Zwischenkreisleistung", "W", 23, 50000.0),
    Groesse("drehzahl", "Drehzahl", "1/min", 30, 20000.0),
    Groesse("drehmoment", "Drehmoment", "Nm", 31, 200.0),
    Groesse("wellenleistung", "Wellenleistung", "W", 32, 25000.0),
    Groesse("betriebszeit", "Betriebszeit", "h", 38, None),
    Groesse("einschaltzyklen", "Einschaltzyklen", "", 39, None),
    Groesse("energie", "Energie", "kWh", 40, 32767.0),
    Groesse("ausgaenge", "Ausgänge", "Bits", 41, None),
    Groesse("fehlerwort", "Fehler Appl. low (aktuell)", "", 42, None),
    Groesse("fehler_appl_high", "Fehler Appl. high (aktuell)", "", 43, None),
    Groesse("fehler_leist_low", "Fehler Leistung low (aktuell)", "", 44, None),
    Groesse("fehler_leist_high", "Fehler Leistung high (aktuell)", "", 45, None),
)
FEHLERWOERTER = {  # Register → Name in GROESSEN; bitkodiert [MB S. 18], Zuordnung Bit→Fehler offen
    1041: "fehlerwort",
    1042: "fehler_appl_high",
    1043: "fehler_leist_low",
    1044: "fehler_leist_high",
}

# Statuswort 1999 [MB S. 16, Tab. 3]: Bit → (Text wenn 1, Text wenn 0 oder "" = nicht anzeigen)
STATUS_BITS: dict[int, tuple[str, str]] = {
    0: ("einschaltbereit", "nicht einschaltbereit"),
    1: ("betriebsbereit", "nicht betriebsbereit"),
    2: ("läuft", ""),
    3: ("Fehler aktiv", ""),
    4: ("", "AUS 2 aktiv"),
    5: ("", "Schnellhalt aktiv"),
    6: ("PWM gesperrt", ""),
    7: ("Warnung", ""),
    8: ("Soll/Ist im Toleranzband", ""),
    9: ("Feldbus", "nicht über Feldbus"),
    10: ("Sollfrequenz erreicht", ""),
}
BIT_FEHLER = 3
BIT_WARNUNG = 7


def status_texte(wort: int) -> list[str]:
    """Statuswort als kurze Texte, z. B. 0x0237 → [einschaltbereit, betriebsbereit, läuft, Feldbus]."""
    texte = []
    for bit, (ein, aus) in STATUS_BITS.items():
        t = ein if wort >> bit & 1 else aus
        if t:
            texte.append(t)
    return texte


def status_kurz(wort: int) -> tuple[str, str]:
    """Ein Zustand statt aller Bits: (Text, Stufe) mit Stufe alarm, warnung, ok oder neutral.

    Vorrang: Fehler aktiv (Bit 3) › Warnung (7) › läuft (2; „Soll erreicht“ mit Bit 10) › bereit (1) ›
    gesperrt (PWM, 6) › nicht bereit. Fehlt Bit 9 (Steuerung über Feldbus), steht „kein Feldbus“ dabei:
    dann wirken Befehle des Programms nicht.
    """

    def bit(n: int) -> bool:
        return bool(wort >> n & 1)

    if bit(BIT_FEHLER):
        text, stufe = "Fehler", "alarm"
    elif bit(BIT_WARNUNG):
        text, stufe = "Warnung", "warnung"
    elif bit(2):
        text, stufe = ("läuft · Soll erreicht" if bit(10) else "läuft"), "ok"
    elif bit(1):
        text, stufe = "bereit", "neutral"
    elif bit(6):
        text, stufe = "gesperrt", "warnung"
    else:
        text, stufe = "nicht bereit", "warnung"
    if not bit(9):
        text += " · kein Feldbus"
        stufe = "alarm" if stufe == "alarm" else "warnung"
    return text, stufe


def status_tabelle(wort: int) -> str:
    """Alle Bits als Text (für den Tooltip): „✓ Bit 2 läuft“ bzw. „– Bit 2 läuft“."""
    zeilen = [f"Statuswort 0x{wort:04X}"]
    for n, (ein, aus) in STATUS_BITS.items():
        name = ein or aus.replace(" aktiv", "")
        zeilen.append(f"{'✓' if wort >> n & 1 else '–'} Bit {n}: {name}")
    return "\n".join(zeilen)


def fehler_bits(werte: dict[str, float]) -> dict[int, list[int]]:
    """Gesetzte Bits je aktuellem Fehlerwort (Register → Bits); leer = kein Fehlerbit gesetzt."""
    bits: dict[int, list[int]] = {}
    for reg, name in FEHLERWOERTER.items():
        wort = int(werte.get(name, 0)) & 0xFFFF
        if gesetzt := [b for b in range(16) if wort >> b & 1]:
            bits[reg] = gesetzt
    return bits


def int16(wert: int) -> int:
    """Register (0…65535) als vorzeichenbehaftete 16-Bit-Zahl."""
    return wert - 65536 if wert > 32767 else wert


def umrechnen(register: list[int], faktor_luftstrom: float) -> dict[str, float]:
    """46 Prozessregister → Istwerte (Einheiten wie in `GROESSEN`) plus `luftstrom` in m³/h.

    Normierte Größen: `int16(roh) / 2¹⁵ × Maximum`; rohe Größen unverändert.
    Luftstrom = Analogeingang 1 [V] × `faktor_luftstrom` (m³/h je V).
    """
    werte: dict[str, float] = {}
    for g in GROESSEN:
        roh = register[g.index]
        werte[g.name] = float(roh) if g.maximum is None else int16(roh) / 2**15 * g.maximum
    werte["luftstrom"] = werte["analogeingang_1"] * faktor_luftstrom
    return werte


def sollwert_register(luftstrom_m3h: float, faktor: float, maximum: float) -> int:
    """Register 2002 aus dem Luftstrom-Sollwert: `int(Luftstrom × faktor)` wie im Skript (0,1 Hz)."""
    if not 0.0 <= luftstrom_m3h <= maximum:
        raise ValueError(f"Luftstrom muss zwischen 0 und {maximum:g} m³/h liegen")
    return int(luftstrom_m3h * faktor)


class InveorVerbindung(Protocol):
    """Registerzugriff (FC 03 lesen, FC 16 schreiben); echt `InveorModbus`, sonst `InveorSimulator`."""

    def lesen(self, adresse: int, anzahl: int) -> list[int]: ...

    def schreiben(self, adresse: int, werte: list[int]) -> None: ...

    def schliessen(self) -> None: ...


class InveorModbus:
    """Modbus RTU über pymodbus 3 (`ModbusSerialClient`)."""

    def __init__(
        self,
        port: str,
        adresse: int = 247,
        baudrate: int = 38400,
        parity: str = "E",
        stopbits: int = 1,
        timeout_s: float = 1.0,
    ) -> None:
        from pymodbus.client import ModbusSerialClient  # nur am Stand nötig (Extra „labor“)

        self.adresse = adresse
        self._client: Any = ModbusSerialClient(
            port,
            baudrate=baudrate,
            bytesize=8,
            parity=parity,
            stopbits=stopbits,
            timeout=timeout_s,
            retries=1,
        )
        if not self._client.connect():
            raise PumpenFehler(f"Port {port} nicht geöffnet")

    def lesen(self, adresse: int, anzahl: int) -> list[int]:
        try:
            antwort = self._client.read_holding_registers(
                adresse, count=anzahl, device_id=self.adresse
            )
        except Exception as e:
            raise PumpenFehler(f"Lesen {adresse}: {e}") from e
        if antwort.isError():
            raise PumpenFehler(f"Lesen {adresse}: {antwort}")
        return list(antwort.registers)

    def schreiben(self, adresse: int, werte: list[int]) -> None:
        try:
            antwort = self._client.write_registers(adresse, werte, device_id=self.adresse)
        except Exception as e:
            raise PumpenFehler(f"Schreiben {adresse}: {e}") from e
        if antwort.isError():
            raise PumpenFehler(f"Schreiben {adresse}: {antwort}")

    def schliessen(self) -> None:
        self._client.close()


class InveorSimulator:
    """Umrichter mit Verdichter als Modell, gleiche Schnittstelle wie `InveorModbus`.

    Läuft, solange das Steuerwort Bit 0 und Bit 3 gesetzt hat und weniger als `BUS_TIMEOUT_S`
    seit dem letzten Telegramm vergangen sind. Die Frequenz folgt dem Sollwert mit `rampe_hz_s`.
    Luftstrom des Modells: 80 m³/h bei 50 Hz, linear (Kennlinie 2BH1 300 ohne Gegendruck).
    Bei Bus-Timeout: Statuswort Bit 3 (Fehler aktiv) und Bit `FEHLERBIT_SIM` in 1041. Welches Bit
    der INVEOR für Fehler 21 setzt, ist nicht belegt (F8); das Bit hier ist nur zur Anschauung.
    """

    FEHLERBIT_SIM = 4

    def __init__(self, uhr: Callable[[], float] = time.monotonic, rampe_hz_s: float = 10.0) -> None:
        self._uhr = uhr
        self.rampe_hz_s = rampe_hz_s
        self.steuerwort = 0
        self.sollwert = 0  # 0,1 Hz
        self.frequenz = 0.0  # Hz
        self.fehlerwort = 0
        self.telegramme: list[tuple[str, int, list[int]]] = []
        self._zuletzt = uhr()
        self._bus = uhr()

    def _fortschreiben(self) -> None:
        jetzt = self._uhr()
        dt, self._zuletzt = jetzt - self._zuletzt, jetzt
        if jetzt - self._bus > BUS_TIMEOUT_S and self.steuerwort & 0x1:
            self.fehlerwort, self.steuerwort = (
                1 << self.FEHLERBIT_SIM,
                0,
            )  # Bus-Timeout (illustrativ)
        laeuft = (self.steuerwort & 0x9) == 0x9
        ziel = min(self.sollwert / 10.0, 50.0) if laeuft else 0.0
        schritt = self.rampe_hz_s * dt
        self.frequenz += max(-schritt, min(schritt, ziel - self.frequenz))
        self._bus = jetzt

    def _register(self) -> list[int]:
        def norm(wert: float, maximum: float) -> int:
            return round(wert / maximum * 2**15) & 0xFFFF

        f = self.frequenz
        luftstrom = 80.0 * f / 50.0
        r = [0] * ANZAHL_PROZESS
        r[0] = norm(f, 400)
        r[1] = norm(230 * f / 50, 1000)
        r[2] = norm(0.2 + 0.01 * f, 100)
        r[3] = norm(30 + 0.1 * f, 200)
        r[4] = norm(565, 1000)
        r[5] = norm(self.sollwert / 10, 400)
        r[6] = norm(400, 1000)
        r[8] = norm(35, 200)
        r[15] = 0x10  # EN-HW gesetzt
        r[16] = norm(luftstrom / 11.55, 10)
        r[23] = norm(250 * (f / 50) ** 3, 50000)
        r[30] = norm(f * 60, 20000)
        r[42] = self.fehlerwort
        return r

    def lesen(self, adresse: int, anzahl: int) -> list[int]:
        self._fortschreiben()
        self.telegramme.append(("lesen", adresse, [anzahl]))
        if adresse == REG_STATUS:
            wort = 0x0237 if self.frequenz > 0 else 0x0233
            if self.fehlerwort:
                wort = (wort | 1 << BIT_FEHLER) & ~0x6  # Fehler aktiv, nicht betriebsbereit/läuft
            return [wort][:anzahl]
        if adresse == REG_PROZESS:
            return self._register()[:anzahl]
        return [0] * anzahl

    def schreiben(self, adresse: int, werte: list[int]) -> None:
        self._fortschreiben()
        self.telegramme.append(("schreiben", adresse, list(werte)))
        if adresse == REG_STEUERWORT:
            self.steuerwort = werte[0]
            if werte[0] & 0x80:
                self.fehlerwort = 0  # Bit 7: Fehler quittieren
        elif adresse == REG_SOLLWERT and (self.steuerwort & 0x440) == 0x440:
            self.sollwert = werte[0]  # nur übernommen bei Bit 6 und 10 [MB S. 21]

    def schliessen(self) -> None:
        pass


@dataclass
class Messung:
    """Eine Abfrage: Zeit, Istwerte (`umrechnen`), Statuswort."""

    zeit: datetime
    werte: dict[str, float]
    statuswort: int


CSV_KOPF = [
    "zeit",
    "sollwert_m3h",
    "luftstrom_m3h",
    "statuswort",
    *(f"{g.name}_{g.einheit}".rstrip("_") for g in GROESSEN),
    "marke",
]


class Pumpe:
    """Ablauf wie das Skript über eine `InveorVerbindung`; `warten` für Tests ersetzbar."""

    def __init__(
        self,
        verbindung: InveorVerbindung,
        faktor_sollwert: float = 4.56,
        faktor_luftstrom: float = 11.55,
        luftstrom_max: float = 110.0,
        stopp_steuerwort: bool = False,
        warten: Callable[[float], None] = time.sleep,
    ) -> None:
        self.v = verbindung
        self.faktor_sollwert = faktor_sollwert
        self.faktor_luftstrom = faktor_luftstrom
        self.luftstrom_max = luftstrom_max
        self.stopp_steuerwort = stopp_steuerwort
        self._warten = warten
        self.sollwert_m3h = 0.0
        self.gestartet = False

    def start(self, luftstrom_m3h: float) -> None:
        """Startfolge wie `set_initial_frequency` (Pausen 1 / 1 / 0,5 / 0,5 / 1 s)."""
        reg = sollwert_register(luftstrom_m3h, self.faktor_sollwert, self.luftstrom_max)
        self.v.schreiben(REG_SOLLWERT, [reg])
        self._warten(1.0)
        self.v.lesen(REG_STATUS, 1)
        self._warten(1.0)
        self.v.schreiben(REG_STEUERWORT, [STEUERWORT_QUITTIEREN])
        self._warten(0.5)
        self.v.schreiben(REG_STEUERWORT, [STEUERWORT_LAUF])
        self._warten(0.5)
        self.v.schreiben(REG_SOLLWERT, [reg])
        self._warten(1.0)
        self.sollwert_m3h, self.gestartet = luftstrom_m3h, True

    def setzen(self, luftstrom_m3h: float) -> None:
        """Neuer Sollwert wie „Set New Air Flow“ (nur Register 2002)."""
        reg = sollwert_register(luftstrom_m3h, self.faktor_sollwert, self.luftstrom_max)
        self.v.schreiben(REG_SOLLWERT, [reg])
        self.sollwert_m3h = luftstrom_m3h

    def stopp(self) -> None:
        """Sollwert 0; mit `stopp_steuerwort` zusätzlich Steuerwort 0x045E."""
        self.v.schreiben(REG_SOLLWERT, [0])
        if self.stopp_steuerwort:
            self.v.schreiben(REG_STEUERWORT, [STEUERWORT_STOPP])
        self.sollwert_m3h, self.gestartet = 0.0, False

    def messen(self) -> Messung:
        """Statuswort und 46 Prozessregister lesen und umrechnen."""
        status = self.v.lesen(REG_STATUS, 1)[0]
        register = self.v.lesen(REG_PROZESS, ANZAHL_PROZESS)
        return Messung(datetime.now(), umrechnen(register, self.faktor_luftstrom), status)


class CsvProtokoll:
    """CSV der Pumpe (Spalten wie das Skript, Spalte `marke` am Ende); Datei bleibt offen (`datei.Schreiber`)."""

    def __init__(self, pfad: Path) -> None:
        self.pfad = Path(pfad)
        self.schreiber = Schreiber(self.pfad)
        self.schreiber.schreiben(_csv_zeile(CSV_KOPF), nicht_zaehlen=True)

    def schreiben(self, m: Messung, sollwert_m3h: float, marke: str = "") -> bool:
        """Eine Zeile; `marke` = Text der Marken seit der letzten Zeile (sonst leer).

        False: Datei gesperrt, Zeile wartet im Puffer (wird nachgeschrieben).
        """
        zeile = [
            m.zeit.isoformat(sep=" ", timespec="milliseconds"),
            f"{sollwert_m3h:g}",
            f"{m.werte['luftstrom']:.3f}",
            m.statuswort,
            *(_zahl(m.werte[g.name]) for g in GROESSEN),
            marke,
        ]
        return self.schreiber.schreiben(_csv_zeile(zeile))

    def schliessen(self) -> str:
        return self.schreiber.schliessen()


def _csv_zeile(werte: Any) -> str:
    puffer = io.StringIO()
    csv.writer(puffer, lineterminator="\r\n").writerow(werte)
    return puffer.getvalue()


def _zahl(x: float) -> str:
    return str(int(x)) if math.isclose(x, round(x)) and abs(x) > 1 else f"{x:.4g}"
