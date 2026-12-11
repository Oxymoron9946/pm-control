"""Programmsymbol: ICO liegt im Paket und hat alle Größen aus packaging/symbol.py.

Nach einer Änderung an symbol.py das ICO neu schreiben: python packaging/symbol.py
"""

from __future__ import annotations

import re
import struct
from importlib.resources import files
from pathlib import Path

PROJEKT = Path(__file__).resolve().parents[1]


def test_ico_im_paket_mit_allen_groessen() -> None:
    daten = files("partikel").joinpath("daten/pm_control.ico").read_bytes()
    reserviert, art, anzahl = struct.unpack_from("<HHH", daten)
    assert (reserviert, art) == (0, 1)
    groessen = {struct.unpack_from("<B", daten, 6 + 16 * i)[0] or 256 for i in range(anzahl)}
    quelle = (PROJEKT / "packaging" / "symbol.py").read_text("utf-8")
    erwartet = {int(g) for g in re.search(r"GROESSEN = \(([^)]+)\)", quelle)[1].split(",")}
    assert groessen == erwartet


def test_spec_nutzt_symbol() -> None:
    assert "pm_control.ico" in (PROJEKT / "packaging" / "pm_control.spec").read_text("utf-8")
