"""Sollwert-Programm der Pumpe: Stufen (Sollwert, Dauer), springend, Ende wählbar (ohne Qt).

Ausgeführt im Pumpen-Thread (`partikel.kern.PumpenKern`), damit der Port in einer Hand bleibt. Hier nur
Daten, Prüfung, Laden/Speichern und die Zeitrechnung (`Ablauf`).
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from partikel import orte

MAX_STUFEN = 50


class ProgrammFehler(ValueError):
    """Programm ungültig."""


@dataclass(frozen=True)
class Stufe:
    sollwert_m3h: float
    dauer_s: float


@dataclass(frozen=True)
class Programm:
    stufen: tuple[Stufe, ...]
    am_ende_stoppen: bool = True
    name: str = ""

    def pruefen(self, luftstrom_max: float) -> None:
        """ProgrammFehler bei 0 oder > 50 Stufen, Sollwert außerhalb 0…max, Dauer ≤ 0."""
        if not 1 <= len(self.stufen) <= MAX_STUFEN:
            raise ProgrammFehler(f"1 bis {MAX_STUFEN} Stufen nötig, nicht {len(self.stufen)}")
        for i, s in enumerate(self.stufen, 1):
            if not (math.isfinite(s.sollwert_m3h) and math.isfinite(s.dauer_s)):
                raise ProgrammFehler(f"Stufe {i}: Zahl fehlt oder ist ungültig")
            if not 0.0 <= s.sollwert_m3h <= luftstrom_max:
                raise ProgrammFehler(f"Stufe {i}: Sollwert 0 bis {luftstrom_max:g} m³/h")
            if s.dauer_s <= 0:
                raise ProgrammFehler(f"Stufe {i}: Dauer muss größer als 0 sein")

    @property
    def dauer_s(self) -> float:
        return sum(s.dauer_s for s in self.stufen)

    def als_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "am_ende_stoppen": self.am_ende_stoppen,
            "stufen": [asdict(s) for s in self.stufen],
        }

    @classmethod
    def aus_dict(cls, d: dict[str, Any]) -> Programm:
        try:
            stufen = tuple(
                Stufe(float(s["sollwert_m3h"]), float(s["dauer_s"])) for s in d["stufen"]
            )
        except (KeyError, TypeError, ValueError) as e:
            raise ProgrammFehler(f"Programmdatei unlesbar: {e}") from e
        return cls(stufen, bool(d.get("am_ende_stoppen", True)), str(d.get("name", "")))


def programm_ordner() -> Path:
    return orte.daten_ordner() / "programme"


def speichern(p: Programm, pfad: Path) -> None:
    pfad.parent.mkdir(parents=True, exist_ok=True)
    orte.atomar_schreiben(pfad, json.dumps(p.als_dict(), indent=2, ensure_ascii=False).encode())


def laden(pfad: Path) -> Programm:
    try:
        return Programm.aus_dict(json.loads(pfad.read_text("utf-8")))
    except (OSError, ValueError) as e:
        if isinstance(e, ProgrammFehler):
            raise
        raise ProgrammFehler(f"{pfad.name}: {e}") from e


@dataclass(frozen=True)
class ProgrammBild:
    """Stand eines laufenden Programms für die Anzeige."""

    name: str
    stufe: int  # 1-basiert
    anzahl: int
    sollwert_m3h: float
    rest_stufe_s: float
    rest_gesamt_s: float
    am_ende_stoppen: bool


@dataclass
class Ablauf:
    """Zeitrechnung eines laufenden Programms (Uhr in s, monoton)."""

    programm: Programm
    start: float
    index: int = 0
    stufe_start: float = field(init=False)

    def __post_init__(self) -> None:
        self.stufe_start = self.start

    @property
    def stufe(self) -> Stufe:
        return self.programm.stufen[self.index]

    def faellig(self, jetzt: float) -> bool:
        """Ist die aktuelle Stufe abgelaufen?"""
        return jetzt - self.stufe_start >= self.stufe.dauer_s

    def weiter(self, jetzt: float) -> bool:
        """Zur nächsten Stufe; False, wenn das Programm zu Ende ist."""
        if self.index + 1 >= len(self.programm.stufen):
            return False
        self.stufe_start += self.stufe.dauer_s  # ohne Drift durch den Takt
        self.index += 1
        if jetzt - self.stufe_start > self.stufe.dauer_s:  # nach langer Pause nicht nachholen
            self.stufe_start = jetzt
        return True

    def bild(self, jetzt: float) -> ProgrammBild:
        rest = max(0.0, self.stufe.dauer_s - (jetzt - self.stufe_start))
        spaeter = sum(s.dauer_s for s in self.programm.stufen[self.index + 1 :])
        return ProgrammBild(
            self.programm.name,
            self.index + 1,
            len(self.programm.stufen),
            self.stufe.sollwert_m3h,
            rest,
            rest + spaeter,
            self.programm.am_ende_stoppen,
        )
