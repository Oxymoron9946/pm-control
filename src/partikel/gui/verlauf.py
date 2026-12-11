"""Gemeinsamer Verlaufsspeicher der Oberfläche: Ringpuffer (numpy) für Pumpe, TSI, Grimm und Marken.

Wird im GUI-Thread aus `Kern.bild()` gefüllt (`aufnehmen`); alle Ansichten (Übersicht, Pumpe,
PM-Messung) lesen nur daraus. Kapazität 24 h bei 1 Messung je Sekunde; die vollständigen Daten
stehen ohnehin in den Messdateien.

Lücken: Nach Stopp und neuem Start eines Geräts (neue `sitzung`) oder wenn die Pumpe die Verbindung
verliert, kommt eine NaN-Zeile in den Ring. Mit `connect="finite"` endet die Kurve dort, statt die Pause
als gerade Linie „nachzuziehen“ (Rückmeldung des Nutzers 2026-12-11).
"""

from __future__ import annotations

import math

import numpy as np

from partikel import pumpe
from partikel.kern import Bild
from partikel.lauf import Marke

KAPAZITAET = 24 * 3600
PUMPEN_SPALTEN = ("luftstrom", *(g.name for g in pumpe.GROESSEN), "sollwert")
PM_SPALTEN = ("pm1", "pm25", "pm4", "pm10")


class Ring:
    """Begrenzter Verlauf: Spalte 0 = Zeit (Unix, s), dann `spalten`; höchstens `kapazitaet` Zeilen.

    Gespeichert in einem doppelt langen Feld: Lesen liefert eine Ansicht ohne Kopie (wichtig bei
    5 Hz im GUI-Thread); nur alle `kapazitaet` Zeilen wird einmal nach vorn verschoben.
    """

    def __init__(self, spalten: tuple[str, ...], kapazitaet: int = KAPAZITAET) -> None:
        self.spalten = spalten
        self.kapazitaet = kapazitaet
        self._index = {n: i + 1 for i, n in enumerate(spalten)}
        self._daten = np.full((2 * kapazitaet, len(spalten) + 1), np.nan)
        self._ende = 0
        self.anzahl = 0

    def anhaengen(self, zeit: float, werte: dict[str, float] | tuple[float, ...]) -> None:
        if self._ende == len(self._daten):
            k = self.kapazitaet
            self._daten[: k - 1] = self._daten[self._ende - (k - 1) : self._ende]
            self._ende = k - 1
        zeile = self._daten[self._ende]
        zeile[:] = np.nan
        zeile[0] = zeit
        if isinstance(werte, dict):
            for n, i in self._index.items():
                zeile[i] = werte.get(n, math.nan)
        else:
            zeile[1 : 1 + len(werte)] = werte
        self._ende += 1
        self.anzahl = min(self.anzahl + 1, self.kapazitaet)

    def luecke(self) -> None:
        """NaN-Zeile direkt nach dem letzten Punkt: die Kurve wird dort unterbrochen."""
        if self.anzahl == 0:
            return
        letzte = self._daten[self._ende - 1]
        if np.isnan(letzte[1:]).all():  # schon eine Lücke
            return
        self.anhaengen(float(letzte[0]) + 1e-3, ())

    def _geordnet(self, spalte: int) -> np.ndarray:
        return self._daten[self._ende - self.anzahl : self._ende, spalte]

    def zeit(self) -> np.ndarray:
        return self._geordnet(0)

    def spalte(self, name: str) -> np.ndarray:
        return self._geordnet(self._index[name])

    def umfang(self) -> tuple[float, float] | None:
        if self.anzahl == 0:
            return None
        t = self.zeit()
        return float(np.nanmin(t)), float(np.nanmax(t))


class VerlaufSpeicher:
    """Alle Verläufe; `aufnehmen(bild)` liefert, was neu ist (pumpe, tsi, grimm, marken)."""

    def __init__(self, kapazitaet: int = KAPAZITAET) -> None:
        self.pumpe = Ring(PUMPEN_SPALTEN, kapazitaet)
        self.tsi = Ring(PM_SPALTEN, kapazitaet)
        self.grimm = Ring(PM_SPALTEN, kapazitaet)
        self.alle_marken: list[Marke] = []
        self.marken_aus: set[str] = set()  # ausgeblendete Arten
        self.marken: list[Marke] = []  # sichtbare Marken (für die Ansichten)
        self._zaehler = {"pumpe": 0, "tsi": 0, "grimm": 0, "marken": 0}
        self._sitzung = {"pumpe": 0, "tsi": 0, "grimm": 0}
        self._pumpe_ok = True

    def setze_marken_aus(self, arten: set[str]) -> None:
        self.marken_aus = set(arten)
        self.marken = [m for m in self.alle_marken if m.art not in self.marken_aus]

    def aufnehmen(self, bild: Bild) -> set[str]:
        neu: set[str] = set()
        p = bild.pumpe
        if p.sitzung != self._sitzung["pumpe"] or (self._pumpe_ok and not p.kommunikation_ok):
            self.pumpe.luecke()
            self._sitzung["pumpe"] = p.sitzung
        self._pumpe_ok = p.kommunikation_ok
        if p.messungen != self._zaehler["pumpe"] and p.zeit is not None and p.kommunikation_ok:
            self._zaehler["pumpe"] = p.messungen
            self.pumpe.anhaengen(p.zeit.timestamp(), p.werte | {"sollwert": p.sollwert_m3h})
            neu.add("pumpe")
        for name, g in (("tsi", bild.tsi), ("grimm", bild.grimm)):
            ring: Ring = getattr(self, name)
            if g.sitzung != self._sitzung[name]:
                ring.luecke()
                self._sitzung[name] = g.sitzung
            if g.punkt is not None and g.punkte != self._zaehler[name]:
                self._zaehler[name] = g.punkte
                ring.anhaengen(g.punkt[0], tuple(g.punkt[1:]))
                neu.add(name)
        zahl = bild.lauf.marken_zahl
        if zahl != self._zaehler["marken"]:
            k = min(zahl - self._zaehler["marken"], len(bild.lauf.marken))
            self.alle_marken.extend(bild.lauf.marken[-k:] if k > 0 else ())
            del self.alle_marken[:-500]
            self._zaehler["marken"] = zahl
            self.setze_marken_aus(self.marken_aus)
            neu.add("marken")
        return neu

    def umfang(self) -> tuple[float, float] | None:
        """Kleinster und größter Zeitpunkt aller Quellen."""
        teile = [r.umfang() for r in (self.pumpe, self.tsi, self.grimm)]
        teile = [u for u in teile if u is not None]
        if not teile:
            return None
        return min(u[0] for u in teile), max(u[1] for u in teile)
