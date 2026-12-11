"""Einstellungen: Vorgaben, gespeicherte Abweichungen, ungültige Werte fallen auf die Vorgabe; Portliste."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from partikel import einstellungen, ports


def test_ungueltige_werte_fallen_zurueck(tmp_path: Path) -> None:
    datei = tmp_path / "e.json"
    datei.write_text(
        json.dumps(
            {
                "ansicht": {"achsen": "spirale", "zeitfenster_min": 120, "groessen": "falsch"},
                "app": {"simulator": "ja"},
                "fremd": {"x": 1},
            }
        ),
        "utf-8",
    )
    e = einstellungen.laden(datei)
    assert e["ansicht"]["achsen"] == "eine"  # nicht erlaubt
    assert e["ansicht"]["zeitfenster_min"] == 120  # erlaubt
    assert e["ansicht"]["groessen"] == ["luftstrom"]  # falscher Typ
    assert e["app"]["simulator"] is False


def test_speichern_nur_abweichungen(tmp_path: Path) -> None:
    datei = tmp_path / "e.json"
    e = einstellungen.vorgaben()
    e["ansicht"]["groessen"] = ["luftstrom", "frequenz"]
    assert einstellungen.speichern(e, datei)
    gespeichert = json.loads(datei.read_text("utf-8"))
    assert gespeichert["ansicht"] == {"groessen": ["luftstrom", "frequenz"]}
    assert einstellungen.laden(datei)["ansicht"]["groessen"] == ["luftstrom", "frequenz"]


def test_ports_sortiert(monkeypatch: pytest.MonkeyPatch) -> None:
    serial_ports = pytest.importorskip("serial.tools.list_ports")

    class P:
        def __init__(self, d: str, b: str) -> None:
            self.device, self.description = d, b

    liste = [P("COM10", "B"), P("COM3", "USB"), P("COM2", "")]
    monkeypatch.setattr(serial_ports, "comports", lambda: liste)
    assert ports.verfuegbare_ports() == [("COM2", ""), ("COM3", "USB"), ("COM10", "B")]
