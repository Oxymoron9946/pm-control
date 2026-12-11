"""Das Projekt ist ein öffentliches Repo: keine Dateien und Inhalte, die nicht hinein gehören.

Geprüft wird der Projektordner (Wurzel des öffentlichen Repos): nur erlaubte Dateiarten, keine Pfade
des privaten Arbeits-Repos, Versionsangaben einheitlich. Zusätzlich die Muster aus
`partikel/config/oeffentlich_verboten.txt` im Arbeits-Repo, falls vorhanden (im öffentlichen Repo
fehlt die Datei, dann entfällt dieser Teil).
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

import partikel
from partikel import orte

PROJEKT = Path(__file__).resolve().parents[1]
ERLAUBT = {".py", ".toml", ".md", ".txt", ".yml", ".yaml", ".spec", ".ps1", ".cmd", ".ico", ""}
ERLAUBTE_NAMEN = {"LICENSE", ".gitignore", ".gitattributes"}
UEBERSPRINGEN = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    ".venv-build",
    "build",
    "dist",
}  # .git: im öffentlichen Repo; .venv-build: build_windows.ps1
VERBOTEN_DATEI = PROJEKT.parents[2] / "partikel" / "config" / "oeffentlich_verboten.txt"


def _dateien() -> list[Path]:
    return [
        p
        for p in PROJEKT.rglob("*")
        if p.is_file() and not (set(p.relative_to(PROJEKT).parts) & UEBERSPRINGEN)
    ]


def test_nur_erlaubte_dateiarten() -> None:
    falsch = [
        str(p.relative_to(PROJEKT))
        for p in _dateien()
        if p.suffix.lower() not in ERLAUBT and p.name not in ERLAUBTE_NAMEN
    ]
    assert falsch == [], f"nicht für das öffentliche Repo: {falsch}"


def test_keine_privaten_pfade_und_muster() -> None:
    muster = [r"/work/", r"\.auftraege", r"data/raw"]
    if VERBOTEN_DATEI.exists():
        muster += [
            z.strip()
            for z in VERBOTEN_DATEI.read_text("utf-8").splitlines()
            if z.strip() and not z.startswith("#")
        ]
    treffer = []
    for p in _dateien():
        if p.name == Path(__file__).name:
            continue
        text = p.read_text("utf-8", errors="replace")
        treffer += [
            f"{p.relative_to(PROJEKT)}: {m}" for m in muster if re.search(m, text, re.IGNORECASE)
        ]
    assert treffer == [], treffer


def test_version_einheitlich() -> None:
    pyproject = tomllib.loads((PROJEKT / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["version"] == partikel.__version__
    changelog = (PROJEKT / "src" / "partikel" / "daten" / "CHANGELOG.md").read_text("utf-8")
    assert f"## {partikel.__version__}" in changelog, "CHANGELOG-Abschnitt zur Version fehlt"


def test_update_quelle_eingetragen() -> None:
    """Vor dem ersten Release muss das öffentliche Repo in daten/app.toml stehen."""
    repo = orte.app_konfig()["github_repo"]
    if repo.startswith("KONTO/"):
        pytest.skip("github_repo ist noch der Platzhalter (vor dem ersten Release eintragen)")
    assert re.fullmatch(r"[\w.-]+/[\w.-]+", repo)
