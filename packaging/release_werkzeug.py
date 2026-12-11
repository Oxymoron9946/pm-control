"""Release-Werkzeug von PM-Control (nur Standardbibliothek; läuft unter Windows und Linux).

    python packaging/release_werkzeug.py version                 # Version aus src/partikel/__init__.py
    python packaging/release_werkzeug.py pruefen --tag v0.1.0    # Tag passt zu Version und CHANGELOG?
    python packaging/release_werkzeug.py zip --dist dist         # ZIP + SHA256SUMS.txt aus dist/PM-Control-X.Y.Z/
    python packaging/release_werkzeug.py notizen --out notizen.md   # CHANGELOG-Abschnitt der Version

ZIP-Inhalt (Erstinstallation nach C:\\PM-Control\\ entpacken):
    PM-Control-X.Y.Z/…   (PyInstaller-Ordner mit PM-Control.exe)
    PM-Control.cmd        (Starter, Text aus partikel.orte.STARTER_TEXT)
    aktuell.txt           (PM-Control-X.Y.Z)
    LIESMICH.md           (README)
Pfade im ZIP immer mit „/“.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import zipfile
from pathlib import Path

PROJEKT = Path(__file__).resolve().parents[1]
CHANGELOG = PROJEKT / "src" / "partikel" / "daten" / "CHANGELOG.md"


def version() -> str:
    text = (PROJEKT / "src" / "partikel" / "__init__.py").read_text("utf-8")
    m = re.search(r'__version__ = "(\d+\.\d+\.\d+)"', text)
    if not m:
        raise SystemExit("__version__ nicht gefunden")
    return m[1]


def starter_text() -> str:
    """Starter aus `partikel.orte` (eine Quelle für App und ZIP; orte braucht nur die Standardbibliothek)."""
    sys.path.insert(0, str(PROJEKT / "src"))
    from partikel.orte import STARTER_TEXT

    return STARTER_TEXT


def notizen(v: str) -> str:
    """Abschnitt `## v …` bis zum nächsten `## ` aus CHANGELOG.md."""
    text = CHANGELOG.read_text("utf-8")
    m = re.search(rf"^## {re.escape(v)}\b.*?$(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        raise SystemExit(f"CHANGELOG.md: kein Abschnitt „## {v}“")
    return m[1].strip() + "\n"


def pruefen(tag: str) -> None:
    v = version()
    if tag != f"v{v}":
        raise SystemExit(f"Tag {tag} passt nicht zur Version {v} (src/partikel/__init__.py)")
    pyproject = (PROJEKT / "pyproject.toml").read_text("utf-8")
    if f'version = "{v}"' not in pyproject:
        raise SystemExit(f"pyproject.toml hat nicht version = {v}")
    notizen(v)


def zip_bauen(dist: Path) -> Path:
    v = version()
    ordner = f"PM-Control-{v}"
    quelle = dist / ordner
    if not (quelle / "PM-Control.exe").exists():
        raise SystemExit(f"{quelle / 'PM-Control.exe'} fehlt (erst PyInstaller)")
    ziel = dist / f"PM-Control-{v}-win64.zip"
    with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(quelle.rglob("*")):
            if p.is_file():
                z.write(p, f"{ordner}/{p.relative_to(quelle).as_posix()}")
        z.writestr("PM-Control.cmd", starter_text().encode("ascii"))
        z.writestr("aktuell.txt", ordner.encode("ascii"))
        z.write(PROJEKT / "README.md", "LIESMICH.md")
    summe = hashlib.sha256(ziel.read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_text(f"{summe}  {ziel.name}\n", "ascii")
    return ziel


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="befehl", required=True)
    sub.add_parser("version")
    p = sub.add_parser("pruefen")
    p.add_argument("--tag", required=True)
    p = sub.add_parser("zip")
    p.add_argument("--dist", type=Path, default=PROJEKT / "dist")
    p = sub.add_parser("notizen")
    p.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if a.befehl == "version":
        print(version())
    elif a.befehl == "pruefen":
        pruefen(a.tag)
        print(f"ok: {a.tag}")
    elif a.befehl == "zip":
        z = zip_bauen(a.dist)
        print(f"{z} und {a.dist / 'SHA256SUMS.txt'}")
    elif a.befehl == "notizen":
        text = notizen(version())
        if a.out:
            a.out.write_text(text, "utf-8")
        else:
            print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
