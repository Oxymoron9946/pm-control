"""Updater gegen einen lokalen HTTP-Server mit GitHub-ähnlicher Release-Antwort."""

from __future__ import annotations

import hashlib
import http.server
import json
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from partikel import orte, update

REPO = "konto/pm-control"


def _zip(pfad: Path, version: str, mit_exe: bool = True) -> bytes:
    ordner = f"PM-Control-{version}"
    with zipfile.ZipFile(pfad, "w") as z:
        if mit_exe:
            z.writestr(f"{ordner}/PM-Control.exe", b"MZ fake")
        z.writestr(f"{ordner}/_internal/base_library.zip", b"x")
        z.writestr("PM-Control.cmd", orte.STARTER_TEXT)
        z.writestr("aktuell.txt", ordner)
    return pfad.read_bytes()


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[str, dict[str, bytes]]]:
    """Liefert (Basis-URL, Dateien); Dateien je Pfad frei belegbar."""
    dateien: dict[str, bytes] = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            daten = dateien.get(self.path)
            self.send_response(200 if daten is not None else 404)
            self.end_headers()
            if daten is not None:
                self.wfile.write(daten)

        def log_message(self, *a: object) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", dateien
    srv.shutdown()


def _release(basis: str, dateien: dict[str, bytes], tmp: Path, version: str, **kw: bool) -> None:
    name = f"PM-Control-{version}-win64.zip"
    daten = _zip(tmp / name, version, **kw)
    summe = hashlib.sha256(daten).hexdigest()
    dateien[f"/dl/{name}"] = daten
    dateien["/dl/SHA256SUMS.txt"] = f"{summe}  {name}\n".encode()
    dateien[f"/repos/{REPO}/releases/latest"] = json.dumps(
        {
            "tag_name": f"v{version}",
            "html_url": f"{basis}/rel",
            "assets": [
                {"name": name, "browser_download_url": f"{basis}/dl/{name}"},
                {"name": "SHA256SUMS.txt", "browser_download_url": f"{basis}/dl/SHA256SUMS.txt"},
            ],
        }
    ).encode()


def _holen(basis: str):
    def holen(url: str) -> bytes:
        url = url.replace("https://api.github.com", basis)
        return update._holen(url, timeout_s=5)

    return holen


@pytest.fixture
def repo_eingetragen(monkeypatch: pytest.MonkeyPatch) -> None:
    k = dict(orte.app_konfig()) | {"github_repo": REPO}
    monkeypatch.setattr(orte, "app_konfig", lambda: k)


def test_version_tupel() -> None:
    assert update.version_tupel("v1.2.10") > update.version_tupel("1.2.9")
    with pytest.raises(ValueError):
        update.version_tupel("1.2")


def test_platzhalter_sucht_nicht() -> None:
    with pytest.raises(update.UpdateFehler, match="noch nicht eingetragen"):
        update.neueste_release(repo="KONTO/partikel-app")


@pytest.mark.usefixtures("repo_eingetragen")
def test_pruefen_und_installieren(server, tmp_path: Path) -> None:
    basis, dateien = server
    _release(basis, dateien, tmp_path, "9.9.0")
    inst = tmp_path / "PM-Control"
    (inst / "PM-Control-0.1.0").mkdir(parents=True)
    akt = update.Aktualisierer(holen=_holen(basis), installation=inst, eingefroren=True)
    akt.pruefen(warten=True)
    assert akt.bild().zustand == "neu" and akt.bild().neueste == "9.9.0"
    akt.installieren(warten=True)
    b = akt.bild()
    assert b.zustand == "bereit", b.meldung
    assert Path(b.exe) == inst / "PM-Control-9.9.0" / "PM-Control.exe"
    assert orte.aktuell_lesen(inst) == "PM-Control-9.9.0"
    assert not (inst / "PM-Control.cmd").exists()  # Starter aus dem ZIP nur bei Erstinstallation


@pytest.mark.usefixtures("repo_eingetragen")
def test_falsche_pruefsumme_bricht_ab(server, tmp_path: Path) -> None:
    basis, dateien = server
    _release(basis, dateien, tmp_path, "9.9.0")
    dateien["/dl/SHA256SUMS.txt"] = b"0" * 64 + b"  PM-Control-9.9.0-win64.zip\n"
    inst = tmp_path / "PM-Control"
    inst.mkdir()
    akt = update.Aktualisierer(holen=_holen(basis), installation=inst, eingefroren=True)
    akt.pruefen(warten=True)
    akt.installieren(warten=True)
    assert akt.bild().zustand == "fehler" and "Prüfsumme" in akt.bild().meldung
    assert not (inst / "PM-Control-9.9.0").exists()


