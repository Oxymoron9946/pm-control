"""Selbsttest von PM-Control gegen die Simulatoren (für CI, Build und am Stand).

    PM-Control.exe --selbsttest [--ergebnis datei.txt]
    python -m partikel.gui.app --selbsttest

Prüft: Vorgaben lesbar, Pumpe (Startfolge, Messung) mit `InveorSimulator`, PM-Lauf mit beiden
Simulatoren (Dateien entstehen), Lauf über den Kern (Dateien je Gerät), gesperrte Datei, Programm, Update-Logik (Version, Konfiguration), optional die Oberfläche (Fenster
mit Simulator-Kern bauen und eine Sekunde laufen lassen). Ergebnis als Text; Exitcode 0 = alles gut.
"""

from __future__ import annotations

import logging
import tempfile
import traceback
from collections.abc import Callable
from pathlib import Path

from partikel import __version__, einstellungen, orte, update

log = logging.getLogger(__name__)


def _vorgaben() -> str:
    e = einstellungen.vorgaben()
    return f"Pumpe {e['pumpe']['port']}, TSI {e['pm']['tsi_adresse']}:{e['pm']['tsi_port']}"


def _pumpe() -> str:
    from partikel.pumpe import InveorSimulator, Pumpe

    t = [0.0]
    p = Pumpe(InveorSimulator(uhr=lambda: t[0]), warten=lambda s: None)
    p.start(40.0)
    t[0] = 3.0
    m = p.messen()
    assert m.werte["frequenz"] > 10, m.werte["frequenz"]
    p.stopp()
    return f"Frequenz {m.werte['frequenz']:.1f} Hz nach 3 s"


def _pm() -> str:
    from partikel import pm, tsi
    from partikel.simulator import GrimmSimulator, TsiSimulator

    with tempfile.TemporaryDirectory() as tmp, TsiSimulator() as sim:
        e = pm.Einstellungen.aus_vorgaben(
            task="Start Messung", ordner=tmp, tsi_adresse="127.0.0.1", tsi_port=sim.port
        )
        e.warten_ms = 0
        lauf = pm.Lauf(e, tsi.TsiTcp(e.tsi_adresse, e.tsi_port), GrimmSimulator(0.0, 0.0))
        for _ in range(3):
            lauf.schritt()
        lauf.schliessen()
        assert lauf.datei_tsi.exists() and lauf.datei_grimm.exists()
    return "TSI- und Grimm-Datei geschrieben"


def _update() -> str:
    update.version_tupel(__version__)
    k = orte.app_konfig()
    quelle = k["github_repo"]
    hinweis = (
        " (Platzhalter, noch nicht eingetragen)" if quelle.startswith(update.PLATZHALTER) else ""
    )
    return f"Version {__version__}, Quelle {quelle}{hinweis}"


