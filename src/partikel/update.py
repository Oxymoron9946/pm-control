"""Updates von PM-Control über GitHub Releases (nur Standardbibliothek).

Ablauf:
1. `neueste_release`: `GET {api}/repos/{repo}/releases/latest` (ohne Token, 60 Anfragen je Stunde
   und IP; User-Agent nötig). Liefert Version, ZIP- und Prüfsummen-Adresse.
2. `herunterladen`: ZIP und `SHA256SUMS.txt` laden, SHA256 des ZIP gegen die Liste prüfen.
3. `installieren`: nur den Versionsordner `PM-Control-X.Y.Z/` aus dem ZIP neben die laufende Version
   entpacken (erst in einen Zwischenordner, dann umbenennen), exe prüfen, `aktuell.txt` umstellen.
4. `aufraeumen`: nur die neuesten `versionen_behalten` Ordner bleiben; die laufende bleibt immer.
5. Die GUI startet die neue exe und beendet sich.

Zurück auf eine ältere Version: deren Ordnernamen in `aktuell.txt` schreiben oder ihre exe direkt starten.
Schutz: SHA256 aus demselben Release (schützt gegen kaputte Downloads); die Herkunft belegt die
Build-Attestation des Releases (`gh attestation verify <zip> --repo <repo>`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from partikel import __version__, orte

log = logging.getLogger(__name__)

PLATZHALTER = "KONTO/"
TIMEOUT_S = 10.0
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


class UpdateFehler(RuntimeError):
    """Update nicht möglich (Netz, Prüfsumme, Inhalt)."""


def version_tupel(text: str) -> tuple[int, int, int]:
    """„v1.2.3“ oder „1.2.3“ → (1, 2, 3)."""
    m = _VERSION.match(text.strip())
    if not m:
        raise ValueError(f"keine Version X.Y.Z: {text!r}")
    return int(m[1]), int(m[2]), int(m[3])


@dataclass(frozen=True)
class Release:
    version: str  # ohne "v"
    zip_url: str
    zip_name: str
    summen_url: str
    seite: str


def _holen(url: str, timeout_s: float = TIMEOUT_S) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "PM-Control",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as r:
        return r.read()


def neueste_release(
    repo: str | None = None, api: str | None = None, holen: Callable[[str], bytes] = _holen
) -> Release:
    """Neueste Release mit ZIP und Prüfsummen; UpdateFehler, wenn sie fehlen oder nicht erreichbar."""
    k = orte.app_konfig()
    repo, api = repo or k["github_repo"], api or k["github_api"]
    if repo.startswith(PLATZHALTER):
        raise UpdateFehler("Update-Quelle noch nicht eingetragen (daten/app.toml, github_repo)")
    try:
        daten = json.loads(holen(f"{api}/repos/{repo}/releases/latest"))
    except (OSError, ValueError) as e:
        raise UpdateFehler(f"GitHub nicht erreichbar: {e}") from e
    version = daten.get("tag_name", "").lstrip("v")
    version_tupel(version)
    assets = {a["name"]: a["browser_download_url"] for a in daten.get("assets", [])}
    zip_name = k["zip_muster"].format(version=version)
    if zip_name not in assets or k["pruefsummen"] not in assets:
        raise UpdateFehler(f"Release {version}: {zip_name} oder {k['pruefsummen']} fehlt")
    return Release(
        version, assets[zip_name], zip_name, assets[k["pruefsummen"]], daten.get("html_url", "")
    )


def ist_neuer(release: Release, eigene: str = __version__) -> bool:
    return version_tupel(release.version) > version_tupel(eigene)


def sha256(pfad: Path) -> str:
    h = hashlib.sha256()
    with pfad.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def summe_aus_liste(text: str, name: str) -> str:
    """Hash zu `name` aus einer Liste „<sha256>  <name>“ (sha256sum- oder Get-FileHash-Ausgabe)."""
    for zeile in text.splitlines():
        teile = zeile.strip().split()
        if len(teile) >= 2 and teile[-1].lstrip("*") == name:
            return teile[0].lower()
    raise UpdateFehler(f"{name} nicht in der Prüfsummenliste")


def herunterladen(release: Release, ziel: Path, holen: Callable[[str], bytes] = _holen) -> Path:
    """ZIP laden und gegen SHA256SUMS prüfen; Rückgabe = Pfad des geprüften ZIP."""
    ziel.mkdir(parents=True, exist_ok=True)
    try:
        summen = holen(release.summen_url).decode("utf-8")
        daten = holen(release.zip_url)
    except OSError as e:
        raise UpdateFehler(f"Download gescheitert: {e}") from e
    pfad = ziel / release.zip_name
    pfad.write_bytes(daten)
    soll, ist = summe_aus_liste(summen, release.zip_name), sha256(pfad)
    if soll != ist:
        pfad.unlink()
        raise UpdateFehler(f"Prüfsumme falsch ({ist[:12]}… statt {soll[:12]}…), nicht installiert")
    return pfad


def installieren(zip_pfad: Path, installation: Path, version: str) -> Path:
    """Versionsordner aus dem ZIP nach `installation` entpacken, `aktuell.txt` setzen; Rückgabe = exe."""
    k = orte.app_konfig()
    ordner = orte.versions_ordner_name(version)
    ziel = installation / ordner
    if ziel.exists():
        raise UpdateFehler(f"{ziel} gibt es schon")
    zwischen = Path(tempfile.mkdtemp(prefix=".neu-", dir=installation))
    try:
        with zipfile.ZipFile(zip_pfad) as z:
            for info in z.infolist():
                teile = Path(info.filename).parts
                if not teile or teile[0] != ordner:
                    continue  # Starter und aktuell.txt im ZIP nur für die Erstinstallation
                if ".." in teile or Path(info.filename).is_absolute():
                    raise UpdateFehler(f"unzulässiger Pfad im ZIP: {info.filename}")
                z.extract(info, zwischen)
        exe = zwischen / ordner / k["exe_name"]
        if not exe.exists():
            raise UpdateFehler(f"{k['exe_name']} fehlt im ZIP")
        (zwischen / ordner).rename(ziel)
    finally:
        shutil.rmtree(zwischen, ignore_errors=True)
    orte.aktuell_setzen(installation, ordner)
    return ziel / k["exe_name"]


def aufraeumen(installation: Path, laufend: str, behalten: int | None = None) -> list[Path]:
    """Ältere Versionsordner löschen; die neuesten `behalten` und die laufende bleiben."""
    behalten = behalten or int(orte.app_konfig()["versionen_behalten"])
    praefix = orte.versions_ordner_name("")
    versionen = []
    for p in installation.iterdir():
        if p.is_dir() and p.name.startswith(praefix):
            try:
                versionen.append((version_tupel(p.name.removeprefix(praefix)), p))
            except ValueError:
                continue
    versionen.sort(reverse=True)
    geloescht = []
    for _, p in versionen[behalten:]:
        if p.name != laufend:
            shutil.rmtree(p, ignore_errors=True)
            geloescht.append(p)
    return geloescht


def starten(exe: Path) -> None:
    """Neue exe getrennt vom laufenden Prozess starten."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    subprocess.Popen([str(exe)], cwd=exe.parent, creationflags=flags, close_fds=True)


