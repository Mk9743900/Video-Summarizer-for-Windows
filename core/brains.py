"""Three Brains: Local (Ollama), Gemini (API), and Claude (claude -p CLI)."""

from __future__ import annotations

import base64
import json
import os
import subprocess
from pathlib import Path
from typing import Callable

import requests

from core.config import (
    DEFAULT_LOCAL_TEXT_MODEL,
    GEMINI_INLINE_VIDEO_MAX_BYTES,
    GEMINI_MODEL,
    LOCAL_VISION_CANDIDATES,
    MODEL_SIZE_HINTS,
    OLLAMA_BASE_URL,
)

ProgressCallback = Callable[[str, int | None], None]


class ModelMissingError(RuntimeError):
    """Raised when a required Ollama model is not installed locally."""

    def __init__(self, model_name: str, size_hint: str, purpose: str = "text"):
        self.model_name = model_name
        self.size_hint = size_hint
        self.purpose = purpose
        super().__init__(
            f"Ollama model '{model_name}' ({size_hint}) is not installed for {purpose}."
        )


SYSTEM_SUMMARY_RULES = """You are Video Summarizer, an assistant that saves the user from watching full videos (especially clickbait or sales pitches).
Always structure your answer using these exact Markdown sections:

### 3-Line Summary
(Write exactly 3 concise lines summarizing what the video is actually about.)

### Key Points
- (Bullet points of the concrete takeaways, facts, or claims)

### Verdict
**Worth watching** or **Skip it** — (1-2 sentences explaining why.)

### Sales Pitch Check
(State clearly whether the video is mainly selling something—a course, product, software, or affiliate links—and estimate how much is real useful content vs filler/pitch.)
"""

VISUAL_GUIDE_RULE = """
### Step-by-Step Guide
(Because visual/tutorial content is included, provide a clear chronological step-by-step guide with timestamps like `0:45 - opens Settings`, `1:20 - turns on X`.)
"""


def _chunk_text(text: str, max_chars: int = 5500, overlap: int = 300) -> list[str]:
    """Split long text into overlapping chunks along line boundaries."""
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []

    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(n, start + max_chars)
        if end < n:
            nl = text.rfind("\n", start, end)
            if nl > start + max_chars // 2:
                end = nl + 1
        chunks.append(text[start:end].strip())
        if end >= n:
            break
        start = max(start + 1, end - overlap)
    return chunks


def format_ocr_context(frames: list[dict]) -> str:
    """Format frame timestamps, OCR text, and optional vision descriptions."""
    if not frames:
        return ""
    parts: list[str] = []
    for f in frames:
        ts = f.get("timestamp_str", "0:00")
        ocr = (f.get("ocr_text") or "").strip()
        vdesc = (f.get("vision_desc") or "").strip()
        if not ocr and not vdesc:
            continue
        block = [f"[{ts}]"]
        if vdesc:
            block.append(f"Visual: {vdesc}")
        if ocr:
            block.append(f"On-screen text: {ocr}")
        parts.append("\n".join(block))
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Ollama (Local Brain)
# ---------------------------------------------------------------------------

def list_ollama_models() -> list[str]:
    """Return list of installed Ollama model names, or raise ConnectionError."""
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        resp.raise_for_status()
        data = resp.json()
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    except requests.RequestException as exc:
        raise ConnectionError(
            f"Could not connect to Ollama at {OLLAMA_BASE_URL}.\n"
            "Make sure Ollama is running on your PC."
        ) from exc


def _model_is_installed(target: str, installed: list[str]) -> str | None:
    """Match exact name or base tag (e.g. 'moondream' -> 'moondream:latest')."""
    target_l = target.lower()
    for m in installed:
        if m.lower() == target_l:
            return m
    if ":" not in target_l:
        for m in installed:
            if m.lower().startswith(target_l + ":"):
                return m
    return None


