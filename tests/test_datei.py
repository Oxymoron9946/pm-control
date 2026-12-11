"""Schreiber: Datei offen halten, bei Sperre (Excel) puffern und nachschreiben."""

from __future__ import annotations

from pathlib import Path

from partikel.datei import Schreiber, kopie_anlegen


class GesperrteDatei:
    """Wie eine Datei, die zeitweise gesperrt ist (Excel unter Windows)."""

    def __init__(self, pfad: Path, schalter: dict) -> None:
        self._f = pfad.open("ab", buffering=0)
        self._schalter = schalter

    def write(self, daten: bytes) -> int:
        if self._schalter["gesperrt"]:
            raise PermissionError(13, "Der Prozess kann nicht auf die Datei zugreifen")
        if self._schalter.get("halb"):  # Teilschreiben
            self._schalter["halb"] = False
            return self._f.write(daten[: len(daten) // 2])
        return self._f.write(daten)

    def close(self) -> None:
        self._f.close()


def _schreiber(tmp_path: Path, schalter: dict) -> Schreiber:
    return Schreiber(tmp_path / "a.csv", oeffnen=lambda p: GesperrteDatei(p, schalter))


def test_schreibt_und_haelt_offen(tmp_path: Path) -> None:
    s = Schreiber(tmp_path / "x" / "a.csv")
    assert s.schreiben("kopf\n", nicht_zaehlen=True)
    assert s.schreiben("1\n") and s.schreiben("2\n")
    assert (tmp_path / "x" / "a.csv").read_text() == "kopf\n1\n2\n"  # ohne Schließen lesbar
    assert s.bild().zeilen == 2
    assert s.schliessen() == ""


def test_sperre_puffert_und_schreibt_nach(tmp_path: Path) -> None:
    schalter = {"gesperrt": False}
    s = _schreiber(tmp_path, schalter)
    s.schreiben("1\n")
    schalter["gesperrt"] = True
    assert not s.schreiben("2\n")
    assert not s.schreiben("3\n")
    b = s.bild()
    assert b.im_puffer == 2 and b.gesperrt_seit is not None and b.zeilen == 1
    schalter["gesperrt"] = False
    assert s.schreiben("4\n")
    assert (tmp_path / "a.csv").read_text() == "1\n2\n3\n4\n"
    assert s.bild().im_puffer == 0 and s.bild().gesperrt_seit is None and s.bild().zeilen == 4


def test_teilschreiben_ohne_doppel(tmp_path: Path) -> None:
    schalter = {"gesperrt": False, "halb": True}
    s = _schreiber(tmp_path, schalter)
    s.schreiben("abcdef\n")
    assert (tmp_path / "a.csv").read_text() == "abcdef\n"
    assert s.zeilen == 1


def test_schliessen_unter_sperre_schreibt_nachtrag(tmp_path: Path) -> None:
    schalter = {"gesperrt": False}
    s = _schreiber(tmp_path, schalter)
    s.schreiben("1\n")
    schalter["gesperrt"] = True
    s.schreiben("2\n")
    meldung = s.schliessen(versuche=2, pause_s=0.0)
    assert "nachtrag" in meldung
    assert (tmp_path / "a.nachtrag.csv").read_text() == "2\n"
    assert (tmp_path / "a.csv").read_text() == "1\n"


def test_kopie(tmp_path: Path) -> None:
    s = Schreiber(tmp_path / "a.txt", kodierung="cp1252")
    s.schreiben("µg/m³\r")
    kopie = kopie_anlegen(s.pfad, tmp_path / "kopien")
    assert kopie.read_bytes() == "µg/m³\r".encode("cp1252")
    s.schliessen()
