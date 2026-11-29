# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Video Summarizer (Windows & macOS)."""

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

block_cipher = None

datas = []
binaries = []
hiddenimports = [
    "core.config",
    "core.media",
    "core.visual",
    "core.brains",
    "core.library",
    "core.windows_integration",
    "floating_widget",
    "yt_dlp",
    "youtube_transcript_api",
    "google.genai",
]

for pkg in ("faster_whisper", "ctranslate2", "easyocr"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# Bundle bin/ (ffmpeg, ffprobe) if present during CI build
bin_dir = Path("bin")
if bin_dir.is_dir():
    for f in bin_dir.iterdir():
        if f.is_file():
            binaries.append((str(f), "bin"))

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=binaries,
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
    [],
    exclude_binaries=True,
    name="VideoSummarizer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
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
    name="VideoSummarizer",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="VideoSummarizer.app",
        icon=None,
        bundle_identifier="com.mk9743900.videosummarizer",
        info_plist={
            "NSHighResolutionCapable": True,
            "LSUIElement": False,
        },
    )
