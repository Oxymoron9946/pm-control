"""Simulatoren für TSI (TCP-Server auf localhost) und Grimm (gleiche Schnittstelle wie seriell).

Die Antwortformate sind aus `TSI_ReadValues.vi` und dem Handbuchauszug im Diagramm erschlossen
(`partikel/docs/PM_LOGIK.md` §3, §4), nicht an den Geräten geprüft (F1–F4). Sie reichen, um den Lauf
und die Dateien durchzuspielen; Zahlenwerte sind erfunden.

TSI: jeder Befehl endet mit CR. `RMBINS`/`RMMEAS` → 9 Zeilen wie `TSI_ReadValues` sie erwartet
(Zeile 0 „Sekunde im Satz, Sekunde in der Probe, gültig“, Zeilen 1–7 je 17 Werte, Zeile 8 Summen),
getrennt mit LF, am Ende CR LF. Andere Befehle → `OK` CR LF.

Grimm: nach `R` CR alle `intervall_s` ein Datensatz aus P-Zeile, N-Zeile und C-Zeilen (Beispiel
„Intervall 6 Sekunden“ aus dem Handbuchauszug), Zeilenende CR LF.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from collections.abc import Callable
from typing import Self

log = logging.getLogger(__name__)

# dM-Zeile: Werte je Bin (17 = 16 Bins + „> Bin 16“), daraus PM1=0,6 PM2.5=1,0 PM4=1,2 PM10=1,7
DM_WERTE = (0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1)
GRIMM_BEISPIEL = (
    "P   0  0  0  0  0  0  0  0  0  0",
    (
        "N0     29.8     19.7     14.1     12.0      7.0      7.7     57.2     20.1     14.1     18.6"
        "     11.4      6.5   214770"
    ),
    "C0:    21477    14053     9404     6020     3540     1722      947      625",
    "C0;      275      156      111       68       40       19       10        9",
)


def tsi_messdaten(sekunde: int) -> str:
    """Synthetische Antwort auf `RMBINS`/`RMMEAS` (Format wie `TSI_ReadValues` es liest)."""
    zeile_bins = ",".join(f"{w:.4f}" for w in DM_WERTE)
    zeilen = [f"{sekunde},{sekunde},1"] + [zeile_bins] * 7 + ["1.0,2.0,3.0"]
    return "\n".join(zeilen) + "\r\n"


class TsiSimulator:
    """TCP-Server auf 127.0.0.1 (Port frei gewählt), ein Client, Befehle mit CR.

    Gebrauch: `with TsiSimulator() as sim: TsiTcp("127.0.0.1", sim.port)`. `befehle` sammelt die
    empfangenen Befehle (für Tests).
    """

    def __init__(self, antwort: Callable[[str], str] | None = None) -> None:
        self._antwort = antwort or self._standard
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._server.getsockname()[1]
        self.befehle: list[str] = []
        self.gemessen = False
        self._sekunde = 0
        self._halt = threading.Event()
        self._thread = threading.Thread(target=self._laufen, name="TsiSimulator", daemon=True)

    def _standard(self, befehl: str) -> str:
        if befehl == "MSTART":
            self.gemessen, self._sekunde = True, 0
        elif befehl == "MSTOP":
            self.gemessen = False
        if befehl in ("RMBINS", "RMMEAS"):
            self._sekunde += 1
            return tsi_messdaten(self._sekunde) if self.gemessen else "0,0,0\r\n"
        return "OK\r\n"

    def _laufen(self) -> None:
        self._server.settimeout(0.1)
        while not self._halt.is_set():
            try:
                verbindung, _ = self._server.accept()
            except TimeoutError:
                continue
            with verbindung:
                verbindung.settimeout(0.1)
                puffer = b""
                while not self._halt.is_set():
                    try:
                        neu = verbindung.recv(1024)
                    except TimeoutError:
                        continue
                    if not neu:
                        break
                    puffer += neu
                    while b"\r" in puffer:
                        zeile, puffer = puffer.split(b"\r", 1)
                        befehl = zeile.decode("latin-1").strip()
                        self.befehle.append(befehl)
                        verbindung.sendall(self._antwort(befehl).encode("latin-1"))

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._halt.set()
        self._thread.join(timeout=2)
        self._server.close()


class GrimmSimulator:
    """Grimm mit derselben Schnittstelle wie `partikel.grimm.GrimmSeriell`.

    `lesen` wartet wie ein VISA-Timeout `timeout_s` (für Tests 0) und liefert einen Datensatz, wenn
    seit dem letzten `intervall_s` vergangen sind und `R` empfangen wurde, sonst "".
    """

    def __init__(
        self,
        intervall_s: float = 6.0,
        timeout_s: float = 0.5,
        uhr: Callable[[], float] = time.monotonic,
    ) -> None:
        self.intervall_s = intervall_s
        self.timeout_s = timeout_s
        self._uhr = uhr
        self._gestartet = False
        self._letzter: float | None = None
        self.geschrieben: list[str] = []

    def schreiben(self, text: str) -> None:
        self.geschrieben.append(text)
        if text.strip() == "R":
            self._gestartet = True
            self._letzter = self._uhr()

    def lesen(self) -> str:
        if self.timeout_s:
            time.sleep(self.timeout_s)
        if not self._gestartet or self._letzter is None:
            return ""
        jetzt = self._uhr()
        if jetzt - self._letzter < self.intervall_s:
            return ""
        self._letzter = jetzt
        return "".join(z + "\r\n" for z in GRIMM_BEISPIEL)

    def schliessen(self) -> None:
        self._gestartet = False
