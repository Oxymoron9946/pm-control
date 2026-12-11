"""Sichtbare Texte der Oberfläche an einer Stelle."""

from __future__ import annotations

TITEL = "PM-Control"
REITER_UEBERSICHT = "Übersicht"
REITER_PUMPE = "Pumpe"
REITER_PM = "PM-Messung"
REITER_INFO = "Info und Update"

# Kopfzeile
ZEITFENSTER = "Zeitfenster"
ZEITFENSTER_WAHL = ((5, "5 min"), (30, "30 min"), (120, "2 h"), (480, "8 h"), (0, "Alles"))
LIVE = "Live"
LIVE_TIP = "Ansicht folgt den neuen Werten. Zoomen oder Verschieben schaltet Live aus."
ZEITBEZUG = "Zeit"
ZEITBEZUG_WAHL = (("uhrzeit", "Uhrzeit"), ("seit_start", "seit Laufbeginn"))
MARKE = "Marke setzen"
MARKE_ABBRECHEN = "Abbrechen (Esc)"
MARKE_TIP = (
    "Klick: Sprechblase an der Maus, dann in ein Diagramm klicken (Zeit und Höhe werden gemerkt). "
    "Erneuter Klick oder Esc bricht ab. Enter im Textfeld setzt die Marke sofort auf „jetzt“."
)
MARKE_PLATZHALTER = "Text der Marke, z. B. Filter gewechselt"
MARKE_BLASE = "Marke"
MARKE_TEXT_FRAGE = "Text der Marke, Enter = setzen, Esc = verwerfen"
MARKE_PLATZIEREN = "In ein Diagramm klicken, um die Marke zu setzen …"
MARKEN = "Marken"
MARKEN_WEITERE = "… und {n} weitere"
MARKEN_ARTEN = (
    ("bediener", "eigene Marken"),
    ("lauf", "Lauf Start/Ende"),
    ("start", "Pumpe Start"),
    ("stopp", "Pumpe Stopp"),
    ("stufe", "Sollwert/Stufe"),
    ("geraet_an", "TSI/Grimm an"),
    ("geraet_aus", "TSI/Grimm aus"),
    ("fehler", "Fehler"),
    ("info", "Hinweise"),
)
ORDNER_OEFFNEN = "Ordner öffnen"

# Lauf
LAUF_NAME = "Lauf"
LAUF_NAME_PLATZHALTER = "Name des Laufs, z. B. Filter A"
LAUF_PUMPE = "Pumpe"
LAUF_PUMPE_WAHL = (("", "ohne Pumpe"), ("sollwert", "mit Sollwert"), ("programm", "mit Programm"))
LAUF_PUMPE_TIP = "Sollwert und Programm kommen aus dem Reiter Pumpe."
LAUF_TSI = "TSI"
LAUF_GRIMM = "Grimm"
LAUF_ENDE_MIT_PROGRAMM = "endet mit Programm"
LAUF_STARTEN = "Lauf starten"
LAUF_BEENDEN = "Lauf beenden"
LAUF_BEENDET_SICH = "Lauf wird beendet …"
LAUF_ORDNER = "Lauf-Ordner"
LAUF_VORSCHAU = "→ Läufe\\{name}"
LAUF_AKTIV = "● LAUF {name}  ·  seit {start}  ·  {dauer}"
LAUF_ZULETZT = "zuletzt: {ordner}"
LAUF_BEENDEN_FRAGE = (
    "Lauf „{name}“ beenden? Pumpe (Sollwert 0), TSI und Grimm werden gestoppt, die Dateien "
    "geschlossen."
)
GERAET_ZEILEN = "{geraet} · {n}"
GERAET_AUS = "{geraet} aus"
DATEI_GESPERRT_KURZ = "⚠ gesperrt"
STOPP_NICHT_BESTAETIGT = "STOPP NICHT BESTÄTIGT"

# Pumpe
PORT = "Port"
PORTS_NEU = "↻"
PORTS_NEU_TIP = "Liste der seriellen Ports neu lesen"
VERBINDEN = "Verbinden"
TRENNEN = "Trennen"
SOLLWERT = "Sollwert Luftstrom"
START = "Start"
SETZEN = "Sollwert setzen"
STOPP = "Stopp"
VERLAUF = "Verlauf"
GROESSEN_WAEHLEN = "Größen wählen"
ALLE_ABWAEHLEN = "Alle abwählen"
ACHSEN = "Achsen"
ACHSEN_WAHL = (
    ("eine", "eine Achse"),
    ("je_einheit", "je Einheit"),
    ("normiert", "normiert 0–100 %"),
)
EINHEITEN_LEGENDE = "Wert (Einheiten in der Legende)"
NORMIERT = "% des Bereichs im Fenster"
ZEIT = "Zeit"
LUFTSTROM = "Luftstrom"
LUFTSTROM_IST = "Luftstrom ist"
EINHEIT_LUFTSTROM = "m³/h"
UEBERSICHT_LUFTSTROM = "Luftstrom {ist} m³/h (Soll {soll:g})"
UEBERSICHT_PM10 = "{geraet} PM10 {wert}"
SOLLWERT_KURVE = "Sollwert"
KEINE_VERBINDUNG = "Keine Verbindung, Werte veraltet"
CSV = "CSV"

