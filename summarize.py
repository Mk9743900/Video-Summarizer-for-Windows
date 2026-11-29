"""Command-line Video Summarizer (for manual use and Jarvis integration).

Usage:
    python summarize.py <link or file path> --brain local|gemini|claude [--visual]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.brains import ModelMissingError, format_ocr_context, pull_ollama_model, run_brain_summary
from core.config import (
    DEFAULT_LOCAL_TEXT_MODEL,
    MIN_SPEECH_CHARS_FOR_AUTO_VISUAL,
    SUPPORTED_AUDIO_EXTS,
    check_ffmpeg,
)
from core.library import save_library_entry
from core.media import (
    AuthRequiredError,
    download_video_for_visual,
    get_transcript,
    is_url,
)
from core.visual import cleanup_frame_session, extract_key_frames, run_ocr_on_frames


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize a video URL or local media file.")
    parser.add_argument("source", help="YouTube/Instagram/video URL or path to a local video/audio file.")
    parser.add_argument(
        "--brain",
        choices=["local", "gemini", "claude"],
        default="local",
        help="Which AI brain to use (default: local).",
    )
    parser.add_argument(
        "--visual",
        action="store_true",
        help="Force Visual Mode (extract key frames + OCR text).",
    )
    parser.add_argument(
        "--cookies",
        default="None",
        help="Browser name for cookies if site requires login (e.g. chrome, edge, firefox).",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_LOCAL_TEXT_MODEL,
        help=f"Ollama text model for local brain (default: {DEFAULT_LOCAL_TEXT_MODEL}).",
    )
    args = parser.parse_args()

    ok, msg = check_ffmpeg()
    if not ok:
        print(f"Error: {msg}", file=sys.stderr)
        return 1

    def progress(status: str, pct: int | None = None):
        if pct is not None and pct >= 0:
            print(f"[{pct:3d}%] {status}", file=sys.stderr)
        else:
            print(f"[...] {status}", file=sys.stderr)

    frames: list[dict] = []
    try:
        transcript, title = get_transcript(args.source, cookies_browser=args.cookies, progress_cb=progress)
        visual_mode = args.visual or (len(transcript.strip()) < MIN_SPEECH_CHARS_FOR_AUTO_VISUAL)

        if visual_mode:
            is_audio_only = (not is_url(args.source)) and (Path(args.source).suffix.lower() in SUPPORTED_AUDIO_EXTS)
            if not is_audio_only:
                if not args.visual:
                    progress("Little/no speech found — switching to Visual mode...", 30)
                video_path = (
                    download_video_for_visual(args.source, cookies_browser=args.cookies, progress_cb=progress)
                    if is_url(args.source)
                    else Path(args.source)
                )
                frames = extract_key_frames(video_path, progress_cb=progress)
                frames = run_ocr_on_frames(frames, progress_cb=progress)
                if is_url(args.source) and video_path.exists():
                    video_path.unlink(missing_ok=True)

        local_video_path = None
        if not is_url(args.source) and Path(args.source).exists():
            p = Path(args.source)
            if p.suffix.lower() not in SUPPORTED_AUDIO_EXTS:
                local_video_path = p

        while True:
            try:
                summary = run_brain_summary(
                    brain=args.brain,
                    title=title,
                    transcript=transcript,
                    frames=frames,
                    visual_mode=visual_mode,
                    local_video_path=local_video_path,
                    local_text_model=args.model,
                    progress_cb=progress,
                )
                break
            except ModelMissingError as mme:
                if sys.stdin.isatty():
                    ans = input(
                        f"\nModel '{mme.model_name}' ({mme.size_hint}) is missing. "
                        f"Download it now for {mme.purpose}? [y/N]: "
                    ).strip().lower()
                    if ans in ("y", "yes"):
                        pull_ollama_model(mme.model_name, progress_cb=progress)
                        continue
                print(
                    f"Error: {mme}\nRun: ollama pull {mme.model_name}",
                    file=sys.stderr,
                )
                return 2

        ocr_text = format_ocr_context(frames)
        entry_dir = save_library_entry(
            title=title,
            source=args.source,
            brain=args.brain,
            visual_mode=visual_mode,
            transcript=transcript,
            ocr_text=ocr_text,
            summary=summary,
            frames=frames,
        )

        print(summary)
        print(f"\n[Saved to library: {entry_dir}]", file=sys.stderr)
        return 0

    except AuthRequiredError as exc:
        print(f"Login required:\n{exc}", file=sys.stderr)
        return 3
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        cleanup_frame_session(frames)


if __name__ == "__main__":
    raise SystemExit(main())
