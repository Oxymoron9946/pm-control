"""Programmsymbol von PM-Control zeichnen und als ICO schreiben (alle Windows-Größen).

Motiv: Luftstrom (zwei Stromlinien) mit drei Partikeln verschiedener Größe (PM10, PM2.5, PM1) auf
dunklem Grund; Farben aus Paul Tol „muted“ wie die Plots. Unter 32 px ohne Stromlinien, damit die
Partikel erkennbar bleiben.

Aufruf im Projektordner (braucht PySide6):
    python packaging/symbol.py                     # schreibt src/partikel/daten/pm_control.ico
    python packaging/symbol.py --png vorschau.png  # zusätzlich eine 256-px-Vorschau
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen

PROJEKT = Path(__file__).resolve().parents[1]
ZIEL = PROJEKT / "src" / "partikel" / "daten" / "pm_control.ico"
GROESSEN = (16, 20, 24, 32, 40, 48, 64, 128, 256)

GRUND = "#332288"  # Tol indigo
STROM = "#FFFFFF"  # mit Deckkraft 150/255
# (x, y, Radius) in Einheiten von 0..1, Farbe: groß = PM10, mittel = PM2.5, klein = PM1
PARTIKEL = (
    (0.66, 0.36, 0.165, "#DDCC77"),
    (0.40, 0.66, 0.115, "#CC6677"),
    (0.30, 0.30, 0.075, "#88CCEE"),
)


def zeichnen(n: int) -> QImage:
    bild = QImage(n, n, QImage.Format.Format_ARGB32)
    bild.fill(Qt.GlobalColor.transparent)
    p = QPainter(bild)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rand = 0.0 if n <= 24 else n * 0.03
    flaeche = QRectF(rand, rand, n - 2 * rand, n - 2 * rand)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(GRUND))
    p.drawRoundedRect(flaeche, n * 0.2, n * 0.2)

    if n >= 32:
        strom = QColor(STROM)
        strom.setAlpha(150)
        stift = QPen(strom, max(1.5, n * 0.035))
        stift.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(stift)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for y0 in (0.50, 0.80):
            weg = QPainterPath(QPointF(n * 0.12, n * y0))
            weg.cubicTo(
                n * 0.38, n * (y0 - 0.16), n * 0.62, n * (y0 + 0.12), n * 0.88, n * (y0 - 0.06)
            )
            p.drawPath(weg)

    p.setPen(Qt.PenStyle.NoPen)
    skala = 1.0 if n >= 32 else 1.25  # kleine Größen: Partikel etwas größer
    for x, y, r, farbe in PARTIKEL:
        p.setBrush(QColor(farbe))
        rr = r * n * skala
        p.drawEllipse(QPointF(x * n, y * n), rr, rr)
    p.end()
    return bild


def _png(bild: QImage) -> bytes:
    daten = QByteArray()
    puffer = QBuffer(daten)
    puffer.open(QIODevice.OpenModeFlag.WriteOnly)
    bild.save(puffer, "PNG")
    return bytes(daten.data())


def ico(groessen: tuple[int, ...] = GROESSEN) -> bytes:
    """ICO mit PNG-Einträgen (Windows Vista und neuer), ohne Bildformat-Plugin."""
    bilder = [(g, _png(zeichnen(g))) for g in groessen]
    kopf = struct.pack("<HHH", 0, 1, len(bilder))
    versatz = 6 + 16 * len(bilder)
    verzeichnis, inhalt = b"", b""
    for g, png in bilder:
        b = 0 if g >= 256 else g
        verzeichnis += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(png), versatz + len(inhalt))
        inhalt += png
    return kopf + verzeichnis + inhalt


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--png", type=Path, help="zusätzlich eine 256-px-Vorschau schreiben")
    a = ap.parse_args(argv)
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    ZIEL.write_bytes(ico())
    print(f"geschrieben: {ZIEL}")
    if a.png:
        zeichnen(256).save(str(a.png), "PNG")
        print(f"Vorschau: {a.png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
