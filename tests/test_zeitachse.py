"""Zeitachse (Beschriftung) und Ringpuffer des Verlaufsspeichers, ohne Fenster."""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest

pytest.importorskip("pyqtgraph")

from partikel.gui.verlauf import Ring
from partikel.gui.zeitachse import zeit_texte

T0 = datetime(2026, 12, 10, 14, 30, 5).timestamp()


def test_uhrzeit_je_abstand() -> None:
    assert zeit_texte([T0], 10) == ["14:30:05"]
    assert zeit_texte([T0], 300) == ["14:30"]
    assert zeit_texte([T0], 6 * 3600) == ["10.12. 14:30"]


def test_seit_start() -> None:
    assert zeit_texte([T0 + 65], 10, "seit_start", T0) == ["1:05"]
    assert zeit_texte([T0 + 3725], 10, "seit_start", T0) == ["1:02:05"]
    assert zeit_texte([T0 + 3725], 600, "seit_start", T0) == ["1:02"]
    assert zeit_texte([T0 - 30], 10, "seit_start", T0) == ["−0:30"]
    assert zeit_texte([T0], 10, "seit_start", None) == ["14:30:05"]  # ohne Lauf: Uhrzeit


def test_ring_ueberlauf_in_reihenfolge() -> None:
    r = Ring(("a", "b"), kapazitaet=3)
    for i in range(5):
        r.anhaengen(float(i), {"a": i * 10.0})
    assert list(r.zeit()) == [2.0, 3.0, 4.0]
    assert list(r.spalte("a")) == [20.0, 30.0, 40.0]
    assert np.isnan(r.spalte("b")).all()
    assert r.umfang() == (2.0, 4.0)


def test_ring_luecke_unterbricht_kurve() -> None:
    """Stopp, Pause, Start: zwischen den Abschnitten steht NaN (Kurve wird nicht nachgezogen)."""
    r = Ring(("a",), kapazitaet=10)
    r.anhaengen(1.0, {"a": 1.0})
    r.luecke()
    r.luecke()  # doppelt: nur eine Lücke
    r.anhaengen(100.0, {"a": 2.0})
    a = r.spalte("a")
    assert len(a) == 3 and np.isnan(a[1]) and r.zeit()[1] < 100.0
    Ring(("a",)).luecke()  # leer: nichts
