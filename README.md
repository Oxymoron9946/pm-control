# PM-Control

Steuerung und Messung für einen Partikel-Teststand unter Windows:

- **Pumpe**: Luftstrom-Pumpe mit Frequenzumrichter KOSTAL INVEOR über Modbus RTU. Start, Sollwert,
  Stopp, Sollwert-Programm, Istwerte mit Status im Klartext, Verlauf, CSV.
- **PM-Messung**: TSI-Partikelmessgerät (TCP) und Grimm-Gerät (seriell), PM1/PM2.5/PM4/PM10 als
  Verlauf und Textdateien. Nachbau einer LabVIEW-Software; die Geräteprotokolle sind noch **nicht am
  Gerät geprüft**.
- **Übersicht** aller Verläufe auf einer Zeitachse, **Marken**, ausdrückliche **Läufe**.
- **Simulator** für alle Geräte, **Selbsttest**, **Update** über GitHub Releases.

Stand: Version 0.3.0, nur gegen Simulatoren geprüft. Der erste Einsatz an den Geräten geschieht mit
Aufsicht und im Vergleich mit den bisherigen Programmen.

## Bedienung in Kürze

- **Kopfzeile**: Zeitfenster und **Live**. Live folgt den neuen Werten; Zoomen oder Verschieben mit der
  Maus hält die Ansicht an, ein Klick auf Live schaltet zurück. Die Zeit lässt sich als Uhrzeit oder
  seit Laufbeginn anzeigen. Das Menü **Marken** blendet Arten von Marken aus.
- **Marke setzen**: Text eintragen (oder leer lassen), Knopf klicken. Eine Sprechblase hängt an der
  Maus; ein Klick in ein Diagramm setzt die Marke dort (Zeit, Höhe und Diagramm werden gemerkt). Ohne
  Text fragt ein kleines Feld danach. Erneuter Klick auf den Knopf oder Esc bricht ab. Enter im
  Textfeld setzt die Marke sofort auf „jetzt“.
- **Marken lesen**: Die Linien tragen keinen Text. Mit der Maus über eine Linie fahren: Ein Kasten zeigt
  Uhrzeit und Text aller Marken an dieser Stelle untereinander.
- **Lauf** (Leiste unter der Kopfzeile): Name eintragen, Geräte wählen (Pumpe mit dem Sollwert oder
  dem Programm aus dem Reiter Pumpe, TSI, Grimm), **Lauf starten**. Das grüne Band zeigt Name, Beginn
  und Dauer. **Lauf beenden** stoppt alle Geräte und schließt den Lauf; mit „endet mit Programm“
  geschieht das nach der letzten Stufe von selbst. Geräte lassen sich auch ohne Lauf einzeln starten.
