"""Brücke Kern → GUI: QTimer im GUI-Thread holt `kern.bild()` ab und sendet es als Signal (wie gms)."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal

from partikel.kern import Kern

log = logging.getLogger(__name__)


class Bruecke(QObject):
    bild = Signal(object)

    def __init__(self, kern: Kern, takt_ms: int = 200, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.kern = kern
        self._timer = QTimer(self)
        self._timer.setInterval(takt_ms)
        self._timer.timeout.connect(self.abfragen)
        self._timer.start()

    def abfragen(self) -> None:
        try:
            self.bild.emit(self.kern.bild())
        except Exception:
            log.exception("Bild abholen gescheitert")

    def anhalten(self) -> None:
        self._timer.stop()
