"""Dateien und Verlauf wie in `TSI_Data.vi` (Belege: `partikel/docs/PM_LOGIK.md` §5, §6).

Bewusste Abweichungen vom LabVIEW-Original
------------------------------------------
* Ordner ist ein Parameter (Original fest `C:\\temp\\`).
* Der Verlauf hält die Punkte als Liste (neueste zuerst) statt als 2D-Feld; die Grenze 3600 ist gleich.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from partikel.labview import datum_zeit, labview_sekunden

CR = "\r"
TAB = "\t"
KODIERUNG = "cp1252"  # LabVIEW unter Windows schreibt Text in der Systemkodierung
MAX_PUNKTE = 3600  # „Save memory“ (N7018, N10256)


def dateinamen(
    start: datetime, ordner: Path, datum_format: str = "%d.%m.%Y", zeit_format: str = "%H:%M:%S"
) -> tuple[Path, Path]:
    """(TSI-Datei, Grimm-Datei) wie N3525 … N5543.

    Datum + Uhrzeit verketten, `.` und `:` entfernen, dann Teilstrings [4:8] [2:4] [0:2] „_“ [8:14]
    „_“. Bei deutschem Datumsformat ergibt das `JJJJMMTT_hhmmss_TSI.txt` (F5). Andere Formate werden
    genauso zerschnitten wie im Original.
    """
    datum, zeit = datum_zeit(start, datum_format, zeit_format)
    s = (datum + zeit).replace(".", "").replace(":", "")
    stamm = s[4:8] + s[2:4] + s[0:2] + "_" + s[8:14] + "_"
    return ordner / (stamm + "TSI.txt"), ordner / (stamm + "Grimm.txt")


def tsi_datensatz(zeit_text: str, antwort: str, pm_text: tuple[str, str, str, str]) -> str:
    """Datensatz der TSI-Datei (N1814, N625): Zeitstempel, getrimmte Antwort, „Calculated PM“."""
    return zeit_text + CR + antwort + CR + "Calculated PM" + TAB + TAB.join(pm_text) + CR


def grimm_datensatz(zeit_text: str, rohtext: str, pm_text: tuple[str, str, str, str]) -> str:
    """Datensatz der Grimm-Datei (N12944, N444): Zeitstempel, Lesetext, „PM“ mit Rohtexten."""
    return zeit_text + CR + rohtext + CR + "PM" + TAB + TAB.join(pm_text) + CR


def anhaengen(pfad: Path, text: str) -> None:
    """Open/Create, ans Ende, schreiben, schließen; Zeilenenden unverändert (nur CR, L4)."""
    pfad.parent.mkdir(parents=True, exist_ok=True)
    with pfad.open("ab") as f:
        f.write(text.encode(KODIERUNG, errors="replace"))


@dataclass
class Verlauf:
    """Punkte für den Graphen: (Zeit in s seit 1904, PM1, PM2.5, PM4, PM10), neueste zuerst."""

    punkte: deque[tuple[float, float, float, float, float]] = field(
        default_factory=lambda: deque(maxlen=MAX_PUNKTE)
    )

    def hinzufuegen(self, zeit: datetime, pm: tuple[float, float, float, float]) -> None:
        self.punkte.appendleft((labview_sekunden(zeit), *pm))
