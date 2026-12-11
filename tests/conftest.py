"""Gemeinsame Einstellungen der Tests: Qt offscreen, Datenordner im Temp-Verzeichnis."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def datenordner(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Einstellungen, Logs und Laufordner (~/Documents/…) nie im echten Benutzerordner."""
    ordner = tmp_path_factory.mktemp("appdaten")
    monkeypatch.setenv("PM_CONTROL_DATEN", str(ordner))
    heim = tmp_path_factory.mktemp("heim")
    monkeypatch.setenv("HOME", str(heim))
    monkeypatch.setenv("USERPROFILE", str(heim))
    return ordner
