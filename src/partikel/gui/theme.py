"""Farben und Schriften der Oberfläche (neutral; Plotfarben Paul Tol „muted“, farbfehlsichtig geprüft)."""

from __future__ import annotations

from PySide6.QtCore import Qt

HINTERGRUND = "#FFFFFF"
TEXT = "#1A1A1A"
GEDAEMPFT = "#6B6B6B"
OK = "#117733"
WARNUNG = "#B8860B"
ALARM = "#AA3377"
SIMULATOR = "#332288"
MARKE = "#6B6B6B"  # senkrechte Linien der Marken (Rückfall)
SOLLWERT = "#6B6B6B"  # Sollwert-Kurve in der Übersicht
LAUF_BAND = "#E3F1E6"  # Hintergrund der Lauf-Leiste, solange ein Lauf läuft
LAUF_RAND = OK
BLASE_FUELLUNG = "#FFF7D6"  # Sprechblase einer platzierten Marke

# Paul Tol muted: PM1, PM2.5, PM4, PM10 und weitere Kurven
KURVEN = ("#CC6677", "#332288", "#DDCC77", "#117733", "#88CCEE", "#882255", "#44AA99", "#999933")
# ab der 9. Kurve dieselben Farben mit anderer Linienart
LINIEN = (Qt.PenStyle.SolidLine, Qt.PenStyle.DashLine, Qt.PenStyle.DotLine, Qt.PenStyle.DashDotLine)

# Marken je Art: (Farbe, Linienart). Farben aus Tol muted, dazu Linienarten, damit die Art nicht nur an
# der Farbe hängt. Fehler in der Alarmfarbe.
MARKEN_STIL: dict[str, tuple[str, Qt.PenStyle]] = {
    "bediener": ("#882255", Qt.PenStyle.SolidLine),
    "lauf": ("#117733", Qt.PenStyle.SolidLine),
    "start": ("#44AA99", Qt.PenStyle.DashLine),
    "stopp": ("#332288", Qt.PenStyle.DashLine),
    "stufe": ("#999933", Qt.PenStyle.DotLine),
    "geraet_an": ("#88CCEE", Qt.PenStyle.DashDotLine),
    "geraet_aus": ("#88CCEE", Qt.PenStyle.DotLine),
    "fehler": (ALARM, Qt.PenStyle.SolidLine),
    "info": (GEDAEMPFT, Qt.PenStyle.DotLine),
}

# Zustandsfelder (Text + Hintergrund): Stufe aus pumpe.status_kurz bzw. Gerätezustand
ZUSTAND = {
    "ok": ("white", OK),
    "warnung": (TEXT, "#F2D16B"),
    "alarm": ("white", ALARM),
    "neutral": (TEXT, "#E6E6E6"),
}

_ZUSTAND_STIL = "".join(
    f'QLabel[rolle="zustand_{k}"] {{ color: {v[0]}; background: {v[1]}; padding: 2px 8px; '
    "font-weight: 600; border-radius: 3px; }\n"
    for k, v in ZUSTAND.items()
)
_SIM = f"color: white; background: {SIMULATOR}; padding: 2px 8px; font-weight: 600;"
_BAND = f"background: {LAUF_BAND}; border: 2px solid {LAUF_RAND}; border-radius: 4px;"

STIL = f"""
QWidget {{ font-size: 10pt; }}
QLabel[rolle="wert"] {{ font-size: 13pt; font-weight: 600; color: {TEXT}; }}
QLabel[rolle="titel"] {{ color: {GEDAEMPFT}; }}
QLabel[rolle="hinweis"] {{ color: {WARNUNG}; font-weight: 600; }}
QLabel[rolle="alarm"] {{ color: {ALARM}; font-weight: 600; }}
QLabel[rolle="ok"] {{ color: {OK}; }}
QLabel[rolle="simulator"] {{ {_SIM} }}
QLabel[rolle="lauf"] {{ color: {OK}; font-weight: 700; font-size: 11pt; }}
QLabel[rolle="geraet_aus"] {{ color: {GEDAEMPFT}; border: 1px solid #CCCCCC; padding: 2px 6px; }}
{_ZUSTAND_STIL}
QFrame[rolle="lauf_band"] {{ {_BAND} }}
QFrame[rolle="lauf_leer"] {{ border: 1px solid #CCCCCC; border-radius: 4px; }}
QPushButton {{ padding: 4px 12px; }}
QPushButton[rolle="stopp"] {{ color: white; background: {ALARM}; font-weight: 600; }}
QPushButton[rolle="start"] {{ color: white; background: {OK}; font-weight: 600; }}
QPushButton[rolle="start"]:disabled {{ background: #9DBFA6; }}
QPushButton:checked {{ font-weight: 600; }}
"""
