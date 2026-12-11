"""Ablageorte von PM-Control: Einstellungen/Logs, Programmordner je Version, Starter.

Am PC des Stands (Windows, eingefrorene exe):

    C:\\PM-Control\\                    Installationsordner (frei wählbar)
        PM-Control.cmd                  Starter: startet die Version aus aktuell.txt
        aktuell.txt                     Ordnername der aktuellen Version, z. B. PM-Control-0.1.0
        PM-Control-0.1.0\\PM-Control.exe
        PM-Control-0.2.0\\PM-Control.exe
    %APPDATA%\\PM-Control\\einstellungen.json, logs\\   bleiben bei Updates erhalten

`PM_CONTROL_DATEN` (Umgebung) ersetzt den Datenordner, für Tests.
"""

from __future__ import annotations

import os
import sys
import tomllib
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

STARTER = "PM-Control.cmd"
AKTUELL = "aktuell.txt"
STARTER_TEXT = (
    "@echo off\r\n"
    "rem Startet die Version aus aktuell.txt (von PM-Control angelegt; Updates setzen nur aktuell.txt)\r\n"
    'set /p V=<"%~dp0aktuell.txt"\r\n'
    'start "" "%~dp0%V%\\PM-Control.exe" %*\r\n'
)


@cache
def app_konfig() -> dict[str, Any]:
    """`daten/app.toml` (Name, GitHub-Repo, Dateimuster)."""
    return tomllib.loads(files("partikel").joinpath("daten/app.toml").read_text("utf-8"))


def vorgaben(name: str) -> dict[str, Any]:
    """Eine Vorgabedatei aus `daten/` lesen, z. B. `pumpe_vorgaben.toml`."""
    return tomllib.loads(files("partikel").joinpath(f"daten/{name}").read_text("utf-8"))


def changelog() -> str:
    """Änderungen aller Versionen (`daten/CHANGELOG.md`, Markdown); leer, falls die Datei fehlt."""
    try:
        return files("partikel").joinpath("daten/CHANGELOG.md").read_text("utf-8")
    except OSError:
        return ""


def ist_eingefroren() -> bool:
    """Läuft als PyInstaller-exe?"""
    return bool(getattr(sys, "frozen", False))


def daten_ordner() -> Path:
    """Ordner für Einstellungen und Logs (Windows: %APPDATA%\\PM-Control)."""
    if eigen := os.environ.get("PM_CONTROL_DATEN"):
        return Path(eigen)
    if appdata := os.environ.get("APPDATA"):
        return Path(appdata) / "PM-Control"
    return Path.home() / ".local" / "share" / "PM-Control"


def log_ordner() -> Path:
    return daten_ordner() / "logs"


def einstellungen_datei() -> Path:
    return daten_ordner() / "einstellungen.json"


def programm_ordner() -> Path | None:
    """Ordner der laufenden exe (`PM-Control-X.Y.Z`), sonst None (Entwicklung)."""
    return Path(sys.executable).resolve().parent if ist_eingefroren() else None


def installations_ordner() -> Path | None:
    """Ordner über den Versionsordnern, sonst None (Entwicklung)."""
    p = programm_ordner()
    return p.parent if p is not None else None


def versions_ordner_name(version: str) -> str:
    return app_konfig()["ordner_muster"].format(version=version)


def starter_pruefen(installation: Path, version_ordner: str) -> None:
    """`PM-Control.cmd` anlegen, falls er fehlt; `aktuell.txt` anlegen, falls er fehlt.

    Eine vorhandene `aktuell.txt` bleibt (der Nutzer kann eine ältere Version gewählt haben).
    """
    starter = installation / STARTER
    if not starter.exists():
        starter.write_bytes(STARTER_TEXT.encode("ascii"))
    aktuell = installation / AKTUELL
    if not aktuell.exists():
        aktuell_setzen(installation, version_ordner)


def aktuell_setzen(installation: Path, version_ordner: str) -> None:
    """`aktuell.txt` = Ordnername (ASCII, ohne Zeilenende, damit `set /p` ihn genau liest); atomar."""
    atomar_schreiben(installation / AKTUELL, version_ordner.encode("ascii"))


def atomar_schreiben(pfad: Path, daten: bytes) -> None:
    """Erst in eine Nachbardatei schreiben, dann ersetzen: nie eine halb geschriebene Datei."""
    tmp = pfad.with_name(pfad.name + ".neu")
    tmp.write_bytes(daten)
    os.replace(tmp, pfad)


def aktuell_lesen(installation: Path) -> str | None:
    p = installation / AKTUELL
    return p.read_text("ascii").strip() if p.exists() else None
