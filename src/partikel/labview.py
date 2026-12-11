"""Kleine Nachbildungen von LabVIEW-Funktionen, die die PM-Messsoftware benutzt.

Belege: `partikel/docs/PM_LOGIK.md` (Knoten in `partikel/legacy/labview/pm_extrakt/`).

Bewusste Abweichungen vom LabVIEW-Original
------------------------------------------
* `scan_zahl` liest Zahlen mit Punkt **und** Komma richtig. Das Original ersetzt `.` durch `,` und
  scannt mit dem System-Dezimaltrenner; nur bei deutscher Ländereinstellung stimmt das (L3).
* Datum und Uhrzeit kommen nicht aus der Windows-Ländereinstellung, sondern aus Formatangaben
  (Vorgabe deutsch: TT.MM.JJJJ, hh:mm:ss).
"""

from __future__ import annotations

import re
from datetime import datetime

DATUM_FORMAT = "%d.%m.%Y"
ZEIT_FORMAT = "%H:%M:%S"
LABVIEW_EPOCHE_S = 2082844800.0  # Sekunden von 1904-01-01 bis 1970-01-01 (UTC)

_ZAHL = re.compile(r"\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)")
_WHITESPACE = " \t\r\n"


def trim_whitespace(text: str) -> str:
    """Wie `Trim Whitespace.vi` (beide Enden): Leerzeichen, Tab, CR, LF entfernen."""
    return text.strip(_WHITESPACE)


def scan_zahl(text: str) -> float:
    """Wie `Scan From String` mit `%f`: führende Zahl lesen, Rest ignorieren; ohne Zahl 0.0.

    LabVIEW liefert bei einem Fehlschlag den Vorgabewert 0 (der Fehlerausgang ist im Original nicht
    verdrahtet).
    """
    m = _ZAHL.match(text)
    if not m:
        return 0.0
    return float(m.group(1).replace(",", "."))


def datum_zeit(
    zeitpunkt: datetime, datum_format: str = DATUM_FORMAT, zeit_format: str = ZEIT_FORMAT
) -> tuple[str, str]:
    """Wie `Get Date/Time String` mit Sekunden: (Datum, Uhrzeit) als Text."""
    return zeitpunkt.strftime(datum_format), zeitpunkt.strftime(zeit_format)


def zeitstempel_text(
    zeitpunkt: datetime, datum_format: str = DATUM_FORMAT, zeit_format: str = ZEIT_FORMAT
) -> str:
    """`Timestamp: <Datum> <Uhrzeit>` wie in `TSI_ReadValues.vi` (N1059) und `TSI_Data.vi` (N13229)."""
    datum, zeit = datum_zeit(zeitpunkt, datum_format, zeit_format)
    return f"Timestamp: {datum} {zeit}"


def labview_sekunden(zeitpunkt: datetime) -> float:
    """Sekunden seit 1904-01-01 (LabVIEW-Zeitstempel als DBL, x-Achse des Graphen)."""
    return zeitpunkt.timestamp() + LABVIEW_EPOCHE_S
