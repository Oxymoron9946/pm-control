"""Grimm-Partikelmessgerät: serielle Verbindung und Auswertung der N-Zeile wie in LabVIEW.

Nachbau des Grimm-Zweigs von `TSI_Data.vi`. Belege: `partikel/docs/PM_LOGIK.md` §2.1, §4. Modell,
Handbuch und serielle Einstellungen sind noch offen (F2–F4).

Bewusste Abweichungen vom LabVIEW-Original
------------------------------------------
* Das Original stellt die Schnittstelle nicht ein (VISA/MAX am Laborrechner, F3). Hier sind Baudrate
  usw. Parameter von `GrimmSeriell` (Vorgabe 9600 8N1, erschlossen).
* Zahlen werden unabhängig von der Ländereinstellung richtig gelesen (L3).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from partikel.labview import scan_zahl, trim_whitespace, zeitstempel_text

log = logging.getLogger(__name__)

START_BEFEHL = "R\r"  # VISA Write vor der Schleife (N2369/N2264); Bedeutung offen (F4)
# Teile der N-Zeile für PM1, PM2.5, PM4, PM10 (N4082, N4281, N4129, N3987)
PM_TEILE = (5, 4, 3, 2)


class GrimmVerbindung(Protocol):
    """Schnittstelle zum Grimm (echt: `GrimmSeriell`; Simulator: `partikel.simulator.GrimmSimulator`)."""

    def schreiben(self, text: str) -> None: ...

    def lesen(self) -> str: ...

    def schliessen(self) -> None: ...


class GrimmSeriell:
    """Serielle Verbindung (pyserial) wie VISA in `TSI_Data.vi`.

    Lesen (While N2948): je 50 Byte mit Timeout 500 ms aneinanderhängen bis zum ersten Timeout, also
    bis 500 ms Stille. Scheitert das Öffnen, bleibt die Verbindung tot (L8).
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: float = 1,
        timeout_s: float = 0.5,
        stueck: int = 50,
    ) -> None:
        self.stueck = stueck
        self._ser: Any = None
        try:
            import serial  # pyserial, nur am Stand nötig (Extra „labor“)

            self._ser = serial.Serial(
                port,
                baudrate=baudrate,
                bytesize=bytesize,
                parity=parity,
                stopbits=stopbits,
                timeout=timeout_s,
            )
        except (ImportError, OSError, ValueError) as e:  # SerialException ist ein OSError
            log.error("Grimm: %s nicht geöffnet (%s); Lauf ohne Grimm", port, e)

    def schreiben(self, text: str) -> None:
        if self._ser is not None:
            self._ser.write(text.encode("latin-1"))

    def lesen(self) -> str:
        if self._ser is None:
            return ""
        gesamt = b""
        while True:
            daten = self._ser.read(self.stueck)
            gesamt += daten
            if len(daten) < self.stueck:  # Timeout
                break
        return gesamt.decode("latin-1")

    def schliessen(self) -> None:
        if self._ser is not None:
            self._ser.close()
            self._ser = None


@dataclass
class GrimmErgebnis:
    """Ein ausgewerteter Grimm-Datensatz."""

    zeit: datetime
    zeit_text: str
    rohtext: str
    pm_text: tuple[str, str, str, str]  # Rohtexte PM1, PM2.5, PM4, PM10 (für die Datei)
    pm: tuple[float, float, float, float]  # µg/m³ laut Handbuchauszug (für den Graphen)


def teile_wie_labview(zeile: str) -> list[str]:
    """While N2898: an Leerzeichen trennen, leere Teile verwerfen (Tabs bleiben im Teil)."""
    return [t for t in zeile.split(" ") if t != ""]


def auswerten(
    text: str,
    zeit: datetime | None = None,
    datum_format: str = "%d.%m.%Y",
    zeit_format: str = "%H:%M:%S",
) -> GrimmErgebnis | None:
    """Lesetext auswerten wie Case N2225/N3742; None, wenn nichts zu schreiben ist.

    Nur **Zeile 1** (an CR getrennt) zählt (L7). Enthält ihr erster Teil (getrimmt) ein `N`, sind die
    Teile 5, 4, 3, 2 = PM1, PM2.5, PM4, PM10. Fehlen Teile, liefert LabVIEW leere Texte und 0.
    """
    if text == "":
        return None
    zeilen = text.split("\r")
    zeile = zeilen[1] if len(zeilen) > 1 else ""
    teile = teile_wie_labview(zeile)
    kopf = trim_whitespace(teile[0]) if teile else ""
    if "N" not in kopf:
        return None
    roh = tuple(teile[i] if i < len(teile) else "" for i in PM_TEILE)
    zeit = zeit or datetime.now()
    return GrimmErgebnis(
        zeit=zeit,
        zeit_text=zeitstempel_text(zeit, datum_format, zeit_format),
        rohtext=text,
        pm_text=roh,  # type: ignore[arg-type]
        pm=tuple(scan_zahl(r) for r in roh),  # type: ignore[arg-type]
    )
