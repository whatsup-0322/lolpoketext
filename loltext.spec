# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['loltext_gui.py'],
    pathex=[],
    binaries=[],
    datas=[('loltext.ico', '.'), ('portraits','portraits')],
    hiddenimports=['pystray._win32','winrt.windows.foundation','winrt.windows.foundation.collections','winrt.windows.globalization','winrt.windows.storage.streams','winrt.windows.graphics.imaging','winrt.windows.media.ocr'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'numpy', 'pandas'],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,


    name='loltext',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    version='version.txt',
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='loltext.ico',
)

app = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='loltext')



