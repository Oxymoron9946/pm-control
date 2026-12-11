"""Vorhandene serielle Ports (COM-Ports) für die Auswahl in der Oberfläche."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def verfuegbare_ports() -> list[tuple[str, str]]:
    """(Name, Beschreibung), z. B. ("COM3", "USB Serial Port"); leer ohne pyserial oder bei Fehler."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    try:
        ports = list_ports.comports()
    except OSError as e:
        log.warning("Ports nicht lesbar: %s", e)
        return []
    return sorted(((p.device, p.description or "") for p in ports), key=lambda p: _sortier(p[0]))


def _sortier(name: str) -> tuple[str, int]:
    """COM2 vor COM10."""
    kopf = name.rstrip("0123456789")
    zahl = name[len(kopf) :]
    return kopf, int(zahl) if zahl else -1