def pull_ollama_model(model_name: str, progress_cb: ProgressCallback | None = None) -> None:
    """Pull an Ollama model with streaming progress."""
    with requests.post(
        f"{OLLAMA_BASE_URL}/api/pull",
        json={"name": model_name, "stream": True},
        stream=True,
        timeout=600,
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line:
                continue
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                continue
            status = evt.get("status", "Downloading model...")
            total = evt.get("total") or 0
            completed = evt.get("completed") or 0
            pct = int((completed / total) * 100) if total > 0 else None
            if progress_cb:
                progress_cb(f"Ollama ({model_name}): {status}", pct)


def _ollama_generate(
    model: str,
    prompt: str,
    images_b64: list[str] | None = None,
    force_cpu: bool = False,
) -> str:
    """Call Ollama /api/generate with keep_alive=0 so VRAM is freed immediately."""
    payload: dict = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": 0,  # Unload model right after response to protect 4GB VRAM
    }
    if images_b64:
        payload["images"] = images_b64
    if force_cpu:
        payload["options"] = {"num_gpu": 0}

    resp = requests.post(f"{OLLAMA_BASE_URL}/api/generate", json=payload, timeout=300)
    if resp.status_code >= 400:
        err_text = resp.text.lower()
        if not force_cpu and any(
            k in err_text for k in ("out of memory", "cuda", "vram", "allocate", "cublas")
        ):
            return _ollama_generate(model, prompt, images_b64=images_b64, force_cpu=True)
        raise RuntimeError(f"Ollama error ({resp.status_code}): {resp.text[:400]}")

    data = resp.json()
    return (data.get("response") or "").strip()


def _pick_local_vision_model(installed: list[str]) -> str:
    for cand in LOCAL_VISION_CANDIDATES:
        found = _model_is_installed(cand, installed)
        if found:
            return found
    default_vis = LOCAL_VISION_CANDIDATES[0]
    raise ModelMissingError(
        default_vis,
        MODEL_SIZE_HINTS.get(default_vis, "~3.2 GB"),
        purpose="Visual Mode (describing video frames)",
    )


def summarize_local(
    title: str,
    transcript: str,
    frames: list[dict] | None = None,
    visual_mode: bool = False,
    text_model: str = DEFAULT_LOCAL_TEXT_MODEL,
    progress_cb: ProgressCallback | None = None,
) -> str:
    """Summarize using local Ollama models (one loaded at a time, unloaded after use)."""
    installed = list_ollama_models()
    resolved_text = _model_is_installed(text_model, installed)
    if not resolved_text:
        raise ModelMissingError(
            text_model,
            MODEL_SIZE_HINTS.get(text_model, "~2.0 GB"),
            purpose="local text summarization",
        )

    # Step 1: If visual mode, describe key frames with a small local vision model first
    if visual_mode and frames:
        vision_model = _pick_local_vision_model(installed)
        # Cap vision-described frames to 10 for speed on 4GB GPU
        sample_frames = frames[:10]
        total = len(sample_frames)
        for idx, frame in enumerate(sample_frames, start=1):
            if progress_cb:
                pct = 20 + int((idx / total) * 45)
                progress_cb(f"Local vision ({vision_model}) frame {idx}/{total}...", pct)
            try:
                img_bytes = Path(frame["image_path"]).read_bytes()
                b64 = base64.b64encode(img_bytes).decode("ascii")
                vprompt = (
                    "Describe what is happening on screen in 1-2 short sentences "
                    "for a step-by-step tutorial guide."
                )
                frame["vision_desc"] = _ollama_generate(vision_model, vprompt, images_b64=[b64])
            except Exception as exc:
                frame["vision_desc"] = f"(vision skipped: {exc})"

    # Step 2: Build combined context and chunk if long
    ocr_context = format_ocr_context(frames or [])
    combined = ""
    if transcript.strip():
        combined += f"TRANSCRIPT:\n{transcript.strip()}\n\n"
    if ocr_context.strip():
        combined += f"ON-SCREEN VISUALS & OCR:\n{ocr_context.strip()}\n"

    if not combined.strip():
        raise ValueError("No transcript or visual content found to summarize.")

    chunks = _chunk_text(combined, max_chars=5500, overlap=250)
    if len(chunks) > 1:
        partials: list[str] = []
        for idx, ch in enumerate(chunks, start=1):
            if progress_cb:
                pct = 65 + int((idx / len(chunks)) * 20)
                progress_cb(f"Summarizing chunk {idx}/{len(chunks)} locally...", pct)
            cprompt = (
                f"Video title: {title}\n"
                f"Summarize this part ({idx}/{len(chunks)}) concisely, keeping timestamps, "
                "concrete facts, and any sales pitches or product promotions:\n\n"
                f"{ch}"
            )
            partials.append(_ollama_generate(resolved_text, cprompt))
        source_for_final = "\n\n".join(partials)
    else:
        source_for_final = combined

    if progress_cb:
        progress_cb(f"Writing final summary ({resolved_text})...", 90)

    rules = SYSTEM_SUMMARY_RULES + (VISUAL_GUIDE_RULE if (visual_mode or ocr_context) else "")
    final_prompt = (
        f"{rules}\n\n"
        f"Video Title: {title}\n\n"
        f"Content:\n{source_for_final}"
    )
    answer = _ollama_generate(resolved_text, final_prompt)
    header = (
        f"**Brain:** Local (`{resolved_text}`)  \n"
        "> *Note: Local mode is slower and less accurate than cloud.*\n\n"
    )
    return header + answer


