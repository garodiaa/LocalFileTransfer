# -*- mode: python ; coding: utf-8 -*-

import sys
import os

block_cipher = None

datas = [
    ('templates', 'templates'),
    ('static', 'static'),
]

hiddenimports = [
    'jinja2',
    'werkzeug',
    'werkzeug.serving',
    'werkzeug.security',
    'qrcode',
    'PIL',
    'PIL.Image',
    'PIL.ImageTk',
    'flask',
    'tkinter',
    'tkinter.filedialog',
    'tkinter.font',
    'tkinter.messagebox',
]

a = Analysis(
    ['server.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='LocalFileTransfer',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