PUMPEN_WERTE = (
    ("luftstrom", "Luftstrom ist", "m³/h", "{:.1f}"),
    ("frequenz", "Frequenz", "Hz", "{:.1f}"),
    ("motorstrom", "Motorstrom", "A", "{:.2f}"),
    ("leistung", "Leistung", "W", "{:.0f}"),
    ("igbt_temperatur", "IGBT-Temperatur", "°C", "{:.0f}"),
    ("zk_spannung", "Zwischenkreis", "V", "{:.0f}"),
)
STATUS = "Status"
FEHLER = "Fehler"
KEIN_FEHLER = "kein Fehler"
FEHLER_AKTIV = "Fehler aktiv"
FEHLER_BITS_TIP = (
    "Fehlerwörter 1041–1044 sind bitkodiert. Welches Bit zu welcher Fehlernummer gehört, steht nicht im "
    "Handbuch; Fehlernummer am Gerät oder in INVERTERpc ablesen."
)

PROGRAMM = "Sollwert-Programm"
PROGRAMM_SPALTEN = ("Sollwert [m³/h]", "Dauer [min]")
ZEILE_PLUS = "+"
ZEILE_MINUS = "−"
AM_ENDE_STOPPEN = "am Ende stoppen"
PROGRAMM_LADEN = "Laden …"
PROGRAMM_SPEICHERN = "Speichern …"
PROGRAMM_START = "Programm starten"
PROGRAMM_ABBRECHEN = "Programm abbrechen"
PROGRAMM_DATEIEN = "Programme (*.json)"
PROGRAMM_STAND = "Stufe {stufe}/{anzahl} · {soll:g} m³/h · noch {rest} · gesamt {gesamt}"

# PM
TASK = "Task"
ZYKLUS = "Zykluszeit"
TSI_ADRESSE = "TSI Adresse"
TSI_PORT = "TSI Port"
GRIMM_PORT = "Grimm Port"
PM_START = "Messung starten"
PM_STOPP = "Messung stoppen"
PM_HINWEIS = (
    "Nachbau der LabVIEW-Software TSI_Data.vi. Die Geräteprotokolle (TSI, Grimm) sind noch nicht am "
    "Gerät geprüft: Werte nur zum Vergleich mit LabVIEW verwenden."
)
PM_KURVEN = ("PM1", "PM2.5", "PM4", "PM10")
TSI = "TSI"
EINHEIT_TSI = "PM (Summe dM, Einheit des Geräts)"
EINHEIT_GRIMM = "PM [µg/m³]"
GRIMM = "Grimm"

# Info
VERSION = "Version"
MODUS = "Modus"
SIMULATOR = "SIMULATOR"
GERAET = "Geräte"
SIM_NAECHSTER_START = "Simulator beim nächsten Start"
UPDATE_BEIM_START = "Beim Start nach Updates suchen"
UPDATE_GRUPPE = "Update"
UPDATE_SUCHEN = "Nach Updates suchen"
UPDATE_INSTALLIEREN = "Update installieren"
NEU_STARTEN = "Neu starten"
UPDATE_GESPERRT = "Für Update und Neustart Pumpe stoppen und PM-Messung beenden."
RELEASES = "Alle Versionen auf GitHub"
DATENORDNER = "Einstellungen und Logs"
LOG_OEFFNEN = "Log öffnen"
DATENORDNER_OEFFNEN = "Datenordner öffnen"
LAUFORDNER_OEFFNEN = "Laufordner öffnen"
SELBSTTEST = "Selbsttest"
SELBSTTEST_STARTEN = "Selbsttest starten"
SELBSTTEST_GESPERRT = "Selbsttest nur, wenn Pumpe und PM-Messung stehen."
AENDERUNGEN = "Änderungen"

MESSUNGEN_OEFFNEN = "Messungen öffnen"
LAEUFE_OEFFNEN = "Läufe öffnen"

# Messungen und Dateien
NAME_MESSUNG = "Name"
NAME_MESSUNG_PLATZHALTER = "Name der Messung (optional)"
NAME_MESSUNG_TIP = (
    "Steht im Dateinamen. Läuft ein Lauf, kommt der Name des Laufs davor. Jeder Start beginnt eine "
    "neue Datei."
)
DATEI = "Datei"
KEINE_DATEI = "noch keine Datei"
DATEI_ZEILEN = "{n} Datensätze"
DATEI_GESPERRT = "⚠ Datei gesperrt (Excel?) – {n} Datensätze warten, werden nachgeschrieben"
KOPIE_OEFFNEN = "Kopie öffnen"
KOPIE_TIP = "Öffnet eine Kopie (z. B. in Excel). Die Messdatei selbst bleibt frei und wird weiter geschrieben."
DATEI_ORDNER = "Ordner"
BEIDE_STARTEN = "TSI und Grimm starten"
BEIDE_STOPPEN = "TSI und Grimm stoppen"
GERAET_START = "Start"
GERAET_STOPP = "Stopp"
GERAET_LAEUFT = "läuft"
GERAET_STEHT = "steht"
GERAET_KEINE_VERBINDUNG = "keine Verbindung"
IM_LAUF = "gehört zum Lauf „{name}“"

BEENDE = "Beende: Pumpe auf Sollwert 0, Messung stoppen …"
BEENDEN_FRAGE = (
    "Pumpe, Programm oder PM-Messung laufen noch. Beim Beenden wird Sollwert 0 gesendet und die "
    "Messung gestoppt. Beenden?"
)
DURCHLAEUFE = "{n} Durchläufe"
SOLLWERT_EINHEIT = " m³/h"


def dauer_text(sekunden: float) -> str:
    """„6:12“ bzw. „1:02:05“."""
    s = max(0, round(sekunden))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
