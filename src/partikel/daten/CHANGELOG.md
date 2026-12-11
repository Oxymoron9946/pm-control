# Änderungen

Format: je Version ein Abschnitt `## X.Y.Z – JJJJ-MM-TT`. Der Release-Workflow übernimmt den Abschnitt
als Text des GitHub-Releases.

## 0.3.1 – 2026-12-11

Erstes öffentliches Release.

- **Programmsymbol** für exe, Fenster und Taskleiste (Luftstrom mit drei Partikeln).
- Updates kommen aus dem öffentlichen Repo `Oxymoron9946/pm-control`.

## 0.3.0 – 2026-12-11

Lauf und Ablage neu geordnet, Dateien bleiben trotz Excel beschreibbar. Weiterhin nur gegen Simulatoren
geprüft.

- **Lauf ausdrücklich** (Lauf-Leiste unter der Kopfzeile, auf allen Reitern sichtbar):
  - Name, Geräte (Pumpe mit Sollwert oder Programm, TSI, Grimm), „endet mit Programm“, Vorschau
    des Ordners, **Lauf starten**.
  - Im Lauf ein grünes Band mit Name, Beginn und Dauer; **Lauf beenden** stoppt alle Geräte
    (mit Rückfrage) und schließt den Lauf.
  - Ein Lauf beginnt und endet nur hier, nicht mehr von selbst. Geräte bleiben einzeln start- und
    stoppbar; was während eines Laufs startet, gehört zu ihm.
  - Kästchen für Pumpe, TSI und Grimm zeigen immer, was misst, wie viele Datensätze geschrieben
    sind und ob eine Datei gesperrt ist.
