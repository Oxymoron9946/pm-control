# PyInstaller-Spec für PM-Control: Ordner (onedir) mit PM-Control.exe, ohne Konsole.
# Aufruf über packaging/build_windows.ps1 oder direkt im Projektordner:
#   pyinstaller packaging/pm_control.spec --noconfirm --distpath dist --workpath build
# Ergebnis: dist/PM-Control-X.Y.Z/PM-Control.exe (+ _internal/)
# onedir statt onefile: startet schneller, wird seltener von Virenscannern gemeldet.
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

PROJEKT = Path(SPECPATH).parent  # noqa: F821 – von PyInstaller gesetzt
VERSION = re.search(
    r'__version__ = "([^"]+)"', (PROJEKT / "src" / "partikel" / "__init__.py").read_text("utf-8")
)[1]

a = Analysis(  # noqa: F821
    [str(PROJEKT / "packaging" / "einstieg.py")],
    datas=collect_data_files("partikel"),  # daten/*.toml
    hiddenimports=["pymodbus.client", "serial"],  # werden erst in Funktionen importiert
    excludes=["tkinter", "matplotlib", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PM-Control",
    console=False,
    icon=str(PROJEKT / "src" / "partikel" / "daten" / "pm_control.ico"),  # packaging/symbol.py
    upx=False,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name=f"PM-Control-{VERSION}",
)
