"""Configuration, constants, and environment checks for Video Summarizer."""

import os
import shutil
import sys
from pathlib import Path

IS_FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent


def _get_writable_data_dir() -> Path:
    """Use user data dir when installed as .exe/.app; project folder when run from source."""
    if not IS_FROZEN:
        return APP_DIR
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "VideoSummarizer"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "VideoSummarizer"
    return Path.home() / ".local" / "share" / "VideoSummarizer"


DATA_DIR = _get_writable_data_dir()
LIBRARY_DIR = DATA_DIR / "library"
TEMP_DIR = DATA_DIR / ".tmp"

SUPPORTED_VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm"}
SUPPORTED_AUDIO_EXTS = {".mp3", ".m4a", ".wav"}
SUPPORTED_MEDIA_EXTS = SUPPORTED_VIDEO_EXTS | SUPPORTED_AUDIO_EXTS

OLLAMA_BASE_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
DEFAULT_LOCAL_TEXT_MODEL = "llama3.2:3b"
ALT_LOCAL_TEXT_MODEL = "qwen2.5:3b"
LOCAL_VISION_CANDIDATES = ["qwen2.5vl:3b", "gemma3:4b", "moondream"]

MODEL_SIZE_HINTS = {
    "llama3.2:3b": "~2.0 GB",
    "qwen2.5:3b": "~1.9 GB",
    "qwen2.5vl:3b": "~3.2 GB",
    "gemma3:4b": "~3.3 GB",
    "moondream": "~1.7 GB",
}

GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_INLINE_VIDEO_MAX_BYTES = 18 * 1024 * 1024  # 18 MB safe inline threshold

DEFAULT_MAX_FRAMES = 25
DEFAULT_SCENE_THRESHOLD = 0.35
DEFAULT_FRAME_WIDTH = 960
MIN_SPEECH_CHARS_FOR_AUTO_VISUAL = 80


def ensure_dirs() -> None:
    """Ensure library and temporary directories exist."""
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)


def _prepend_bundled_bin_to_path() -> None:
    """Ensure bundled ffmpeg/ffprobe inside PyInstaller bin/ are discoverable on PATH."""
    for candidate in (BUNDLE_DIR / "bin", APP_DIR / "bin"):
        if candidate.is_dir():
            cur_path = os.environ.get("PATH", "")
            if str(candidate) not in cur_path:
                os.environ["PATH"] = str(candidate) + os.pathsep + cur_path


_prepend_bundled_bin_to_path()


def check_ffmpeg() -> tuple[bool, str]:
    """Return (is_installed, path_or_install_help)."""
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        return True, ffmpeg_path
    install_cmd = "brew install ffmpeg" if sys.platform == "darwin" else "winget install Gyan.FFmpeg"
    return (
        False,
        "FFmpeg was not found on your PATH.\n"
        f"Install it with:\n  {install_cmd}\n"
        "Then restart Video Summarizer.",
    )
