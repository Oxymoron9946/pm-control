"""Ablage je Gerät, Marken und ausdrücklicher Messlauf (ohne Qt).

    <basis>/Messungen/Pumpe/20261211_140203_FilterA_Pumpe.csv     jede Messung eines Geräts, auch im Lauf
    <basis>/Messungen/TSI/20261211_140205_FilterA_TSI.txt          (Inhalt wie LabVIEW)
    <basis>/Messungen/Grimm/20261211_140205_FilterA_Grimm.txt
    <basis>/Messungen/Marken/2026-12-11_marken.csv                 alle Marken des Tages
    <basis>/Läufe/20261211_140203_FilterA/lauf.json, marken.csv   Metadaten und Dateiliste des Laufs

Ein Lauf beginnt und endet nur auf Befehl (Nutzerentscheid 2026-12-11). Jeder Start eines Geräts ergibt
eine neue Datei, jeder Stopp schließt sie. Läuft ein Lauf, trägt die Datei seinen Namen und steht in
`lauf.json`. Thread-sicher: Marken und Dateimeldungen kommen aus GUI- und Gerätethreads.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import threading
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from partikel import __version__, orte
from partikel.datei import Schreiber

log = logging.getLogger(__name__)

GERAETE = ("Pumpe", "TSI", "Grimm")
ENDUNG = {"Pumpe": ".csv", "TSI": ".txt", "Grimm": ".txt"}
MARKEN_KOPF = ("zeit", "quelle", "art", "text", "diagramm", "y", "gesetzt_um")
# Arten von Marken (Farbe und Linienart in gui/theme.py)
ARTEN = ("bediener", "lauf", "start", "stopp", "stufe", "geraet_an", "geraet_aus", "fehler", "info")


@dataclass(frozen=True)
class Marke:
    """Marke im Verlauf. `diagramm`/`y` nur bei platzierten Marken (Schlüssel des Plots, y-Wert)."""

    zeit: float  # Unix-Zeit in s
    quelle: str  # Bediener, Lauf, Pumpe, Programm, TSI, Grimm, Fehler
    text: str
    art: str = "info"
    diagramm: str = ""
    y: float | None = None
    gesetzt: float | None = (
        None  # Unix-Zeit des Setzens (≠ zeit, wenn in die Vergangenheit gesetzt)
    )


def marken_zeile(m: Marke) -> str:
    """Eine Zeile `marken.csv` (Semikolon, UTF-8)."""

    def iso(t: float | None) -> str:
        if t is None:
            return ""
        return datetime.fromtimestamp(t).isoformat(sep=" ", timespec="milliseconds")

    y = "" if m.y is None or not math.isfinite(m.y) else f"{m.y:.6g}"
    puffer = io.StringIO()
    csv.writer(puffer, delimiter=";", lineterminator="\n").writerow(
        [iso(m.zeit), m.quelle, m.art, m.text, m.diagramm, y, iso(m.gesetzt)]
    )
    return puffer.getvalue()


def bereinigen(text: str, laenge: int = 40) -> str:
    """Bezeichnung für Datei- und Ordnernamen: nur Buchstaben, Ziffern, - und _, Leerzeichen → _."""
    text = re.sub(r"\s+", "_", text.strip())
    text = re.sub(r"[^\w\-]", "", text, flags=re.UNICODE)
    return text[:laenge].strip("_-")


def stempel(zeit: datetime) -> str:
    return f"{zeit:%Y%m%d_%H%M%S}"


def _frei(pfad: Path) -> Path:
    """Pfad, der noch nicht existiert (zwei Starts in derselben Sekunde: _2, _3 …)."""
    if not pfad.exists():
        return pfad
    n = 2
    while True:
        kandidat = pfad.with_name(f"{pfad.stem}_{n}{pfad.suffix}")
        if not kandidat.exists():
            return kandidat
        n += 1


class Ablage:
    """Ordner der Messungen und Läufe unter `basis` (Vorgabe `~/Documents/PM-Control`)."""

    def __init__(self, basis: Path | str) -> None:
        self.basis = Path(basis).expanduser()

    @property
    def messungen(self) -> Path:
        return self.basis / "Messungen"

    @property
    def laeufe(self) -> Path:
        return self.basis / "Läufe"

    def geraeteordner(self, geraet: str) -> Path:
        return self.messungen / geraet

    def markenordner(self) -> Path:
        return self.messungen / "Marken"

    def datei(self, geraet: str, start: datetime, lauf: str = "", name: str = "") -> Path:
        """`JJJJMMTT_hhmmss[_<Lauf>][_<Name>]_<Gerät>.<ext>` im Ordner des Geräts (noch nicht angelegt)."""
        teile = [stempel(start), bereinigen(lauf), bereinigen(name), geraet]
        stamm = "_".join(t for t in teile if t)
        ordner = self.geraeteordner(geraet)
        ordner.mkdir(parents=True, exist_ok=True)
        return _frei(ordner / f"{stamm}{ENDUNG.get(geraet, '.txt')}")

    def laufordner(self, start: datetime, name: str) -> Path:
        stamm = "_".join(t for t in (stempel(start), bereinigen(name)) if t)
        self.laeufe.mkdir(parents=True, exist_ok=True)
        ordner = _frei(self.laeufe / stamm)
        ordner.mkdir()
        return ordner


class Markenbuch:
    """Alle Marken des Tages in `Messungen/Marken/<JJJJ-MM-TT>_marken.csv` (neue Datei je Tag)."""

    def __init__(self, ablage: Ablage) -> None:
        self.ablage = ablage
        self._lock = threading.Lock()
        self._tag = ""
        self._schreiber: Schreiber | None = None

    def eintragen(self, m: Marke) -> None:
        tag = f"{datetime.fromtimestamp(m.gesetzt or m.zeit):%Y-%m-%d}"
        with self._lock:
            if tag != self._tag or self._schreiber is None:
                if self._schreiber is not None:
                    self._schreiber.schliessen()
                pfad = self.ablage.markenordner() / f"{tag}_marken.csv"
                neu = not pfad.exists()
                self._schreiber = Schreiber(pfad)
                if neu:
                    self._schreiber.schreiben(";".join(MARKEN_KOPF) + "\n", nicht_zaehlen=True)
                self._tag = tag
            self._schreiber.schreiben(marken_zeile(m))

    def schliessen(self) -> None:
        with self._lock:
            if self._schreiber is not None:
                self._schreiber.schliessen()
                self._schreiber = None


@dataclass(frozen=True)
class LaufOptionen:
    """Was beim Start des Laufs gewählt war (steht in `lauf.json`)."""

    pumpe: str = ""  # "", "sollwert", "programm"
    sollwert_m3h: float | None = None
    tsi: bool = False
    grimm: bool = False
    ende_mit_programm: bool = False


class Messlauf:
    """Ein Lauf: Ordner mit `lauf.json` (Metadaten, Dateien der Geräte) und `marken.csv`."""

    def __init__(
        self,
        ablage: Ablage,
        name: str = "",
        simulator: bool = False,
        einstellungen: dict[str, Any] | None = None,
        optionen: LaufOptionen | None = None,
        start: datetime | None = None,
    ) -> None:
        self.start = start or datetime.now()
        self.name = name.strip()
        self.ordner = ablage.laufordner(self.start, self.name)
        self.optionen = optionen or LaufOptionen()
        self._lock = threading.Lock()
        self._meta: dict[str, Any] = {
            "version": __version__,
            "simulator": simulator,
            "name": self.name,
            "start": self.start.isoformat(timespec="seconds"),
            "ende": None,
            "optionen": asdict(self.optionen),
            "einstellungen": einstellungen or {},
            "programme": [],
            "dateien": [],
        }
        self.geschlossen = False
        self.meta_offen = False
        self._marken = Schreiber(self.ordner / "marken.csv")
        self._marken.schreiben(";".join(MARKEN_KOPF) + "\n", nicht_zaehlen=True)
        self._meta_schreiben()

    def _meta_schreiben(self) -> None:
        """`lauf.json` atomar schreiben; scheitert es (Windows: Virenscanner, OneDrive, Vorschau halten
        die Datei), bleibt der Stand im Speicher und der nächste Aufruf schreibt ihn mit (Review 0.3.0
        H1). `meta_offen` zeigt, ob die Datei hinterherhinkt."""
        text = json.dumps(self._meta, indent=2, ensure_ascii=False, default=str)
        try:
            orte.atomar_schreiben(self.ordner / "lauf.json", text.encode("utf-8"))
        except OSError as e:
            log.warning(
                "lauf.json nicht geschrieben (%s); nächster Versuch beim nächsten Eintrag", e
            )
            self.meta_offen = True
            return
        self.meta_offen = False

    def marke(self, m: Marke) -> None:
        with self._lock:
            if not self.geschlossen:
                self._marken.schreiben(marken_zeile(m))

    def datei_eroeffnet(self, geraet: str, pfad: Path | str) -> None:
        with self._lock:
            if self.geschlossen:
                return
            self._meta["dateien"].append(
                {
                    "geraet": geraet,
                    "datei": str(pfad),
                    "start": datetime.now().isoformat(timespec="seconds"),
                    "ende": None,
                    "datensaetze": None,
                }
            )
            self._meta_schreiben()

    def datei_geschlossen(self, pfad: Path | str, datensaetze: int) -> None:
        """Ende einer Datei eintragen; auch nach dem Schließen des Laufs (Datei schloss verspätet)."""
        with self._lock:
            for d in reversed(self._meta["dateien"]):
                if d["datei"] == str(pfad) and d["ende"] is None:
                    d["ende"] = datetime.now().isoformat(timespec="seconds")
                    d["datensaetze"] = datensaetze
                    break
            self._meta_schreiben()

    def dateien(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(d) for d in self._meta["dateien"]]

    def programm_merken(self, programm: dict[str, Any]) -> None:
        """Gestartetes Sollwert-Programm in lauf.json festhalten."""
        with self._lock:
            self._meta["programme"].append(
                {"start": datetime.now().isoformat(timespec="seconds"), **programm}
            )
            self._meta_schreiben()

    def schliessen(self) -> None:
        with self._lock:
            if self.geschlossen:
                return
            self.geschlossen = (
                True  # zuerst: ein Fehler unten darf den Lauf nicht offen lassen (H2)
            )
            self._meta["ende"] = datetime.now().isoformat(timespec="seconds")
            try:
                self._meta_schreiben()
            finally:
                self._marken.schliessen()
