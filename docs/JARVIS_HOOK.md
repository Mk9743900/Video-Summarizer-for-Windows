# Jarvis Hook Guide (`summarize.py`)

This document explains how your **Jarvis** assistant can call **Video Summarizer** using its own isolated Python virtual environment, without touching Jarvis's pinned Python packages.

---

## 1. Command to Run

Always call the Python interpreter inside `VideoSummarizer\venv\Scripts\python.exe` so Video Summarizer uses its own dependencies:

```powershell
"C:\Users\israh\OneDrive\Documents\Anti-Video_scraper\VideoSummarizer\venv\Scripts\python.exe" ^
  "C:\Users\israh\OneDrive\Documents\Anti-Video_scraper\VideoSummarizer\summarize.py" ^
  "<URL_OR_FILE_PATH>" --brain local
```

### Flags
| Flag | Values | Default | Notes |
|------|--------|---------|-------|
| `source` | URL or local file path | *(required)* | YouTube, Instagram, or `.mp4/.mkv/.mov/.avi/.webm/.mp3/.m4a/.wav` |
| `--brain` | `local`, `gemini`, `claude` | `local` | `local` uses Ollama (`llama3.2:3b`), unloads VRAM after each call (`keep_alive: 0`) |
| `--visual` | *(flag)* | `False` | Forces frame extraction + EasyOCR (also turns on automatically if little/no speech) |
| `--cookies` | `none`, `chrome`, `edge`, `firefox` | `none` | Needed if Instagram asks for login |
| `--model` | `llama3.2:3b`, `qwen2.5:3b` | `llama3.2:3b` | Ollama text model for `--brain local` |

---

## 2. Output & Exit Codes

- **Stdout**: The formatted Markdown summary (Brain header, 3-line summary, key points, verdict, sales pitch check, and step-by-step guide if tutorial/visual).
- **Stderr**: Progress lines (`[ 40%] Transcribing...`) and the saved library path (`[Saved to library: ...]`).
- **Exit codes**:
  - `0`: Success
  - `1`: General error (missing file, missing FFmpeg, network/download error)
  - `2`: Missing Ollama model (run `ollama pull <model>` first)
  - `3`: Site requires login cookies (retry with `--cookies chrome` or `--cookies edge`)

---

## 3. Python Subprocess Example for Jarvis

```python
import subprocess

VIDEO_SUMMARIZER_PY = r"C:\Users\israh\OneDrive\Documents\Anti-Video_scraper\VideoSummarizer\venv\Scripts\python.exe"
SUMMARIZE_SCRIPT = r"C:\Users\israh\OneDrive\Documents\Anti-Video_scraper\VideoSummarizer\summarize.py"

def summarize_video_for_jarvis(source: str, brain: str = "local", visual: bool = False) -> str:
    cmd = [VIDEO_SUMMARIZER_PY, SUMMARIZE_SCRIPT, source, "--brain", brain]
    if visual:
        cmd.append("--visual")

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"Video Summarizer failed (code {result.returncode})")
    return result.stdout.strip()
```

---

## 4. GPU / VRAM Sharing Note (RTX 3050 4GB)

- Video Summarizer sends `"keep_alive": 0` on every Ollama request so the model is unloaded immediately after answering, freeing VRAM back to Jarvis.
- If VRAM is tight while Jarvis is running, Ollama calls automatically fall back to CPU (`num_gpu: 0`), and EasyOCR runs on CPU by default.
