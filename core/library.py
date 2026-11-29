"""Persistent local library for saving and reopening video summaries."""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from core.config import LIBRARY_DIR, ensure_dirs


def _slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", text.strip()).strip("-_")
    return (slug[:max_len] or "video").lower()


def save_library_entry(
    title: str,
    source: str,
    brain: str,
    visual_mode: bool,
    transcript: str,
    ocr_text: str,
    summary: str,
    frames: list[dict] | None = None,
    chat_history: list[dict] | None = None,
    max_saved_frames: int = 8,
) -> Path:
    """Save a video result into library/<timestamp>_<slug>/ and return the folder path."""
    ensure_dirs()
    now = datetime.now()
    folder_name = f"{now.strftime('%Y%m%d_%H%M%S')}_{_slugify(title)}"
    entry_dir = LIBRARY_DIR / folder_name
    entry_dir.mkdir(parents=True, exist_ok=True)

    saved_frames: list[dict] = []
    if frames:
        frames_dir = entry_dir / "frames"
        frames_dir.mkdir(exist_ok=True)
        # Keep evenly spaced subset (up to max_saved_frames) so library stays lightweight
        step = max(1, len(frames) // max_saved_frames) if len(frames) > max_saved_frames else 1
        selected = frames[::step][:max_saved_frames]
        for idx, f in enumerate(selected):
            src = Path(f.get("image_path", ""))
            rel_img = ""
            if src.exists():
                dest = frames_dir / f"frame_{idx:03d}{src.suffix or '.jpg'}"
                shutil.copy2(src, dest)
                rel_img = str(dest)
            saved_frames.append(
                {
                    "timestamp": f.get("timestamp", 0.0),
                    "timestamp_str": f.get("timestamp_str", "0:00"),
                    "image_path": rel_img,
                    "ocr_text": f.get("ocr_text", ""),
                    "vision_desc": f.get("vision_desc", ""),
                }
            )

    meta = {
        "title": title,
        "source": source,
        "date": now.isoformat(timespec="seconds"),
        "brain": brain,
        "visual_mode": visual_mode,
        "transcript": transcript,
        "ocr_text": ocr_text,
        "summary": summary,
        "frames": saved_frames,
        "chat_history": chat_history or [],
    }
    (entry_dir / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return entry_dir


def update_library_chat(entry_dir: Path, chat_history: list[dict]) -> None:
    """Update follow-up Q&A history in an existing library entry."""
    meta_path = entry_dir / "metadata.json"
    if not meta_path.exists():
        return
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["chat_history"] = chat_history
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def list_library_entries() -> list[dict]:
    """Return saved library entries sorted newest-first."""
    ensure_dirs()
    entries: list[dict] = []
    for sub in sorted(LIBRARY_DIR.iterdir(), reverse=True):
        if not sub.is_dir():
            continue
        meta_path = sub / "metadata.json"
        if not meta_path.exists():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["_dir"] = str(sub)
            entries.append(meta)
        except Exception:
            continue
    return entries


def load_library_entry(entry_dir: str | Path) -> dict:
    """Load a single library entry's metadata."""
    p = Path(entry_dir) / "metadata.json"
    meta = json.loads(p.read_text(encoding="utf-8"))
    meta["_dir"] = str(entry_dir)
    return meta
