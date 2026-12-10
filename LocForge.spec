# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for LocForge (onedir build).

Build:  pyinstaller --noconfirm --clean LocForge.spec
Output: dist/LocForge/LocForge.exe
"""

import sys
from pathlib import Path

block_cipher = None
ROOT = Path(SPECPATH)

datas = [
    (str(ROOT / "ui"), "ui"),
    (str(ROOT / "config"), "config"),
]

hiddenimports = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel",
    "shiboken6",
    "openai",
    "keyring",
    # LF-BUG-032: only the Windows backend (+ the chainer fallback) is
    # bundled — macOS/SecretService/kwallet backends were force-bundled by
    # the old hiddenimports list and added megabytes to a Windows-only EXE.
    "keyring.backends.Windows",
    "keyring.backends.chainer",
]

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "numpy",
        "PIL",
        "PyQt5",
        "IPython",
        "jupyter",
        # LF-BUG-032: build/test tools must never ship inside the runtime
        # bundle (they were only listed in requirements.txt before).
        "pytest",
        "pyinstaller",
        "PyInstaller",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LocForge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # windowed app — no console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LocForge",
)

# --- Post-build hygiene (LF-BUG-032) -------------------------------------
# The Chromium DevTools resource pak (~72 MB) is only useful when debugging
# the WebEngine view; end users never need it. PyInstaller has no built-in
# switch for it, so remove it from the collected distribution directly.
import shutil  # noqa: E402

_dist = ROOT / "dist" / "LocForge"
_removed = 0
for _pak in _dist.rglob("qtwebengine_devtools_resources*.pak"):
    try:
        _pak.unlink()
        _removed += 1
    except OSError:
        pass
if _removed:
    print(f"[spec] removed {_removed} devtools resource pak(s) from dist")