- **Neue Ablage** unter `Dokumente\PM-Control\`:
  - `Messungen\Pumpe`, `Messungen\TSI`, `Messungen\Grimm`: jede Messung eines Geräts, auch die eines
    Laufs. Name: `JJJJMMTT_hhmmss[_Lauf][_Name]_Gerät`. Jeder Start beginnt eine neue Datei, jeder
    Stopp schließt sie.
  - `Messungen\Marken\<Datum>_marken.csv`: alle Marken des Tages.
  - `Läufe\<Stempel>_<Name>\`: `lauf.json` (Geräte, Programme, Liste der Dateien mit Start, Ende,
    Datensätzen) und `marken.csv`.
  - Die Pumpen-CSV heißt nicht mehr `…_frequency_converter_values.csv`; Spalten wie bisher.
- **Dateien trotz Excel**: Die Messdateien bleiben während der Messung offen. Ist eine Datei gesperrt,
  werden die Datensätze gepuffert und nachgeschrieben; die Anzeige meldet „Datei gesperrt“.
  **Kopie öffnen** öffnet eine Kopie in Excel und lässt die Messdatei frei. Bisher ging bei der Pumpe
  die Zeile verloren, und TSI/Grimm brachen ab.
- **TSI und Grimm getrennt**: Im Reiter PM-Messung hat jedes Gerät eine Karte mit Start/Stopp, Name
  der Messung, Zustand, Datensätzen und Datei. Dazu „TSI und Grimm starten/stoppen“.
- **TSI schreibt jetzt**: Die App startet den TSI mit Task „Start Messung“; nur dann schreibt er
  Messdaten. Bei einem anderen Task und ohne Verbindung steht ein Hinweis in der Karte. Bisher stand
  die Vorgabe auf „Processdata“ wie im LabVIEW-Frontpanel.
- **Marken**:
  - „Marke setzen“ hängt eine Sprechblase an die Maus. Ein Klick in ein Diagramm setzt sie dort; Zeit,
    Höhe und Diagramm werden gemerkt. Erneuter Klick oder Esc bricht ab, Enter im Textfeld setzt die
    Marke sofort.
  - Alle Marken haben Farbe und Linienart nach Art (Lauf, Start, Stopp, Stufe, TSI/Grimm, Fehler,
    eigene). Den Text zeigt ein Kasten beim Überfahren der Linie mit der Maus. Liegen mehrere Marken
    nah beieinander, stehen sie dort untereinander; so überschneidet sich nichts.
  - Menü „Marken“ blendet Arten aus.
- **Status der Pumpe in einem Wort**: „läuft · Soll erreicht“, „bereit“, „Fehler“ … als farbiges Feld,
  alle Bits im Tooltip.
- **Pausen bleiben Lücken**: Nach Stopp und neuem Start (oder Verbindungsverlust) verbindet die Kurve
  die Pause nicht mehr.

## 0.2.0 – 2026-12-10

Bedienung und Auswertung verbessert, weiterhin nur gegen Simulatoren geprüft.

- **Kopfzeile** über allen Reitern:
  - Zeitfenster (5 min, 30 min, 2 h, 8 h, alles) und **Live**: Die Ansicht folgt den neuen Werten.
    Zoomen oder Verschieben hält sie an, Live schaltet zurück.
  - Zeitachse als **Uhrzeit** oder **seit Laufbeginn**, keine Sekunden-Dezimalen mehr.
  - **Marken** mit Text („Filter gewechselt“). Sie erscheinen als Linie in allen Plots, in `marken.csv`
    und in der Pumpen-CSV (Spalte `marke`). Start, Stopp, Programmstufen und Fehler setzen
    automatisch Marken.
- **Laufordner**: je Lauf ein Ordner unter `Dokumente\PM-Control\Läufe\`. Er enthält Pumpen-CSV,
  TSI- und Grimm-Datei, `marken.csv` und `lauf.json` (Version, Einstellungen, Programme). Optional
  mit Bezeichnung.
- Neuer Reiter **Übersicht**: Luftstrom mit Sollwert, TSI und Grimm untereinander auf einer
  Zeitachse.
- Reiter **Pumpe**:
  - Achsen „eine“, „je Einheit“ (Teilplots untereinander) oder „normiert 0–100 %“; Auswahl und Modus
    werden gespeichert.
  - **Sollwert-Programm** mit Stufen (Sollwert, Dauer), springend. Am Ende stoppen oder Sollwert halten.
    Laden und Speichern möglich; Stopp beendet das Programm immer.
  - Statuswort im Klartext. Fehler aus Statuswort und allen vier Fehlerwörtern (1041–1044, gesetzte
    Bits).
  - Port als Auswahl der vorhandenen COM-Ports.
- Reiter **PM-Messung**: Grimm-Port als Auswahl. Die Dateien liegen im Laufordner.
- Reiter **Info und Update**:
  - Selbsttest per Knopf, Log, Daten- und Laufordner öffnen;
  - Liste der Änderungen, Link zu allen Versionen.
- Die CSV der Pumpe hat eine Spalte mehr (`marke`) und liest 46 statt 45 Register.
- Sicherheit:
  - Ein Programm bricht ab und setzt Sollwert 0, wenn die Verbindung länger als 5 s fehlt oder der
    Umrichter „Fehler aktiv“ meldet.
  - Kann Sollwert 0 nicht geschrieben werden, steht „STOPP NICHT BESTÄTIGT“ in Alarmfarbe.
  - Umverbinden ist gesperrt, solange die Pumpe läuft.
  - Beim Beenden fragt PM-Control nach, wenn Pumpe, Programm oder Messung noch laufen.
- Stabilität: Die Speicherbereinigung läuft nur im GUI-Thread (seltener Absturz behoben). Es zeichnet
  nur der sichtbare Reiter.

## 0.1.0 – 2026-12-09

Erste Fassung, nur gegen Simulatoren geprüft.

- Reiter **Pumpe**: KOSTAL INVEOR über Modbus RTU (pymodbus 3) mit Startfolge, Registern und Faktoren
  des bisherigen Skripts `frequency_converter.py`. Start, Sollwert setzen, Stopp (Sollwert 0), Istwerte,
  Verlauf mit Mehrfachauswahl aller 23 Größen des Skripts (dazu Fehlerwort), CSV. Umrechnungen nach
  Handbuch berichtigt, CSV-Kopf passt zu den Spalten. Beim Beenden wird Sollwert 0 gesendet.
- Reiter **PM-Messung**: Nachbau der LabVIEW-Software `TSI_Data.vi` (TSI über TCP, Grimm seriell),
  Dateien wie LabVIEW, Verlauf PM1–PM10. Die Geräteprotokolle sind noch nicht am Gerät geprüft.
- Reiter **Info und Update**: Version, Simulator-Modus, Update über GitHub Releases (SHA256-geprüft,
  neben der alten Version installiert, Rückfall möglich).
- `PM-Control.exe --selbsttest` prüft alles gegen die Simulatoren.
