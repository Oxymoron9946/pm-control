"""Einstieg PM-Control (auch Einstieg der exe).

    PM-Control.exe                 Geräte (Einstellung „Simulator beim nächsten Start“ beachtet)
    PM-Control.exe --sim           Simulatoren statt Geräte
    PM-Control.exe --selbsttest [--ergebnis datei.txt]
    PM-Control.exe --version
    python -m partikel.gui.app ...  (Entwicklung)

Logs: `%APPDATA%\\PM-Control\\logs\\pm-control.log` (rotierend). Qt wird erst nach den
Kommandozeilenoptionen geladen, damit `--version`/`--selbsttest` ohne Fenster laufen.
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import sys
import threading
from importlib.resources import files
from pathlib import Path
from typing import Any

from partikel import __version__, einstellungen, orte, update


def _streams_absichern() -> None:
    """In der exe ohne Konsole sind sys.stdout/stderr None (PyInstaller ≥ 5.7); dann ins Leere schreiben."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def _logging(debug: bool) -> Path:
    ordner = orte.log_ordner()
    ordner.mkdir(parents=True, exist_ok=True)
    datei = ordner / "pm-control.log"
    h = logging.handlers.RotatingFileHandler(
        datei, maxBytes=2_000_000, backupCount=5, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s",
        handlers=[h, logging.StreamHandler()],
    )
    _ausnahmen_ins_log()
    return datei


def _ausnahmen_ins_log() -> None:
    """Unbehandelte Ausnahmen (Qt-Slots, Threads) ins Log; in der exe zeigt stderr ins Leere
    (Review 0.3.0 N8)."""
    log = logging.getLogger("partikel.unbehandelt")

    def haupt(typ: Any, wert: Any, tb: Any) -> None:
        log.error("Unbehandelte Ausnahme", exc_info=(typ, wert, tb))

    def faden(args: threading.ExceptHookArgs) -> None:
        name = args.thread.name if args.thread is not None else "?"
        log.error(
            "Unbehandelte Ausnahme im Thread %s",
            name,
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = haupt
    threading.excepthook = faden


def _argumente(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="PM-Control", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--sim", action="store_true", help="Simulatoren statt Geräte")
    ap.add_argument("--selbsttest", action="store_true", help="Selbsttest, dann beenden")
    ap.add_argument("--ohne-gui", action="store_true", help="Selbsttest ohne Fenster")
    ap.add_argument("--ergebnis", type=Path, help="Selbsttest: Bericht in diese Datei")
    ap.add_argument("--version", action="store_true")
    ap.add_argument("--debug", action="store_true")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _streams_absichern()
    a = _argumente(argv)
    if a.version:
        print(__version__)
        return 0
    logdatei = _logging(a.debug)
    log = logging.getLogger("partikel.gui")
    log.info("PM-Control %s startet (eingefroren=%s)", __version__, orte.ist_eingefroren())
    if a.selbsttest:
        from partikel.selbsttest import ausfuehren

        return ausfuehren(mit_gui=not a.ohne_gui, ergebnis=a.ergebnis)

    einst = einstellungen.laden()
    simulator = a.sim or bool(einst["app"]["simulator"])
    if (inst := orte.installations_ordner()) is not None:
        prog = orte.programm_ordner()
        assert prog is not None
        try:
            orte.starter_pruefen(inst, prog.name)
        except OSError as e:
            log.warning("Starter nicht angelegt (%s)", e)

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from partikel.gui.fenster import Fenster
    from partikel.kern import Kern

    app = QApplication(sys.argv[:1])
    app.setApplicationName("PM-Control")
    app.setWindowIcon(QIcon(str(files("partikel").joinpath("daten/pm_control.ico"))))
    kern = Kern(einst, simulator, update.Aktualisierer())
    fenster = Fenster(kern, einst)
    fenster.show()
    if einst["app"]["update_pruefen"]:
        kern.befehl("update_pruefen")
    rc = app.exec()
    if not kern.beenden():
        log.error("Beenden: Sollwert 0 nicht bestätigt; Bus-Timeout am Gerät muss greifen")
    log.info("PM-Control beendet (Log %s)", logdatei)
    if fenster.neue_exe:
        update.starten(Path(fenster.neue_exe))
    return rc


if __name__ == "__main__":
    sys.exit(main())