- **Ablage** unter `Dokumente\PM-Control\`:
  - `Messungen\Pumpe`, `Messungen\TSI`, `Messungen\Grimm`: jede Messung eines Geräts als eigene Datei,
    `JJJJMMTT_hhmmss[_Lauf][_Name]_Gerät`. Jeder Start beginnt eine neue Datei, jeder Stopp schließt
    sie. Messungen eines Laufs tragen seinen Namen.
  - `Messungen\Marken\<Datum>_marken.csv`: alle Marken des Tages.
  - `Läufe\<Stempel>_<Name>\lauf.json` und `marken.csv`: Metadaten, Liste der Dateien, Marken des
    Laufs.
- **Dateien in Excel ansehen**: am besten mit **Kopie öffnen** neben der Datei. Öffnet man die
  Messdatei selbst, schreibt PM-Control weiter oder puffert die Zeilen, solange Excel sie sperrt, und
  schreibt sie danach nach („Datei gesperrt“ in der Anzeige).
- **PM-Messung**: TSI und Grimm haben je eine Karte mit Start/Stopp, Name, Zustand und Datei. Der TSI
  schreibt nur bei Task **„Start Messung“** Messdaten (Vorgabe der App).
- **Pumpe**: „Größen wählen“ legt mehrere Größen in den Verlauf. „Achsen“ zeigt sie auf einer Achse,
  je Einheit untereinander oder normiert (0–100 % des sichtbaren Bereichs). Das **Sollwert-Programm**
  fährt Stufen (Sollwert, Dauer in Minuten) nacheinander ab. Am Ende stoppt es die Pumpe oder hält
  den letzten Sollwert. **Stopp** beendet Programm und Pumpe.
- **Plots**: Mit Rechtsklick in einen Plot lässt er sich als Bild oder CSV exportieren (pyqtgraph).

## Installation am PC des Stands

1. Auf der Seite **Releases** dieses Repos das neueste `PM-Control-X.Y.Z-win64.zip` und
   `SHA256SUMS.txt` laden.
2. Prüfsumme vergleichen (PowerShell):

   ```powershell
   Get-FileHash .\PM-Control-X.Y.Z-win64.zip -Algorithm SHA256
   ```

   Der Wert muss in `SHA256SUMS.txt` neben dem Dateinamen stehen (Groß-/Kleinschreibung egal).
3. Das ZIP nach `C:\PM-Control\` entpacken. Danach liegen dort `PM-Control.cmd`, `aktuell.txt` und
   der Ordner `PM-Control-X.Y.Z\`.
4. Eine Verknüpfung auf `C:\PM-Control\PM-Control.cmd` auf den Desktop legen. Sie startet immer die
   Version, die in `aktuell.txt` steht.
5. Beim ersten Start warnt Windows SmartScreen („Der Computer wurde durch Windows geschützt“), weil die
   exe nicht signiert ist: **Weitere Informationen → Trotzdem ausführen**.
6. Prüfen: `C:\PM-Control\PM-Control-X.Y.Z\PM-Control.exe --selbsttest --ergebnis selbsttest.txt`,
   dann `selbsttest.txt` lesen. Es muss „Ergebnis: OK“ darin stehen.

Einstellungen und Logs liegen in `%APPDATA%\PM-Control\` und bleiben bei Updates erhalten.

## Sicherheit der Pumpe

- **Stopp** setzt Sollwert 0. Während der Startfolge (etwa 4 s) wirkt er direkt danach.
- **Sollwert-Programm**: bricht ab und setzt Sollwert 0, wenn die Verbindung länger als 5 s fehlt
  oder der Umrichter „Fehler aktiv“ meldet.
- **Stopp nicht bestätigt**: Kann Sollwert 0 nicht geschrieben werden, steht das in Alarmfarbe im
  Reiter Pumpe. Dann greift nur der Bus-Timeout am Gerät (siehe unten).
- Befehle werden nacheinander ausgeführt. Ein Stopp während der Startfolge (etwa 4 s) wirkt direkt
  danach; den Not-Aus ersetzt PM-Control nicht.
- **Beenden** sendet Sollwert 0 und schließt den Port. Scheitert die Startfolge nach der Freigabe, sendet
  PM-Control ebenfalls Sollwert 0.
- **Rückfallebene am Gerät:** Der Bus-Timeout des Umrichters (Parameter 6.062, Werkseinstellung 5 s)
  schaltet den Antrieb ab, wenn PM-Control nicht mehr antwortet, etwa bei einem Absturz oder einem
  gezogenen Kabel. Vor dem ersten Einsatz am Gerät prüfen, dass 6.062 ≠ 0 ist.
- Bricht die Verbindung ab, zeigt der Reiter Pumpe „Keine Verbindung, Werte veraltet“ und blendet die
  Werte aus.

## Update

- Beim Start sucht PM-Control nach einer neueren Version (abschaltbar im Reiter „Info und Update“).
- **Update installieren** ist nur möglich, wenn die Pumpe steht und keine PM-Messung läuft. Die App
  lädt das ZIP, prüft die SHA256-Summe und entpackt die neue Version neben die alte. Dann stellt sie
  `aktuell.txt` um.
- **Neu starten** startet die neue Version. Die letzten drei Versionen bleiben liegen.
- **Zurück zur alten Version**: in `C:\PM-Control\aktuell.txt` den alten Ordnernamen eintragen, z. B.
  `PM-Control-0.1.0`, oder deren `PM-Control.exe` direkt starten.
- Herkunft prüfen (optional, mit GitHub CLI):
  `gh attestation verify PM-Control-X.Y.Z-win64.zip --repo <konto>/<repo>`.

## Entwicklung

```bash
uv sync --extra gui --extra labor
uv run pytest -q                              # Tests (GUI offscreen)
uv run python -m partikel.gui.app --sim       # Oberfläche mit Simulatoren
uv run python -m partikel.gui.app --selbsttest
uv run python -m partikel.pm --sim --task "Start Messung" --dauer 10 --out ./lauf   # PM ohne GUI
```

Aufbau: `partikel.kern` (Threads, ohne Qt), `partikel.pumpe`, `partikel.tsi`, `partikel.grimm`,
`partikel.pm`, `partikel.update`, `partikel.gui` (PySide6, pyqtgraph). Die GUI spricht nur mit dem Kern,
nie mit Geräten.

## Release (Version veröffentlichen)

Checkliste in [RELEASE.md](RELEASE.md): Version in `pyproject.toml` und `src/partikel/__init__.py`
erhöhen, `src/partikel/daten/CHANGELOG.md` ergänzen, Tag `vX.Y.Z` pushen. GitHub Actions baut dann die exe
(`packaging/build_windows.ps1`), führt den Selbsttest aus und erstellt das Release mit ZIP, Prüfsummen
und Build-Attestation. Bauen auf einem eigenen Windows-Rechner geht mit demselben Skript.

## Lizenz

MIT, siehe [LICENSE](LICENSE).