# ---------------------------------------------------------------------------
# Gemini Brain
# ---------------------------------------------------------------------------

def _get_gemini_client():
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY environment variable is not set.\n"
            "Set it in PowerShell with:\n"
            '  $env:GEMINI_API_KEY = "your-key-here"\n'
            "(Never store your API key inside project files.)"
        )
    from google import genai
    return genai.Client(api_key=api_key)


def summarize_gemini(
    title: str,
    transcript: str,
    frames: list[dict] | None = None,
    visual_mode: bool = False,
    local_video_path: Path | None = None,
    progress_cb: ProgressCallback | None = None,
) -> str:
    """Summarize using Gemini API (GEMINI_API_KEY env var only)."""
    from google.genai import types

    client = _get_gemini_client()
    ocr_context = format_ocr_context(frames or [])
    rules = SYSTEM_SUMMARY_RULES + (VISUAL_GUIDE_RULE if (visual_mode or ocr_context) else "")

    contents: list = []

    # Visual mode: send video directly if local and within inline size limit
    sent_direct_video = False
    if visual_mode and local_video_path and local_video_path.exists():
        size_bytes = local_video_path.stat().st_size
        if size_bytes <= GEMINI_INLINE_VIDEO_MAX_BYTES:
            if progress_cb:
                progress_cb("Sending video directly to Gemini...", 60)
            mime = "video/mp4" if local_video_path.suffix.lower() == ".mp4" else "video/webm"
            contents.append(
                types.Part.from_bytes(data=local_video_path.read_bytes(), mime_type=mime)
            )
            sent_direct_video = True

    if not sent_direct_video and visual_mode and frames:
        if progress_cb:
            progress_cb("Sending key frames + OCR text to Gemini...", 60)
        for f in frames[:16]:
            p = Path(f["image_path"])
            if p.exists():
                contents.append(f"Frame at {f['timestamp_str']}:")
                contents.append(types.Part.from_bytes(data=p.read_bytes(), mime_type="image/jpeg"))

    # Chunk transcript if extremely long
    text_body = transcript.strip()
    if len(text_body) > 28000:
        chunks = _chunk_text(text_body, max_chars=24000, overlap=500)
        partials: list[str] = []
        for idx, ch in enumerate(chunks, start=1):
            if progress_cb:
                progress_cb(f"Gemini summarizing chunk {idx}/{len(chunks)}...", 50 + idx * 10)
            r = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=f"Video title: {title}\nSummarize chunk {idx}/{len(chunks)} preserving timestamps, key facts, and sales pitches:\n\n{ch}",
            )
            partials.append(r.text or "")
        text_body = "\n\n".join(partials)

    prompt_text = f"{rules}\n\nVideo Title: {title}\n\n"
    if text_body:
        prompt_text += f"Transcript:\n{text_body}\n\n"
    if ocr_context:
        prompt_text += f"On-screen OCR text:\n{ocr_context}\n"

    contents.append(prompt_text)

    if progress_cb:
        progress_cb("Waiting for Gemini response...", 85)
    resp = client.models.generate_content(model=GEMINI_MODEL, contents=contents)
    answer = (resp.text or "").strip()

    warn = (
        "\n> *Note: Visual mode uses more tokens.*\n"
        if visual_mode
        else ""
    )
    header = f"**Brain:** Gemini (`{GEMINI_MODEL}`){warn}\n\n"
    return header + answer


# ---------------------------------------------------------------------------
# Claude Brain (claude -p CLI)
# ---------------------------------------------------------------------------

def _run_claude_cli(prompt: str) -> str:
    try:
        res = subprocess.run(
            ["claude", "-p"],
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "Claude Code CLI ('claude') was not found on your PATH.\n"
            "Install or sign in to Claude Code CLI first."
        ) from exc

    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip()
        raise RuntimeError(f"claude -p failed (exit {res.returncode}):\n{err[:500]}")
    return res.stdout.strip()


