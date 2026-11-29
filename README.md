# Video Summarizer

A simple dark-theme Windows app (and CLI) that turns any video link (YouTube, Instagram, etc.) or local video/audio file into text and summarizes it using **Local AI (Ollama)**, **Gemini**, or **Claude** — so you don't have to sit through long sales pitches or tutorials.

---

## Features
- **Flexible Input**: Paste a link, click **Open video file**, or drag-and-drop `.mp4, .mkv, .mov, .avi, .webm, .mp3, .m4a, .wav`.
- **Optional Explorer Right-Click**: Add or remove `"Summarize video"` in Windows File Explorer's right-click menu from the app's top bar.
- **Smart Speech Extraction**:
  - **YouTube**: Grabs existing captions first (fast & free).
  - **Other sites / no captions**: Downloads audio only with `yt-dlp` (with optional browser cookies for Instagram logins) and transcribes locally with `faster-whisper` (GPU if available, else CPU), then deletes the temp audio.
  - **Local files**: Extracts audio via FFmpeg and transcribes locally.
- **Visual Mode** (for silent videos, slides, and screen-recorded tutorials):
  - Automatically activates when there is little or no speech (or click **Visual mode** anytime).
  - Extracts downscaled key frames on scene changes with FFmpeg + reads on-screen text with **EasyOCR**.
  - Produces a step-by-step guide with timestamps (`0:45 - opens Settings`).
- **Three Brains**:
  - **Local (free, default)**: Uses Ollama at `http://localhost:11434` (`llama3.2:3b` or `qwen2.5:3b`; vision models `qwen2.5vl:3b` / `gemma3:4b` / `moondream`). Loads one model at a time, unloads immediately after use (`keep_alive: 0`) to share your 4GB RTX 3050 safely with Jarvis, and falls back to CPU if out of memory.
  - **Gemini**: Reads `GEMINI_API_KEY` from your environment variable (never stored in files).
  - **Claude**: Runs `claude -p` (Claude Code CLI).
- **Follow-up Q&A & Library**: Ask follow-up questions about the same video, and reopen past summaries anytime from the **Library** tab (`library/` folder).

---

## Setup

1. **Install FFmpeg** (if not already installed):
   ```powershell
   winget install Gyan.FFmpeg
   ```
2. **Create the isolated virtual environment** (already set up if you ran setup):
   ```powershell
   python -m venv venv
   .\venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. *(Optional)* **Set Gemini API key** (in PowerShell, only if using Gemini):
   ```powershell
   $env:GEMINI_API_KEY = "your-gemini-api-key"
   ```
4. **Launch the app**: Double-click `start_summarizer.bat` (or run `.\venv\Scripts\python.exe app.py`).

---

## Command-Line Usage (and Jarvis Integration)

```powershell
.\venv\Scripts\python.exe summarize.py "<link or file path>" --brain local|gemini|claude [--visual] [--cookies chrome|edge|firefox]
```

See [docs/JARVIS_HOOK.md](docs/JARVIS_HOOK.md) for how Jarvis can call `summarize.py`.
