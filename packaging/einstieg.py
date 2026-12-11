"""Einstieg der exe (PyInstaller): startet die Oberfläche bzw. den Selbsttest."""

import sys

from partikel.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
