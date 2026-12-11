"""Auslieferung: Release-Werkzeug (ZIP, Prüfsumme, Release-Text, Tag), feste Abhängigkeiten, Workflows.

Der Windows-Bau selbst (PyInstaller) läuft nur unter Windows (build_windows.ps1, GitHub Actions).
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import tomllib
import zipfile
from pathlib import Path

import pytest

import partikel
from partikel import orte

PROJEKT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "release_werkzeug", PROJEKT / "packaging" / "release_werkzeug.py"
)
assert _spec and _spec.loader
rw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rw)


def test_zip_wie_erstinstallation(tmp_path: Path) -> None:
    v = partikel.__version__
    ordner = tmp_path / f"PM-Control-{v}"
    (ordner / "_internal").mkdir(parents=True)
    (ordner / "PM-Control.exe").write_bytes(b"MZ")
    (ordner / "_internal" / "x.dll").write_bytes(b"x")
    z = rw.zip_bauen(tmp_path)
    with zipfile.ZipFile(z) as f:
        namen = set(f.namelist())
        assert f.read("aktuell.txt") == f"PM-Control-{v}".encode()
        assert f.read("PM-Control.cmd") == orte.STARTER_TEXT.encode("ascii")
    assert namen == {
        f"PM-Control-{v}/PM-Control.exe",
        f"PM-Control-{v}/_internal/x.dll",
        "PM-Control.cmd",
        "aktuell.txt",
        "LIESMICH.md",
    }
    summe, name = (tmp_path / "SHA256SUMS.txt").read_text("ascii").split()
    assert name == z.name and summe == hashlib.sha256(z.read_bytes()).hexdigest()


def test_tag_und_notizen() -> None:
    v = partikel.__version__
    rw.pruefen(f"v{v}")
    with pytest.raises(SystemExit):
        rw.pruefen("v99.0.0")
    assert rw.notizen(v).strip()


def test_requirements_fest_und_vollstaendig() -> None:
    """Jede Abhängigkeit der Extras gui und labor steht mit fester Version in packaging/requirements.txt."""
    pyproject = tomllib.loads((PROJEKT / "pyproject.toml").read_text("utf-8"))
    req = (PROJEKT / "packaging" / "requirements.txt").read_text("utf-8").lower()
    for extra in ("gui", "labor"):
        for dep in pyproject["project"]["optional-dependencies"][extra]:
            name = re.split(r"[<>=!~\[ ]", dep)[0].lower()
            assert re.search(rf"^{re.escape(name)}==", req, re.M), f"{name} fehlt oder nicht fest"


def test_workflows_gueltig() -> None:
    yaml = pytest.importorskip("yaml")
    for datei in (PROJEKT / ".github" / "workflows").glob("*.yml"):
        daten = yaml.safe_load(datei.read_text("utf-8"))
        assert "jobs" in daten, datei.name
    release = (PROJEKT / ".github" / "workflows" / "release.yml").read_text("utf-8")
    assert "build_windows.ps1 -Tag" in release and "actions/attest@" in release


def test_spec_ist_python() -> None:
    compile(
        (PROJEKT / "packaging" / "pm_control.spec").read_text("utf-8"), "pm_control.spec", "exec"
    )
