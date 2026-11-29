"""Media acquisition, caption fetching, audio extraction, and transcription."""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from core.config import SUPPORTED_AUDIO_EXTS, SUPPORTED_MEDIA_EXTS, TEMP_DIR, check_ffmpeg, ensure_dirs

ProgressCallback = Callable[[str, int | None], None]


class AuthRequiredError(RuntimeError):
    """Raised when a site (such as Instagram) requires browser login cookies."""


def format_timestamp(seconds: float) -> str:
    """Format seconds as M:SS or H:MM:SS."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def is_url(source: str) -> bool:
    """Return True if source looks like an HTTP/HTTPS URL."""
    s = source.strip().lower()
    return s.startswith("http://") or s.startswith("https://")


def is_youtube_url(url: str) -> bool:
    """Return True if URL belongs to YouTube."""
    host = urlparse(url.strip()).netloc.lower()
    return any(d in host for d in ("youtube.com", "youtu.be", "youtube-nocookie.com"))


def is_instagram_url(url: str) -> bool:
    """Return True if URL belongs to Instagram."""
    host = urlparse(url.strip()).netloc.lower()
    return "instagram.com" in host


def extract_youtube_id(url: str) -> str | None:
    """Extract the 11-character YouTube video ID from common URL formats."""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    if "youtu.be" in host:
        vid = parsed.path.strip("/").split("/")[0]
        return vid or None
    if "youtube.com" in host or "youtube-nocookie.com" in host:
        if parsed.path.startswith("/watch"):
            return parse_qs(parsed.query).get("v", [None])[0]
        for prefix in ("/shorts/", "/embed/", "/live/"):
            if parsed.path.startswith(prefix):
                parts = parsed.path[len(prefix):].strip("/").split("/")
                return parts[0] if parts and parts[0] else None
    return None


def get_media_title(source: str, cookies_browser: str | None = None) -> str:
    """Best-effort title lookup for a URL or local file."""
    if not is_url(source):
        return Path(source).stem

    cmd = ["yt-dlp", "--no-playlist", "--print", "%(title)s", source]
    if cookies_browser and cookies_browser.lower() != "none":
        cmd[1:1] = ["--cookies-from-browser", cookies_browser.lower()]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip().splitlines()[0][:120]
    except Exception:
        pass
    return source


def fetch_youtube_captions(url: str) -> str | None:
    """Fetch existing YouTube captions using youtube-transcript-api. Returns None if unavailable."""
    video_id = extract_youtube_id(url)
    if not video_id:
        return None

    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return None

    segments = None
    try:
        # Support youtube-transcript-api >= 1.0 instance API and 0.6.x classmethod API
        if hasattr(YouTubeTranscriptApi, "get_transcript"):
            segments = YouTubeTranscriptApi.get_transcript(video_id, languages=["en", "en-US", "en-GB"])
        else:
            api = YouTubeTranscriptApi()
            fetched = api.fetch(video_id, languages=["en", "en-US", "en-GB"])
            segments = [{"start": s.start, "text": s.text} for s in fetched]
    except Exception:
        # Try any available language if English wasn't found
        try:
            if hasattr(YouTubeTranscriptApi, "list_transcripts"):
                tlist = YouTubeTranscriptApi.list_transcripts(video_id)
                first = next(iter(tlist))
                segments = first.fetch()
            else:
                api = YouTubeTranscriptApi()
                tlist = api.list(video_id)
                first = next(iter(tlist))
                fetched = first.fetch()
                segments = [{"start": s.start, "text": s.text} for s in fetched]
        except Exception:
            return None

    if not segments:
        return None

    lines = []
    for seg in segments:
        start = seg.get("start", 0.0) if isinstance(seg, dict) else getattr(seg, "start", 0.0)
        text = seg.get("text", "") if isinstance(seg, dict) else getattr(seg, "text", "")
        clean = " ".join(str(text).split())
        if clean:
            lines.append(f"[{format_timestamp(float(start))}] {clean}")
    return "\n".join(lines) if lines else None


def _raise_friendly_ytdlp_error(stderr: str, url: str) -> None:
    lower = stderr.lower()
    auth_markers = (
        "login required",
        "log in",
        "cookies",
        "sign in",
        "private",
        "rate-limit",
        "requested content is not available",
    )
    if is_instagram_url(url) and any(m in lower for m in auth_markers):
        raise AuthRequiredError(
            "Instagram asked for a login to download this video.\n\n"
            "How to fix:\n"
            "1. Make sure you are logged into Instagram in Chrome, Edge, or Firefox.\n"
            "2. Select that browser in the 'Cookies' dropdown (or pass --cookies chrome).\n"
            "3. Try again.\n\n"
            f"Details: {stderr.strip()[:300]}"
        )
    if any(m in lower for m in ("sign in to confirm", "cookies-from-browser", "login required")):
        raise AuthRequiredError(
            "This site requires you to be signed in.\n"
            "Choose your browser in the 'Cookies' dropdown (Chrome/Edge/Firefox) and retry.\n\n"
            f"Details: {stderr.strip()[:300]}"
        )
    raise RuntimeError(f"yt-dlp failed:\n{stderr.strip()[:500]}")


def download_audio_from_url(
    url: str,
    cookies_browser: str | None = None,
    progress_cb: ProgressCallback | None = None,
) -> Path:
    """Download ONLY audio from URL via yt-dlp and return path to temp wav file."""
    ensure_dirs()
    ok, msg = check_ffmpeg()
    if not ok:
        raise RuntimeError(msg)

    stamp = int(time.time() * 1000)
    out_template = str(TEMP_DIR / f"audio_{stamp}.%(ext)s")
    target_wav = TEMP_DIR / f"audio_{stamp}.wav"

    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-x",
        "--audio-format",
        "wav",
        "--postprocessor-args",
        "ffmpeg:-ar 16000 -ac 1",
        "--newline",
        "-o",
        out_template,
        url,
    ]
    if cookies_browser and cookies_browser.lower() != "none":
        cmd[1:1] = ["--cookies-from-browser", cookies_browser.lower()]

    if progress_cb:
        progress_cb("Downloading audio...", 10)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output_lines: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        output_lines.append(line)
        m = re.search(r"(\d+(?:\.\d+)?)%", line)
        if m and progress_cb:
            pct = min(95, max(5, int(float(m.group(1)))))
            progress_cb(f"Downloading audio {pct}%...", pct)
    proc.wait()

    if proc.returncode != 0:
        _raise_friendly_ytdlp_error("".join(output_lines), url)

    if target_wav.exists():
        return target_wav
    # Fallback search if extension differed
    matches = list(TEMP_DIR.glob(f"audio_{stamp}.*"))
    if matches:
        return matches[0]
    raise RuntimeError("Audio download completed, but no output file was found.")


def download_video_for_visual(
    url: str,
    cookies_browser: str | None = None,
    progress_cb: ProgressCallback | None = None,
) -> Path:
    """Download a compact MP4 video from URL for Visual Mode frame extraction."""
    ensure_dirs()
    stamp = int(time.time() * 1000)
    out_template = str(TEMP_DIR / f"video_{stamp}.%(ext)s")
    target_mp4 = TEMP_DIR / f"video_{stamp}.mp4"

    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-f",
        "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b[height<=720]/b",
        "--merge-output-format",
        "mp4",
        "--newline",
        "-o",
        out_template,
        url,
    ]
    if cookies_browser and cookies_browser.lower() != "none":
        cmd[1:1] = ["--cookies-from-browser", cookies_browser.lower()]

    if progress_cb:
        progress_cb("Downloading video for visual mode...", 10)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output_lines: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        output_lines.append(line)
        m = re.search(r"(\d+(?:\.\d+)?)%", line)
        if m and progress_cb:
            pct = min(95, max(5, int(float(m.group(1)))))
            progress_cb(f"Downloading video {pct}%...", pct)
    proc.wait()

    if proc.returncode != 0:
        _raise_friendly_ytdlp_error("".join(output_lines), url)

    if target_mp4.exists():
        return target_mp4
    matches = list(TEMP_DIR.glob(f"video_{stamp}.*"))
    if matches:
        return matches[0]
    raise RuntimeError("Video download completed, but no output file was found.")


def extract_audio_from_file(
    media_path: Path,
    progress_cb: ProgressCallback | None = None,
) -> Path:
    """Extract 16kHz mono WAV audio from a local video or audio file via FFmpeg."""
    ensure_dirs()
    ok, msg = check_ffmpeg()
    if not ok:
        raise RuntimeError(msg)

    if not media_path.exists():
        raise FileNotFoundError(f"File not found: {media_path}")
    if media_path.suffix.lower() not in SUPPORTED_MEDIA_EXTS:
        raise ValueError(f"Unsupported file type: {media_path.suffix}")

    if progress_cb:
        progress_cb("Extracting audio with FFmpeg...", 20)

    out_wav = TEMP_DIR / f"local_{int(time.time() * 1000)}.wav"
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(media_path),
        "-vn",
        "-ar",
        "16000",
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(out_wav),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if res.returncode != 0:
        # Some silent screen recordings have no audio stream at all
        if "does not contain any stream" in res.stderr.lower() or "output file does not contain any stream" in res.stderr.lower():
            if out_wav.exists():
                out_wav.unlink(missing_ok=True)
            return Path("")  # Signal no audio stream
        raise RuntimeError(f"FFmpeg audio extraction failed:\n{res.stderr.strip()[:500]}")

    return out_wav


def _load_whisper_model():
    """Load faster-whisper model, trying GPU first and falling back to CPU."""
    from faster_whisper import WhisperModel

    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            try:
                return WhisperModel("base", device="cuda", compute_type="int8_float16")
            except Exception:
                pass
    except Exception:
        pass
    return WhisperModel("base", device="cpu", compute_type="int8")


def transcribe_audio_file(
    audio_path: Path,
    progress_cb: ProgressCallback | None = None,
    delete_after: bool = True,
) -> str:
    """Transcribe an audio file using faster-whisper and optionally delete the temp file."""
    if not str(audio_path) or not audio_path.exists():
        return ""

    try:
        if progress_cb:
            progress_cb("Loading Whisper speech model...", 25)
        model = _load_whisper_model()

        if progress_cb:
            progress_cb("Transcribing 0%...", 30)

        segments, info = model.transcribe(str(audio_path), beam_size=5, vad_filter=True)
        duration = getattr(info, "duration", 0.0) or 0.0

        lines: list[str] = []
        for seg in segments:
            text = seg.text.strip()
            if text:
                lines.append(f"[{format_timestamp(seg.start)}] {text}")
            if duration > 0 and progress_cb:
                pct = min(99, max(1, int((seg.end / duration) * 100)))
                progress_cb(f"Transcribing {pct}%...", 30 + int(pct * 0.65))

        if progress_cb:
            progress_cb("Transcription complete.", 100)
        return "\n".join(lines)
    finally:
        if delete_after and audio_path.exists():
            try:
                os.remove(audio_path)
            except OSError:
                pass


def get_transcript(
    source: str,
    cookies_browser: str | None = None,
    progress_cb: ProgressCallback | None = None,
) -> tuple[str, str]:
    """
    Get transcript text for a URL or local file.
    Returns (transcript_text, title).
    """
    source = source.strip()
    title = get_media_title(source, cookies_browser=cookies_browser)

    if is_url(source):
        if is_youtube_url(source):
            if progress_cb:
                progress_cb("Checking YouTube captions...", 15)
            captions = fetch_youtube_captions(source)
            if captions:
                if progress_cb:
                    progress_cb("YouTube captions loaded.", 100)
                return captions, title

        audio_path = download_audio_from_url(source, cookies_browser=cookies_browser, progress_cb=progress_cb)
        transcript = transcribe_audio_file(audio_path, progress_cb=progress_cb, delete_after=True)
        return transcript, title

    local_path = Path(source)
    if local_path.suffix.lower() in SUPPORTED_AUDIO_EXTS and local_path.suffix.lower() == ".wav":
        # Still extract/normalize to temp 16kHz wav so original is never deleted
        pass
    audio_path = extract_audio_from_file(local_path, progress_cb=progress_cb)
    if not str(audio_path):
        return "", title
    transcript = transcribe_audio_file(audio_path, progress_cb=progress_cb, delete_after=True)
    return transcript, title
