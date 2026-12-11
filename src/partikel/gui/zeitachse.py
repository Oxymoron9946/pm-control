"""Zeitachse (Uhrzeit oder seit Laufbeginn) und gemeinsame Zeitsteuerung aller Verlaufsplots.

`zeit_texte` ist eine reine Funktion (testbar ohne Fenster). `ZeitAchse` nutzt sie für die
Beschriftung. `Zeitsteuerung` hält alle registrierten Plots auf demselben Zeitbereich:
- Live: Bei jedem `anwenden(jetzt)` zeigt jeder Plot das Fenster [jetzt − Zeitfenster, jetzt]
  (Zeitfenster 0 = alles).
- Zoomt oder verschiebt jemand einen Plot von Hand, geht Live aus, und die anderen Plots übernehmen
  den Bereich. Ein Klick auf Live schaltet zurück.
Die x-Werte sind immer Unix-Zeit in s; der Bezug ändert nur die Beschriftung.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from datetime import datetime

import pyqtgraph as pg
from PySide6.QtCore import QObject, Signal


def zeit_texte(
    werte: Sequence[float], abstand_s: float, bezug: str = "uhrzeit", start: float | None = None
) -> list[str]:
    """Beschriftungen für Unix-Zeiten `werte` bei Tick-Abstand `abstand_s`.

    uhrzeit: < 60 s Abstand „hh:mm:ss“, ab 6 h „TT.MM. hh:mm“, sonst „hh:mm“.
    seit_start: Zeit seit `start` als „m:ss“ / „h:mm:ss“ (< 60 s Abstand) bzw. „h:mm“.
    """
    if bezug == "seit_start" and start is not None:
        texte = []
        for v in werte:
            rel = v - start
            vz, rel = ("−", -rel) if rel < 0 else ("", rel)
            h, rest = divmod(round(rel), 3600)
            m, s = divmod(rest, 60)
            if abstand_s < 60:
                texte.append(f"{vz}{h}:{m:02d}:{s:02d}" if h else f"{vz}{m}:{s:02d}")
            else:
                texte.append(f"{vz}{h}:{m:02d}")
        return texte
    fmt = "%H:%M:%S" if abstand_s < 60 else ("%d.%m. %H:%M" if abstand_s >= 6 * 3600 else "%H:%M")
    texte = []
    for v in werte:
        try:
            texte.append(datetime.fromtimestamp(v).strftime(fmt))
        except (OverflowError, OSError, ValueError):
            texte.append("")
    return texte


LINKS_BREITE = 72  # Pixel für die y-Achse, damit Teilplots untereinander bündig sind


class ZeitAchse(pg.AxisItem):
    """Untere Achse mit `zeit_texte`; Bezug über `setze_bezug`."""

    def __init__(self) -> None:
        super().__init__(orientation="bottom")
        self.bezug = "uhrzeit"
        self.start: float | None = None

    def setze_bezug(self, bezug: str, start: float | None) -> None:
        self.bezug, self.start = bezug, start
        self.picture = None  # neu zeichnen
        self.update()

    def tickStrings(
        self, values: list[float], scale: float, spacing: float
    ) -> list[str]:  # Qt-Name
        return zeit_texte(values, spacing, self.bezug, self.start)


class Zeitsteuerung(QObject):
    """Ein Zeitbereich für alle registrierten PlotItems; `live_geaendert` meldet Live an/aus."""

    live_geaendert = Signal(bool)

    def __init__(
        self, fenster_min: int, bezug: str, umfang: Callable[[], tuple[float, float] | None]
    ):
        super().__init__()
        self.fenster_min = fenster_min
        self.bezug = bezug
        self.start: float | None = None
        self.live = True
        self._umfang = umfang
        self._plots: list[pg.PlotItem] = []
        self._achsen: list[ZeitAchse] = []
        self._schluessel: list[str] = []
        self._sperre = False
        self._bereich: tuple[float, float] | None = None  # zuletzt gesetzter Bereich

    def registrieren(self, plot: pg.PlotItem, achse: ZeitAchse, schluessel: str = "") -> None:
        """Plot an die Zeitsteuerung hängen; `schluessel` benennt ihn für platzierte Marken."""
        plot.enableAutoRange(x=False)
        plot.getViewBox().sigRangeChangedManually.connect(self._von_hand)
        self._plots.append(plot)
        self._achsen.append(achse)
        self._schluessel.append(schluessel)
        achse.setze_bezug(self.bezug, self.start)
        if self._bereich is not None:  # neue Teilplots sofort auf den aktuellen Bereich
            self._sperre = True
            try:
                plot.setXRange(*self._bereich, padding=0)
            finally:
                self._sperre = False

    def abmelden(self, plot: pg.PlotItem) -> None:
        if plot in self._plots:
            i = self._plots.index(plot)
            del self._plots[i]
            del self._achsen[i]
            del self._schluessel[i]
            with contextlib.suppress(RuntimeError, TypeError):
                plot.getViewBox().sigRangeChangedManually.disconnect(self._von_hand)

    def plots(self) -> list[tuple[str, pg.PlotItem]]:
        """(Schlüssel, Plot) aller registrierten Plots mit Schlüssel."""
        return [(s, p) for s, p in zip(self._schluessel, self._plots, strict=True) if s]

    def setze_fenster(self, minuten: int) -> None:
        self.fenster_min = minuten
        self.setze_live(True)

    def setze_bezug(self, bezug: str, start: float | None = None) -> None:
        self.bezug = bezug
        if start is not None:
            self.start = start
        for a in self._achsen:
            a.setze_bezug(self.bezug, self.start)

    def setze_start(self, start: float | None) -> None:
        """Laufbeginn für den Bezug „seit Laufbeginn“."""
        if start != self.start and start is not None:
            self.start = start
            for a in self._achsen:
                a.setze_bezug(self.bezug, self.start)

    def setze_live(self, live: bool) -> None:
        if live != self.live:
            self.live = live
            self.live_geaendert.emit(live)

    def bereich(self, jetzt: float) -> tuple[float, float] | None:
        """Sichtbarer x-Bereich bei Live."""
        if self.fenster_min > 0:
            return jetzt - self.fenster_min * 60.0, jetzt
        u = self._umfang()
        if u is None:
            return None
        a, b = u
        return (a, b) if b > a else (a - 30.0, a + 30.0)

    def anwenden(self, jetzt: float) -> None:
        if not self.live:
            return
        rng = self.bereich(jetzt)
        if rng is None:
            return
        self._bereich = rng
        self._sperre = True
        try:
            for p in self._plots:
                ansicht = p.getViewWidget()
                if ansicht is None or ansicht.isVisible():  # verborgene beim Reiterwechsel
                    p.setXRange(*rng, padding=0)
        finally:
            self._sperre = False

    def _von_hand(self, maske: object = None, *_args: object) -> None:
        """Ein Plot wurde von Hand gezoomt/verschoben: Live aus, Bereich an alle anderen.

        `maske` = [x geändert, y geändert]; nur y (Mausrad über der y-Achse) lässt Live an.
        """
        if self._sperre:
            return
        if isinstance(maske, list | tuple) and maske and not maske[0]:
            return
        quelle = self.sender()
        self.setze_live(False)
        rng = None
        for p in self._plots:
            if p.getViewBox() is quelle:
                rng = p.viewRange()[0]
        if rng is None:
            return
        self._bereich = (float(rng[0]), float(rng[1]))
        self._sperre = True
        try:
            for p in self._plots:
                if p.getViewBox() is not quelle:
                    p.setXRange(*rng, padding=0)
        finally:
            self._sperre = False


def zeit_plot(
    titel: str, einheit: str, achse: ZeitAchse | None = None
) -> tuple[pg.PlotItem, ZeitAchse]:
    """PlotItem mit Zeitachse, Gitter, Legende und Begrenzung auf den sichtbaren Bereich."""
    from partikel.gui import texte as T
    from partikel.gui import theme

    achse = achse or ZeitAchse()
    p = pg.PlotItem(axisItems={"bottom": achse})
    if titel:
        p.setTitle(titel, color=theme.TEXT)
    p.setLabel("left", einheit)
    p.setLabel("bottom", T.ZEIT)
    for seite in ("left", "bottom"):
        p.getAxis(seite).enableAutoSIPrefix(False)  # keine „(x1e+09)“/„(x0.001)“-Zusätze
    p.getAxis("left").setWidth(LINKS_BREITE)  # Teilplots untereinander bündig
    p.showGrid(x=True, y=True, alpha=0.25)
    p.hideButtons()  # kein „A“-Knopf: die Zeitsteuerung bestimmt x (y-Autorange bleibt an)
    p.addLegend(offset=(10, 10))
    p.setClipToView(True)
    p.setDownsampling(auto=True, mode="peak")
    return p, achse
