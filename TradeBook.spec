# -*- mode: python ; coding: utf-8 -*-
import os, sys
from PyInstaller.utils.hooks import collect_submodules

psych_root = os.path.abspath(os.path.join("performance", "psych_engine"))
if psych_root not in sys.path:
    sys.path.insert(0, psych_root)

datas = [
    ("styles.qss", "."),
    ("tradebook.db", "."),
    ("assets", "assets"),
    ("performance/psych_engine/data", "performance/psych_engine/data"),
]
hiddenimports = (
    collect_submodules("performance")
    + collect_submodules("core")
    + ["PySide6.QtSvg", "PySide6.QtSvgWidgets", "pyqtgraph"]
)

a = Analysis(
    ["main.py"],
    pathex=[".", psych_root],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="TradeBook",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False, upx=False, name="TradeBook",
)
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="TradeBook.app",
        bundle_identifier="com.tradebook.app",
    )