def _gui() -> str:
    import os
    import sys

    if sys.platform != "win32" and not os.environ.get("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from partikel.gui.fenster import Fenster
    from partikel.kern import Kern

    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        einst = einstellungen.vorgaben()
        einst["pumpe"]["csv_ordner"] = tmp
        einst["ablage"]["basis"] = tmp
        kern = Kern(einst, simulator=True)
        f = Fenster(kern, einst, frage_beim_beenden=False)
        f.show()
        QTimer.singleShot(1000, f.close)
        app.exec()
        kern.beenden()
    return "Fenster gebaut und geschlossen"


def _lauf() -> str:
    """Lauf mit Pumpe, TSI und Grimm über den Kern: Dateien je Gerät, lauf.json mit Dateiliste."""
    import json
    import time

    from partikel.kern import Kern, LaufWunsch

    with tempfile.TemporaryDirectory() as tmp:
        einst = einstellungen.vorgaben()
        einst["pumpe"]["takt_s"] = 0.05
        einst["pm"]["warten_ms"] = 20
        einst["ablage"]["basis"] = tmp
        kern = Kern(einst, simulator=True, warten=lambda s: None)
        try:
            kern.befehl("lauf_start", LaufWunsch("Selbsttest", "sollwert", 20.0, tsi=True, grimm=True))
            kern.befehl("marke", "Marke")
            ende = time.monotonic() + 10
            while not ((b := kern.bild()).tsi.punkte >= 1 and b.pumpe.datei.zeilen >= 1):
                assert time.monotonic() < ende, "Lauf liefert keine Daten"
                time.sleep(0.05)
            kern.befehl("lauf_ende")
            while kern.bild().lauf.aktiv:
                assert time.monotonic() < ende + 20, "Lauf endet nicht"
                time.sleep(0.05)
            ordner = Path(kern.bild().lauf.letzter_ordner)
            meta = json.loads((ordner / "lauf.json").read_text("utf-8"))
            geraete = sorted(d["geraet"] for d in meta["dateien"])
            assert geraete == ["Grimm", "Pumpe", "TSI"], geraete
            assert all(Path(d["datei"]).exists() and d["ende"] for d in meta["dateien"])
        finally:
            kern.beenden()
    return "Lauf mit Pumpe, TSI, Grimm: drei Dateien, lauf.json, Marken"


def _gesperrte_datei() -> str:
    """Schreiber puffert bei Sperre (wie Excel) und schreibt danach nach."""
    from partikel.datei import Schreiber

    gesperrt = [False]

    class Datei:
        def __init__(self, pfad: Path) -> None:
            self.f = pfad.open("ab", buffering=0)

        def write(self, d: bytes) -> int:
            if gesperrt[0]:
                raise PermissionError(13, "gesperrt")
            return self.f.write(d)

        def close(self) -> None:
            self.f.close()

    with tempfile.TemporaryDirectory() as tmp:
        s = Schreiber(Path(tmp) / "a.csv", oeffnen=Datei)  # type: ignore[arg-type]
        s.schreiben("1\n")
        gesperrt[0] = True
        s.schreiben("2\n")
        gesperrt[0] = False
        s.schreiben("3\n")
        s.schliessen()
        assert (Path(tmp) / "a.csv").read_text() == "1\n2\n3\n"
    return "gesperrte Datei: Zeilen gepuffert und nachgeschrieben"


def _programm() -> str:
    """Programm mit zwei Stufen im Pumpen-Thread (Simulator, Kunstuhr)."""
    import time

    from partikel.kern import PumpenKern
    from partikel.programm import Programm, Stufe
    from partikel.pumpe import InveorSimulator

    with tempfile.TemporaryDirectory() as tmp:
        t = [0.0]
        k = einstellungen.vorgaben()["pumpe"] | {"takt_s": 0.02}
        pk = PumpenKern(k, lambda _k: InveorSimulator(), warten=lambda s: None, uhr=lambda: t[0])
        prog = Programm((Stufe(20.0, 10.0), Stufe(30.0, 10.0)), am_ende_stoppen=True, name="Test")
        pk.befehl("programm_start", (prog, Path(tmp)))
        ende = time.monotonic() + 5
        while (b := pk.bild()).programm is None or b.programm.stufe < 2:
            assert time.monotonic() < ende, "Programm erreicht Stufe 2 nicht"
            t[0] += 2.0
            time.sleep(0.02)
        while pk.bild().gestartet:
            assert time.monotonic() < ende, "Programm endet nicht"
            t[0] += 2.0
            time.sleep(0.02)
        pk.beenden()
    return "Programm mit 2 Stufen, am Ende gestoppt"


def pruefen(mit_gui: bool = True) -> tuple[bool, str]:
    """Alle Prüfungen; (alles gut?, Textbericht)."""
    pruefungen: list[tuple[str, Callable[[], str]]] = [
        ("Vorgaben", _vorgaben),
        ("Pumpe (Simulator)", _pumpe),
        ("PM-Messung (Simulatoren)", _pm),
        ("Lauf (Simulatoren)", _lauf),
        ("Gesperrte Datei", _gesperrte_datei),
        ("Sollwert-Programm", _programm),
        ("Update", _update),
    ]
    if mit_gui:
        pruefungen.append(("Oberfläche", _gui))
    zeilen, ok = [f"PM-Control {__version__} Selbsttest"], True
    for name, fn in pruefungen:
        try:
            zeilen.append(f"OK   {name}: {fn()}")
        except Exception as e:  # noqa: BLE001 – jeder Fehler ist ein Befund des Selbsttests
            ok = False
            zeilen.append(f"FEHL {name}: {e!r}")
            log.error("Selbsttest %s:\n%s", name, traceback.format_exc())
    zeilen.append("Ergebnis: " + ("OK" if ok else "FEHLER"))
    return ok, "\n".join(zeilen) + "\n"


def ausfuehren(mit_gui: bool = True, ergebnis: Path | None = None) -> int:
    """Selbsttest für die Kommandozeile: Bericht nach `ergebnis` (falls gesetzt) und stdout. Exitcode 0/1."""
    ok, text = pruefen(mit_gui)
    if ergebnis is not None:
        ergebnis.write_text(text, "utf-8")
    print(text, end="")
    return 0 if ok else 1
