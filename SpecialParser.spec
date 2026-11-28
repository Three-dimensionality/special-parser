"""PyInstaller one-file Windows desktop build."""

from pathlib import Path

root = Path(SPECPATH)
icon = root / "icon.ico"

a = Analysis(
    [str(root / "special_parser" / "app" / "gui.py")],
    pathex=[str(root)],
    binaries=[],
    datas=[(str(icon), "assets")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="SpecialParser",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon),
)
