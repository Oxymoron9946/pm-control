"""Messdateien schreiben, auch wenn ein anderes Programm (Excel) sie geöffnet hat.

Bisher wurde jede Zeile mit Öffnen/Anhängen/Schließen geschrieben. Öffnet Excel die Datei, sperrt es sie
unter Windows; das nächste Öffnen scheitert und die Zeile ging verloren (TSI/Grimm: Messung brach ab).

`Schreiber` hält die Datei während der Messung offen (Python öffnet unter Windows mit geteiltem Zugriff;
Excel öffnet sie dann nur lesend). Scheitert ein Schreiben trotzdem, bleibt der Text im Puffer und wird
beim nächsten Aufruf zuerst nachgeschrieben, in der richtigen Reihenfolge. Beim Schließen landet ein
Rest, der nicht mehr geschrieben werden kann, in `<name>.nachtrag<ext>` daneben. Es geht keine Zeile
verloren, solange das Programm läuft.

`kopie_anlegen` kopiert eine Datei zum Ansehen (Excel sperrt dann nur die Kopie).
"""

from __future__ import annotations

import contextlib
import logging
import shutil
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

log = logging.getLogger(__name__)

Oeffner = Callable[[Path], BinaryIO]


def _anhaengen_oeffnen(pfad: Path) -> BinaryIO:
    return pfad.open("ab", buffering=0)


@dataclass(frozen=True)
class DateiBild:
    """Zustand einer Messdatei für die Anzeige."""

    pfad: str = ""
    zeilen: int = 0  # vollständig geschriebene Datensätze
    im_puffer: int = 0  # Datensätze, die auf das Schreiben warten
    gesperrt_seit: float | None = None  # Unix-Zeit des ersten gescheiterten Schreibens
    fehler: str = ""


class Schreiber:
    """Datei offen halten, Datensätze anhängen, bei Sperre puffern; thread-sicher.

    `kodierung` gilt für `schreiben(text)`; `nicht_zaehlen=True` beim Kopf (zählt nicht als Datensatz).
    """

    def __init__(
        self, pfad: Path, kodierung: str = "utf-8", oeffnen: Oeffner = _anhaengen_oeffnen
    ) -> None:
        self.pfad = Path(pfad)
        self.kodierung = kodierung
        self._oeffnen = oeffnen
        self._lock = threading.Lock()
        self._f: BinaryIO | None = None
        self._ausstehend = bytearray()
        self._laengen: deque[tuple[int, bool]] = deque()  # (Restlänge, zählt) je Datensatz
        self.zeilen = 0  # Datensätze in der Hauptdatei
        self.nachtrag = 0  # Datensätze, die beim Schließen in die Nachtrag-Datei gingen
        self.gesperrt_seit: float | None = None
        self.fehler = ""
        self.geschlossen = False
        self.pfad.parent.mkdir(parents=True, exist_ok=True)
        try:  # sofort anlegen und offen halten: die Datei ist ab dem Start sichtbar
            self._f = self._oeffnen(self.pfad)
        except OSError as e:
            log.warning("%s nicht geöffnet (%s); erster Datensatz versucht es erneut", self.pfad, e)

    def schreiben(self, text: str, nicht_zaehlen: bool = False) -> bool:
        """Datensatz anhängen. True = steht in der Datei; False = im Puffer (Datei gesperrt)."""
        daten = text.encode(self.kodierung, errors="replace")
        with self._lock:
            if self.geschlossen:
                raise ValueError(f"{self.pfad.name} ist geschlossen")
            if daten:
                self._ausstehend += daten
                self._laengen.append((len(daten), not nicht_zaehlen))
            return self._leeren()

    def _zu(self) -> None:
        if self._f is not None:
            with contextlib.suppress(OSError):
                self._f.close()
            self._f = None

    def _leeren(self) -> bool:
        """Puffer schreiben, so weit es geht (unter Lock)."""
        while self._ausstehend:
            try:
                if self._f is None:
                    self._f = self._oeffnen(self.pfad)
                n = self._f.write(bytes(self._ausstehend))
            except OSError as e:
                self._zu()
                if self.gesperrt_seit is None:
                    self.gesperrt_seit = time.time()
                    log.warning("%s gesperrt (%s); Datensätze werden gepuffert", self.pfad.name, e)
                self.fehler = str(e)
                return False
            n = n or 0
            if n <= 0:  # nichts geschrieben: wie Sperre behandeln, nicht endlos versuchen
                self._zu()
                if self.gesperrt_seit is None:
                    self.gesperrt_seit = time.time()
                return False
            self._verbuchen(n)
        if self.gesperrt_seit is not None:
            log.info("%s wieder beschreibbar", self.pfad.name)
        self.gesperrt_seit, self.fehler = None, ""
        return True

    def _verbuchen(self, n: int) -> None:
        del self._ausstehend[:n]
        while n > 0 and self._laengen:
            rest, zaehlt = self._laengen[0]
            if n >= rest:
                n -= rest
                self._laengen.popleft()
                self.zeilen += zaehlt
            else:
                self._laengen[0] = (rest - n, zaehlt)
                n = 0

    def bild(self) -> DateiBild:
        with self._lock:
            return DateiBild(
                str(self.pfad),
                self.zeilen,
                sum(1 for _, z in self._laengen if z),
                self.gesperrt_seit,
                self.fehler,
            )

    def schliessen(self, versuche: int = 3, pause_s: float = 0.2) -> str:
        """Puffer schreiben und Datei schließen. Rückgabe: Meldung, wenn ein Nachtrag nötig war."""
        with self._lock:
            if self.geschlossen:
                return ""
            for i in range(versuche):
                if self._leeren():
                    break
                if i + 1 < versuche:
                    time.sleep(pause_s)
            meldung = ""
            if self._ausstehend:
                nachtrag = self.pfad.with_name(f"{self.pfad.stem}.nachtrag{self.pfad.suffix}")
                rest = sum(1 for _, z in self._laengen if z)
                try:
                    with nachtrag.open("ab") as f:
                        f.write(bytes(self._ausstehend))
                    meldung = f"{self.pfad.name} gesperrt: {rest} Datensätze in {nachtrag.name}"
                    self.nachtrag = rest  # nicht in `zeilen`: die stehen in der Hauptdatei (Review N11)
                except OSError as e:
                    meldung = f"{self.pfad.name}: {rest} Datensätze verloren ({e})"
                log.error(meldung)
                self._ausstehend.clear()
                self._laengen.clear()
            self._zu()
            self.geschlossen = True
            return meldung


def kopie_anlegen(pfad: Path | str, ziel: Path | None = None) -> Path:
    """Kopie zum Ansehen anlegen (Vorgabe `%TEMP%/PM-Control/<name>`), auch während geschrieben wird."""
    pfad = Path(pfad)
    ziel_ordner = ziel or Path(tempfile.gettempdir()) / "PM-Control"
    ziel_ordner.mkdir(parents=True, exist_ok=True)
    kopie = ziel_ordner / f"{pfad.stem}_Kopie_{time.strftime('%H%M%S')}{pfad.suffix}"
    shutil.copyfile(pfad, kopie)
    return kopie
