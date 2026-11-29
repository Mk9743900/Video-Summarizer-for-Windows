"""Visual Mode: FFmpeg scene-change frame extraction + EasyOCR on-screen text reading."""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

from core.config import (
    DEFAULT_FRAME_WIDTH,
    DEFAULT_MAX_FRAMES,
    DEFAULT_SCENE_THRESHOLD,
    TEMP_DIR,
    check_ffmpeg,
    ensure_dirs,
)
from core.media import format_timestamp

ProgressCallback = Callable[[str, int | None], None]

_EASYOCR_READER = None


def _get_ocr_reader():
    global _EASYOCR_READER
    if _EASYOCR_READER is None:
        import easyocr
        # Keep EasyOCR on CPU to preserve the 4GB GPU VRAM for Ollama / Whisper
        _EASYOCR_READER = easyocr.Reader(["en"], gpu=False, verbose=False)
    return _EASYOCR_READER


def _get_video_duration(video_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        if res.returncode == 0 and res.stdout.strip():
            return float(res.stdout.strip())
    except Exception:
        pass
    return 0.0


def extract_key_frames(
    video_path: Path,
    max_frames: int = DEFAULT_MAX_FRAMES,
    scene_threshold: float = DEFAULT_SCENE_THRESHOLD,
    max_width: int = DEFAULT_FRAME_WIDTH,
    progress_cb: ProgressCallback | None = None,
) -> list[dict]:
    """
    Extract downscaled key frames on scene changes using FFmpeg.
    Falls back to uniform interval sampling if fewer than 3 scene changes are found.
    Returns list of dicts: {timestamp, timestamp_str, image_path, ocr_text}.
    """
    ensure_dirs()
    ok, msg = check_ffmpeg()
    if not ok:
        raise RuntimeError(msg)

    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    session_dir = TEMP_DIR / f"frames_{int(time.time() * 1000)}"
    session_dir.mkdir(parents=True, exist_ok=True)

    if progress_cb:
        progress_cb("Detecting scene changes...", 15)

    out_pattern = str(session_dir / "frame_%04d.jpg")
    vf_scene = f"select='gt(scene,{scene_threshold})',scale='min({max_width},iw)':-2,showinfo"
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vf",
        vf_scene,
        "-vsync",
        "vfr",
        "-frames:v",
        str(max_frames),
        "-q:v",
        "4",
        out_pattern,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)

    timestamps: list[float] = []
    for line in res.stderr.splitlines():
        if "showinfo" in line and "pts_time:" in line:
            m = re.search(r"pts_time:([0-9.]+)", line)
            if m:
                timestamps.append(float(m.group(1)))

    frame_files = sorted(session_dir.glob("frame_*.jpg"))

    # If scene detection yielded too few frames (common in screen recordings with subtle UI clicks),
    # fall back to evenly spaced frames across the video.
    if len(frame_files) < 3:
        for f in frame_files:
            f.unlink(missing_ok=True)
        timestamps.clear()

        duration = _get_video_duration(video_path)
        target_count = min(max_frames, 12)
        if duration > 1.0:
            fps_val = target_count / duration
            vf_fps = f"fps={fps_val:.5f},scale='min({max_width},iw)':-2,showinfo"
        else:
            vf_fps = f"fps=1,scale='min({max_width},iw)':-2,showinfo"

        cmd_fb = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            vf_fps,
            "-frames:v",
            str(target_count),
            "-q:v",
            "4",
            out_pattern,
        ]
        res_fb = subprocess.run(cmd_fb, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        for line in res_fb.stderr.splitlines():
            if "showinfo" in line and "pts_time:" in line:
                m = re.search(r"pts_time:([0-9.]+)", line)
                if m:
                    timestamps.append(float(m.group(1)))
        frame_files = sorted(session_dir.glob("frame_*.jpg"))

    frames: list[dict] = []
    for idx, fpath in enumerate(frame_files[:max_frames]):
        ts = timestamps[idx] if idx < len(timestamps) else float(idx)
        frames.append(
            {
                "timestamp": ts,
                "timestamp_str": format_timestamp(ts),
                "image_path": str(fpath),
                "ocr_text": "",
            }
        )

    return frames


def run_ocr_on_frames(
    frames: list[dict],
    progress_cb: ProgressCallback | None = None,
) -> list[dict]:
    """Run EasyOCR on extracted frames, updating ocr_text in place and reporting progress."""
    if not frames:
        return frames

    if progress_cb:
        progress_cb("Loading OCR reader...", 40)

    reader = _get_ocr_reader()
    total = len(frames)

    for idx, frame in enumerate(frames, start=1):
        if progress_cb:
            pct = 40 + int((idx / total) * 55)
            progress_cb(f"Reading frames {idx}/{total}...", pct)
        try:
            results = reader.readtext(frame["image_path"], detail=0, paragraph=True)
            cleaned = "\n".join(str(line).strip() for line in results if str(line).strip())
            frame["ocr_text"] = cleaned
        except Exception as exc:
            frame["ocr_text"] = f"(OCR error: {exc})"

    if progress_cb:
        progress_cb("Frame reading complete.", 100)
    return frames


def cleanup_frame_session(frames: list[dict]) -> None:
    """Remove temporary frame session directory if it lives inside TEMP_DIR."""
    if not frames:
        return
    try:
        parent = Path(frames[0]["image_path"]).parent
        if parent.parent == TEMP_DIR and parent.name.startswith("frames_"):
            shutil.rmtree(parent, ignore_errors=True)
    except Exception:
        pass
