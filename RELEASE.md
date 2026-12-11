# Release-Checkliste PM-Control

Eine Version = ein Tag `vX.Y.Z` (SemVer). Patch (Z) für Fehlerbehebungen, Minor (Y) für neue Funktionen,
Major (X) für geänderte Dateiformate oder Bedienung.

## Vor dem Tag

1. Alle Änderungen auf `main`, CI grün (Actions → CI). Das Artefakt `pm-control-windows` des CI-Laufs
   einmal am PC des Stands im Simulator starten (`PM-Control.exe --sim`).
2. Version an **beiden** Stellen gleich setzen: `pyproject.toml` (`version`) und
   `src/partikel/__init__.py` (`__version__`).
3. `src/partikel/daten/CHANGELOG.md` (auch im Info-Reiter sichtbar): Abschnitt `## X.Y.Z – JJJJ-MM-TT` mit den Änderungen in Worten der Bedienung. Der
   Abschnitt wird der Release-Text.
4. Abhängigkeiten geändert? Dann `packaging/requirements.txt` neu erzeugen (feste Versionen, Befehl im
   Kopf der Datei) und die Tests laufen lassen.
5. Prüfen: `python packaging/release_werkzeug.py pruefen --tag vX.Y.Z`.

## Tag und Release

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
```

Der Workflow „Release“ baut auf Windows, testet, prüft die exe mit `--selbsttest` und erstellt das
Release mit `PM-Control-X.Y.Z-win64.zip`, `SHA256SUMS.txt` und einer Build-Attestation. Scheitert er,
das Tag löschen (`git push --delete origin vX.Y.Z`, `git tag -d vX.Y.Z`), beheben, neu taggen.

## Nach dem Release

1. Am PC des Stands: PM-Control starten → „Info und Update“ → Update installieren → Neu starten.
   Version in der Statuszeile prüfen.
2. Bei Problemen zurück: alten Ordnernamen in `C:\PM-Control\aktuell.txt` eintragen.
3. Bei Änderungen an Pumpe oder Messung: erster Lauf mit Aufsicht, Werte gegen die vorige Version
   vergleichen.

## Werkzeuge und Versionen (geprüft 2026-12-09)

| Werkzeug | Version | wo |
|---|---|---|
| PyInstaller | 6.22.3 | `packaging/build_windows.ps1` |
| actions/checkout | v7 | `.github/workflows/*.yml` |
| astral-sh/setup-uv | v10.4.2 | ebd. |
| actions/attest | v4 | `release.yml` |
| actions/upload-artifact | v7 | `ci.yml` |

Dependabot schlägt neue Action-Versionen monatlich als Pull Request vor.
