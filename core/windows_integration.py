"""Optional Windows File Explorer right-click context menu integration (HKCU, no admin needed)."""

from __future__ import annotations

import sys
from pathlib import Path

from core.config import APP_DIR, SUPPORTED_VIDEO_EXTS

MENU_KEY_NAME = "VideoSummarizer"
MENU_LABEL = "Summarize video"


def _get_launch_command() -> str:
    venv_pythonw = APP_DIR / "venv" / "Scripts" / "pythonw.exe"
    venv_python = APP_DIR / "venv" / "Scripts" / "python.exe"
    exe = venv_pythonw if venv_pythonw.exists() else (venv_python if venv_python.exists() else Path(sys.executable))
    app_py = APP_DIR / "app.py"
    return f'"{exe}" "{app_py}" "%1"'


def is_context_menu_installed() -> bool:
    """Return True if the Explorer context menu entry is currently registered."""
    if sys.platform != "win32":
        return False
    import winreg

    try:
        key_path = rf"Software\Classes\SystemFileAssociations\.mp4\shell\{MENU_KEY_NAME}"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path):
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def install_context_menu() -> None:
    """Add 'Summarize video' right-click entry for video files in Windows File Explorer."""
    if sys.platform != "win32":
        raise RuntimeError("Windows File Explorer integration is only available on Windows.")
    import winreg

    cmd_str = _get_launch_command()
    for ext in sorted(SUPPORTED_VIDEO_EXTS):
        base_path = rf"Software\Classes\SystemFileAssociations\{ext}\shell\{MENU_KEY_NAME}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, MENU_LABEL)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_path + r"\command") as cmd_key:
            winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, cmd_str)


def remove_context_menu() -> None:
    """Remove 'Summarize video' right-click entry from Windows File Explorer."""
    if sys.platform != "win32":
        return
    import winreg

    for ext in sorted(SUPPORTED_VIDEO_EXTS):
        base_path = rf"Software\Classes\SystemFileAssociations\{ext}\shell\{MENU_KEY_NAME}"
        for sub in (base_path + r"\command", base_path):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                pass