# --- Zustand für die Oberfläche --------------------------------------------------------------------


@dataclass(frozen=True)
class UpdateBild:
    zustand: str = "unbekannt"  # unbekannt, prueft, aktuell, neu, laedt, bereit, fehler
    meldung: str = ""
    eigene: str = __version__
    neueste: str = ""
    seite: str = ""
    exe: str = ""  # neue exe nach erfolgreicher Installation


class Aktualisierer:
    """Prüfen und Installieren im Hintergrund; `bild()` für die Anzeige."""

    def __init__(
        self,
        holen: Callable[[str], bytes] = _holen,
        installation: Path | None = None,
        eingefroren: bool | None = None,
    ) -> None:
        self._holen = holen
        self._installation = installation
        self._eingefroren = orte.ist_eingefroren() if eingefroren is None else eingefroren
        self._lock = threading.Lock()
        self._bild = UpdateBild()
        self._release: Release | None = None

    def bild(self) -> UpdateBild:
        with self._lock:
            return self._bild

    def _setzen(self, **kw: Any) -> None:
        with self._lock:
            self._bild = replace(self._bild, **kw)

    def _starten(self, ziel: Callable[[], None], zustand: str, meldung: str, warten: bool) -> None:
        """Einen Hintergrundauftrag starten, wenn keiner läuft; Zustand sofort setzen (Doppelklick)."""
        with self._lock:
            if self._bild.zustand in ("prueft", "laedt") or (
                zustand == "prueft" and self._bild.zustand == "bereit"
            ):
                return
            self._bild = replace(self._bild, zustand=zustand, meldung=meldung)

        def lauf() -> None:
            try:
                ziel()
            except Exception as e:  # Zustand darf nie in „prueft“/„laedt“ hängen bleiben
                log.exception("Update-Auftrag gescheitert")
                self._setzen(zustand="fehler", meldung=f"Fehler: {e!r}")

        t = threading.Thread(target=lauf, name="Update", daemon=True)
        t.start()
        if warten:
            t.join()

    def pruefen(self, warten: bool = False) -> None:
        self._starten(self._pruefen, "prueft", "suche nach Updates …", warten)

    def _pruefen(self) -> None:
        try:
            r = neueste_release(holen=self._holen)
        except (UpdateFehler, ValueError) as e:
            self._setzen(zustand="fehler", meldung=str(e))
            return
        self._release = r
        if ist_neuer(r):
            self._setzen(
                zustand="neu",
                neueste=r.version,
                seite=r.seite,
                meldung=f"Version {r.version} verfügbar",
            )
        else:
            self._setzen(
                zustand="aktuell",
                neueste=r.version,
                seite=r.seite,
                meldung=f"aktuell ({__version__})",
            )

    def installieren(self, warten: bool = False) -> None:
        if self.bild().zustand != "neu":
            return
        self._starten(self._installieren, "laedt", "Update wird geladen …", warten)

    def _installieren(self) -> None:
        r = self._release
        installation = self._installation or orte.installations_ordner()
        if r is None or not ist_neuer(r):
            self._setzen(zustand="fehler", meldung="keine neuere Version bekannt")
            return
        if not self._eingefroren or installation is None:
            self._setzen(
                zustand="fehler",
                meldung="nur in der installierten exe möglich (Entwicklung: nur Anzeige)",
            )
            return
        self._setzen(meldung=f"lade {r.zip_name} …")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                zip_pfad = herunterladen(r, Path(tmp), self._holen)
                exe = installieren(zip_pfad, installation, r.version)
            laufend = orte.programm_ordner()
            aufraeumen(installation, laufend.name if laufend else "")
        except (UpdateFehler, OSError, zipfile.BadZipFile) as e:
            log.exception("Update gescheitert")
            self._setzen(zustand="fehler", meldung=str(e))
            return
        self._setzen(
            zustand="bereit",
            exe=str(exe),
            meldung=f"Version {r.version} installiert; Neustart startet sie",
        )
