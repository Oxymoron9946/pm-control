"""Einstellungen von PM-Control: Vorgaben aus `daten/*.toml`, Änderungen in `einstellungen.json`.

Die JSON-Datei liegt im Datenordner (`partikel.orte.daten_ordner`) und enthält nur die Abschnitte
`pumpe`, `pm`, `app`, `ansicht`, `ablage` mit geänderten Werten. Werte mit falschem Typ oder außerhalb
der erlaubten Auswahl fallen auf die Vorgabe zurück; Vorgaben kommen immer aus dem Paket, so bringen Updates
neue Vorgaben mit, ohne Einstellungen des Nutzers zu überschreiben.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from partikel import orte

log = logging.getLogger(__name__)

APP_VORGABEN: dict[str, Any] = {"simulator": False, "update_pruefen": True}
ANSICHT_VORGABEN: dict[str, Any] = {
    "groessen": ["luftstrom"],  # gewählte Größen im Pumpen-Verlauf
    "achsen": "eine",  # eine | je_einheit | normiert
    "zeitfenster_min": 30,  # 5 | 30 | 120 | 480 | 0 = alles
    "zeitbezug": "uhrzeit",  # uhrzeit | seit_start
    "marken_aus": [],  # ausgeblendete Arten von Marken (lauf.ARTEN)
}
# Ablage: Messungen je Gerät und Läufe unter dieser Basis (partikel.lauf.Ablage)
ABLAGE_VORGABEN: dict[str, Any] = {"basis": "~/Documents/PM-Control"}
# Die App startet den TSI mit „Start Messung“: nur dann schreibt er Messdaten (das LabVIEW-Frontpanel
# stand auf „Processdata“; die CLI behält diese Vorgabe aus pm_vorgaben.toml).
PM_APP_VORGABEN: dict[str, Any] = {"task": "Start Messung"}
ERLAUBT: dict[tuple[str, str], tuple[Any, ...]] = {
    ("ansicht", "achsen"): ("eine", "je_einheit", "normiert"),
    ("ansicht", "zeitfenster_min"): (5, 30, 120, 480, 0),
    ("ansicht", "zeitbezug"): ("uhrzeit", "seit_start"),
}


def vorgaben() -> dict[str, dict[str, Any]]:
    """Vorgaben je Abschnitt."""
    return {
        "pumpe": orte.vorgaben("pumpe_vorgaben.toml"),
        "pm": orte.vorgaben("pm_vorgaben.toml") | PM_APP_VORGABEN,
        "app": dict(APP_VORGABEN),
        "ansicht": {
            k: (list(v) if isinstance(v, list) else v) for k, v in ANSICHT_VORGABEN.items()
        },
        "ablage": dict(ABLAGE_VORGABEN),
    }


def _gueltig(abschnitt: str, schluessel: str, wert: Any, vorgabe: Any) -> bool:
    """Typ wie die Vorgabe (int/float austauschbar, bool streng) und ggf. in der erlaubten Auswahl."""
    if isinstance(vorgabe, bool) or isinstance(wert, bool):
        typ_ok = isinstance(wert, bool) and isinstance(vorgabe, bool)
    elif isinstance(vorgabe, int | float):
        typ_ok = isinstance(wert, int | float)
    else:
        typ_ok = isinstance(wert, type(vorgabe))
    erlaubt = ERLAUBT.get((abschnitt, schluessel))
    return typ_ok and (erlaubt is None or wert in erlaubt)


def laden(datei: Path | None = None) -> dict[str, dict[str, Any]]:
    """Vorgaben mit den gespeicherten Änderungen überlagert; defekte Datei → nur Vorgaben (geloggt)."""
    datei = datei or orte.einstellungen_datei()
    werte = vorgaben()
    if datei.exists():
        try:
            gespeichert = json.loads(datei.read_text("utf-8"))
        except (OSError, ValueError) as e:
            log.warning("Einstellungen %s nicht lesbar (%s); Vorgaben gelten", datei, e)
            return werte
        for abschnitt, inhalt in gespeichert.items():
            if abschnitt not in werte or not isinstance(inhalt, dict):
                continue
            for k, v in inhalt.items():
                if k in werte[abschnitt] and _gueltig(abschnitt, k, v, werte[abschnitt][k]):
                    werte[abschnitt][k] = v
                elif k in werte[abschnitt]:
                    log.warning("Einstellung %s.%s=%r ungültig; Vorgabe gilt", abschnitt, k, v)
    return werte


def speichern(werte: dict[str, dict[str, Any]], datei: Path | None = None) -> bool:
    """Nur Abweichungen von den Vorgaben speichern (atomar). False = nicht gespeichert (geloggt).

    Ein Fehler beim Speichern darf keinen Befehl verhindern; der Aufrufer arbeitet weiter.
    """
    datei = datei or orte.einstellungen_datei()
    vg = vorgaben()
    diff = {
        a: {k: v for k, v in inhalt.items() if vg.get(a, {}).get(k) != v}
        for a, inhalt in werte.items()
    }
    try:
        datei.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(diff, indent=2, ensure_ascii=False, default=str)
        orte.atomar_schreiben(datei, text.encode("utf-8"))
    except OSError as e:
        log.warning("Einstellungen nicht gespeichert (%s): %s", datei, e)
        return False
    return True