def summarize_claude(
    title: str,
    transcript: str,
    frames: list[dict] | None = None,
    visual_mode: bool = False,
    progress_cb: ProgressCallback | None = None,
) -> str:
    """Summarize using Claude Code CLI (`claude -p`)."""
    ocr_context = format_ocr_context(frames or [])
    rules = SYSTEM_SUMMARY_RULES + (VISUAL_GUIDE_RULE if (visual_mode or ocr_context) else "")

    text_body = transcript.strip()
    if len(text_body) > 28000:
        chunks = _chunk_text(text_body, max_chars=24000, overlap=500)
        partials: list[str] = []
        for idx, ch in enumerate(chunks, start=1):
            if progress_cb:
                progress_cb(f"Claude summarizing chunk {idx}/{len(chunks)}...", 50 + idx * 10)
            partials.append(
                _run_claude_cli(
                    f"Video title: {title}\nSummarize chunk {idx}/{len(chunks)} preserving timestamps, key facts, and sales pitches:\n\n{ch}"
                )
            )
        text_body = "\n\n".join(partials)

    frame_paths_note = ""
    if visual_mode and frames:
        lines = [f"- {f['timestamp_str']}: {f['image_path']}" for f in frames[:16]]
        frame_paths_note = "Key frame image files:\n" + "\n".join(lines) + "\n\n"

    prompt = f"{rules}\n\nVideo Title: {title}\n\n"
    if text_body:
        prompt += f"Transcript:\n{text_body}\n\n"
    if frame_paths_note:
        prompt += frame_paths_note
    if ocr_context:
        prompt += f"On-screen OCR text:\n{ocr_context}\n"

    if progress_cb:
        progress_cb("Waiting for Claude CLI response...", 85)
    answer = _run_claude_cli(prompt)
    warn = "\n> *Note: Visual mode uses more tokens.*\n" if visual_mode else ""
    header = f"**Brain:** Claude (`claude -p`){warn}\n\n"
    return header + answer


# ---------------------------------------------------------------------------
# Unified Dispatch & Follow-up Q&A
# ---------------------------------------------------------------------------

def run_brain_summary(
    brain: str,
    title: str,
    transcript: str,
    frames: list[dict] | None = None,
    visual_mode: bool = False,
    local_video_path: Path | None = None,
    local_text_model: str = DEFAULT_LOCAL_TEXT_MODEL,
    progress_cb: ProgressCallback | None = None,
) -> str:
    """Dispatch summarization to 'local', 'gemini', or 'claude'."""
    b = brain.strip().lower()
    if b == "local":
        return summarize_local(
            title=title,
            transcript=transcript,
            frames=frames,
            visual_mode=visual_mode,
            text_model=local_text_model,
            progress_cb=progress_cb,
        )
    if b == "gemini":
        return summarize_gemini(
            title=title,
            transcript=transcript,
            frames=frames,
            visual_mode=visual_mode,
            local_video_path=local_video_path,
            progress_cb=progress_cb,
        )
    if b == "claude":
        return summarize_claude(
            title=title,
            transcript=transcript,
            frames=frames,
            visual_mode=visual_mode,
            progress_cb=progress_cb,
        )
    raise ValueError(f"Unknown brain: {brain}")


def ask_followup(
    brain: str,
    title: str,
    transcript: str,
    ocr_text: str,
    summary: str,
    history: list[dict],
    question: str,
    local_text_model: str = DEFAULT_LOCAL_TEXT_MODEL,
) -> str:
    """Answer a follow-up question about the same video using the same brain."""
    b = brain.strip().lower()
    history_str = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in history[-6:])
    context_snip = transcript[:12000] if transcript else ""
    ocr_snip = ocr_text[:6000] if ocr_text else ""

    prompt = (
        f"You are answering a follow-up question about the video '{title}'.\n"
        "Use only the video content below. Be concise and helpful.\n\n"
        f"Summary:\n{summary[:4000]}\n\n"
        f"Transcript excerpt:\n{context_snip}\n\n"
        f"On-screen OCR excerpt:\n{ocr_snip}\n\n"
        f"Previous Q&A:\n{history_str}\n\n"
        f"User question: {question}"
    )

    if b == "local":
        installed = list_ollama_models()
        resolved = _model_is_installed(local_text_model, installed)
        if not resolved:
            raise ModelMissingError(
                local_text_model,
                MODEL_SIZE_HINTS.get(local_text_model, "~2.0 GB"),
                purpose="follow-up Q&A",
            )
        return _ollama_generate(resolved, prompt)
    if b == "gemini":
        client = _get_gemini_client()
        resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
        return (resp.text or "").strip()
    if b == "claude":
        return _run_claude_cli(prompt)
    raise ValueError(f"Unknown brain: {brain}")