@pytest.mark.usefixtures("repo_eingetragen")
def test_ohne_exe_und_in_entwicklung(server, tmp_path: Path) -> None:
    basis, dateien = server
    _release(basis, dateien, tmp_path, "9.9.0", mit_exe=False)
    inst = tmp_path / "PM-Control"
    inst.mkdir()
    entw = update.Aktualisierer(holen=_holen(basis), installation=inst, eingefroren=False)
    entw.pruefen(warten=True)
    entw.installieren(warten=True)
    assert "nur in der installierten exe" in entw.bild().meldung
    akt = update.Aktualisierer(holen=_holen(basis), installation=inst, eingefroren=True)
    akt.pruefen(warten=True)
    akt.installieren(warten=True)
    assert akt.bild().zustand == "fehler" and "fehlt im ZIP" in akt.bild().meldung
    assert [p.name for p in inst.iterdir()] == []


@pytest.mark.usefixtures("repo_eingetragen")
def test_kein_netz_ist_kein_absturz() -> None:
    akt = update.Aktualisierer(holen=_holen("http://127.0.0.1:9"))
    akt.pruefen(warten=True)
    assert akt.bild().zustand == "fehler" and "nicht erreichbar" in akt.bild().meldung


def test_aufraeumen_behaelt_neueste_und_laufende(tmp_path: Path) -> None:
    for v in ("0.1.0", "0.2.0", "0.3.0", "0.10.0", "1.0.0"):
        (tmp_path / f"PM-Control-{v}").mkdir()
    weg = update.aufraeumen(tmp_path, laufend="PM-Control-0.1.0", behalten=3)
    rest = sorted(p.name for p in tmp_path.iterdir())
    assert rest == ["PM-Control-0.1.0", "PM-Control-0.10.0", "PM-Control-0.3.0", "PM-Control-1.0.0"]
    assert [p.name for p in weg] == ["PM-Control-0.2.0"]


def test_starter(tmp_path: Path) -> None:
    orte.starter_pruefen(tmp_path, "PM-Control-0.1.0")
    assert (tmp_path / "PM-Control.cmd").read_bytes().startswith(b"@echo off\r\n")
    assert (tmp_path / "aktuell.txt").read_bytes() == b"PM-Control-0.1.0"
    orte.aktuell_setzen(tmp_path, "PM-Control-0.2.0")
    orte.starter_pruefen(tmp_path, "PM-Control-0.1.0")  # vorhandene Wahl bleibt
    assert orte.aktuell_lesen(tmp_path) == "PM-Control-0.2.0"


@pytest.mark.usefixtures("repo_eingetragen")
def test_doppelklick_installiert_einmal(server, tmp_path: Path) -> None:
    """Review medium: zweiter Klick während des Ladens wird ignoriert, Ergebnis bleibt „bereit“."""
    basis, dateien = server
    _release(basis, dateien, tmp_path, "9.9.0")
    inst = tmp_path / "PM-Control"
    inst.mkdir()
    langsam = _holen(basis)
    aufrufe: list[str] = []

    def holen(url: str) -> bytes:
        aufrufe.append(url)
        return langsam(url)

    akt = update.Aktualisierer(holen=holen, installation=inst, eingefroren=True)
    akt.pruefen(warten=True)
    akt.installieren()
    akt.installieren()
    akt.pruefen()  # während des Ladens ebenfalls ignoriert
    frist = time.monotonic() + 10
    while akt.bild().zustand == "laedt":
        assert time.monotonic() < frist
        time.sleep(0.02)
    assert akt.bild().zustand == "bereit", akt.bild().meldung
    assert sum(u.endswith(".zip") for u in aufrufe) == 1


@pytest.mark.usefixtures("repo_eingetragen")
def test_unerwartete_antwort_haengt_nicht(tmp_path: Path) -> None:
    def holen(url: str) -> bytes:
        return b'{"tag_name": "v9.9.0", "assets": [{"falsch": 1}]}'

    akt = update.Aktualisierer(holen=holen, installation=tmp_path, eingefroren=True)
    akt.pruefen(warten=True)
    assert akt.bild().zustand == "fehler"
