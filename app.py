"""Video Summarizer — Dark-theme Windows desktop app (PySide6)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from core.brains import (
    ModelMissingError,
    ask_followup,
    format_ocr_context,
    pull_ollama_model,
    run_brain_summary,
)
from core.config import (
    ALT_LOCAL_TEXT_MODEL,
    DEFAULT_LOCAL_TEXT_MODEL,
    MIN_SPEECH_CHARS_FOR_AUTO_VISUAL,
    SUPPORTED_AUDIO_EXTS,
    SUPPORTED_MEDIA_EXTS,
    check_ffmpeg,
)
from core.library import (
    list_library_entries,
    load_library_entry,
    save_library_entry,
    update_library_chat,
)
from core.media import (
    AuthRequiredError,
    download_video_for_visual,
    get_media_title,
    get_transcript,
    is_url,
)
from core.visual import cleanup_frame_session, extract_key_frames, run_ocr_on_frames
from core.windows_integration import (
    install_context_menu,
    is_context_menu_installed,
    remove_context_menu,
)
from floating_widget import FloatingIcon, QuickPopup

DARK_QSS = """
QMainWindow, QWidget {
    background-color: #111318;
    color: #e5e7eb;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}
QLineEdit, QPlainTextEdit, QTextBrowser, QListWidget, QComboBox {
    background-color: #1b1f2a;
    color: #f3f4f6;
    border: 1px solid #2d3343;
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: #2563eb;
}
QLineEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #3b82f6;
}
QPushButton {
    background-color: #232836;
    color: #f3f4f6;
    border: 1px solid #343b4e;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #2d3446;
    border-color: #4b5563;
}
QPushButton:disabled {
    background-color: #171a22;
    color: #6b7280;
    border-color: #222632;
}
QPushButton#btnPrimary {
    background-color: #16a34a;
    border-color: #15803d;
    color: #ffffff;
}
QPushButton#btnPrimary:hover {
    background-color: #15803d;
}
QPushButton#btnGemini {
    background-color: #2563eb;
    border-color: #1d4ed8;
    color: #ffffff;
}
QPushButton#btnGemini:hover {
    background-color: #1d4ed8;
}
QPushButton#btnClaude {
    background-color: #7c3aed;
    border-color: #6d28d9;
    color: #ffffff;
}
QPushButton#btnClaude:hover {
    background-color: #6d28d9;
}
QFrame#dropZone {
    background-color: #171a23;
    border: 2px dashed #374151;
    border-radius: 8px;
}
QFrame#dropZone[dragActive="true"] {
    border-color: #3b82f6;
    background-color: #1e293b;
}
QTabWidget::pane {
    border: 1px solid #2d3343;
    border-radius: 6px;
    background-color: #141720;
}
QTabBar::tab {
    background-color: #1b1f2a;
    color: #9ca3af;
    padding: 8px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
}
QProgressBar {
    background-color: #1b1f2a;
    border: 1px solid #2d3343;
    border-radius: 5px;
    text-align: center;
    height: 16px;
    color: #e5e7eb;
}
QProgressBar::chunk {
    background-color: #3b82f6;
    border-radius: 4px;
}
"""


class WorkerSignals(QObject):
    progress = Signal(str, int)
    finished = Signal(object)
    error = Signal(object)


class TaskWorker(QThread):
    """Generic background thread runner so the UI stays responsive."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = WorkerSignals()

    def run(self):
        def report(msg: str, pct: int | None = None):
            self.signals.progress.emit(msg, -1 if pct is None else pct)

        try:
            result = self.fn(report)
            self.signals.finished.emit(result)
        except Exception as exc:
            self.signals.error.emit(exc)


class DropZone(QFrame):
    """Drag-and-drop target for local video/audio files."""

    fileDropped = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(58)
        layout = QHBoxLayout(self)
        self.label = QLabel("Drag & drop a video or audio file here (mp4, mkv, mov, avi, webm, mp3, m4a, wav)")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setStyleSheet("color: #9ca3af;")
        layout.addWidget(self.label)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if urls and Path(urls[0].toLocalFile()).suffix.lower() in SUPPORTED_MEDIA_EXTS:
                self.setProperty("dragActive", True)
                self.style().polish(self)
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, event):
        self.setProperty("dragActive", False)
        self.style().polish(self)

    def dropEvent(self, event: QDropEvent):
        self.setProperty("dragActive", False)
        self.style().polish(self)
        urls = event.mimeData().urls()
        if urls:
            local_file = urls[0].toLocalFile()
            if Path(local_file).suffix.lower() in SUPPORTED_MEDIA_EXTS:
                self.fileDropped.emit(local_file)


class VideoSummarizerWindow(QMainWindow):
    def __init__(self, initial_source: str | None = None):
        super().__init__()
        self.setWindowTitle("Video Summarizer")
        self.resize(1020, 760)

        self.current_source = ""
        self.current_title = ""
        self.current_transcript = ""
        self.current_frames: list[dict] = []
        self.current_ocr_text = ""
        self.current_summary = ""
        self.current_brain = "local"
        self.current_visual_mode = False
        self.current_entry_dir: Path | None = None
        self.chat_history: list[dict] = []
        self.active_worker: TaskWorker | None = None
        self._pending_retry_brain: str | None = None

        self._build_ui()
        self._check_ffmpeg_banner()
        self._refresh_explorer_button()
        self._refresh_library_list()

        if initial_source:
            self.source_input.setText(initial_source)

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setSpacing(10)
        main_layout.setContentsMargins(14, 14, 14, 14)

        # Top header bar
        header_row = QHBoxLayout()
        title_lbl = QLabel("Video Summarizer")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700; color: #f9fafb;")
        header_row.addWidget(title_lbl)
        header_row.addStretch()

        header_row.addWidget(QLabel("Local model:"))
        self.local_model_combo = QComboBox()
        self.local_model_combo.addItems([DEFAULT_LOCAL_TEXT_MODEL, ALT_LOCAL_TEXT_MODEL])
        self.local_model_combo.setToolTip("Ollama model used for Local (free) text summaries")
        header_row.addWidget(self.local_model_combo)

        header_row.addWidget(QLabel("Cookies:"))
        self.cookies_combo = QComboBox()
        self.cookies_combo.addItems(["None", "Chrome", "Edge", "Firefox"])
        self.cookies_combo.setToolTip("Use browser cookies if Instagram or another site asks for login")
        header_row.addWidget(self.cookies_combo)

        self.explorer_btn = QPushButton("Explorer Right-Click")
        self.explorer_btn.clicked.connect(self._toggle_explorer_menu)
        header_row.addWidget(self.explorer_btn)

        self.float_btn = QPushButton("Float Widget")
        self.float_btn.setToolTip("Minimize to an always-on-top floating icon (or Mac notch pill)")
        self.float_btn.clicked.connect(self._enter_float_mode)
        header_row.addWidget(self.float_btn)
        main_layout.addLayout(header_row)

        # FFmpeg warning banner (hidden if installed)
        self.ffmpeg_banner = QLabel()
        self.ffmpeg_banner.setWordWrap(True)
        self.ffmpeg_banner.setStyleSheet(
            "background-color: #7f1d1d; color: #fecaca; padding: 8px 12px; border-radius: 6px;"
        )
        self.ffmpeg_banner.setVisible(False)
        main_layout.addWidget(self.ffmpeg_banner)

        # Input row: URL / file path + Open file button
        input_row = QHBoxLayout()
        self.source_input = QLineEdit()
        self.source_input.setPlaceholderText(
            "Paste a YouTube, Instagram, or video link — OR choose/drop a local file..."
        )
        input_row.addWidget(self.source_input, stretch=1)

        self.open_file_btn = QPushButton("Open video file")
        self.open_file_btn.clicked.connect(self._browse_file)
        input_row.addWidget(self.open_file_btn)
        main_layout.addLayout(input_row)

        # Drag-and-drop zone
        self.drop_zone = DropZone()
        self.drop_zone.fileDropped.connect(self._on_file_dropped)
        main_layout.addWidget(self.drop_zone)

        # Action buttons row
        btn_row = QHBoxLayout()
        self.btn_transcript = QPushButton("Get transcript")
        self.btn_transcript.clicked.connect(lambda: self._run_extract(visual=False))

        self.btn_visual = QPushButton("Visual mode")
        self.btn_visual.setToolTip("Extract key frames + read on-screen text (OCR) for silent or tutorial videos")
        self.btn_visual.clicked.connect(lambda: self._run_extract(visual=True))

        self.btn_local = QPushButton("Check locally (free)")
        self.btn_local.setObjectName("btnPrimary")
        self.btn_local.clicked.connect(lambda: self._run_summarize("local"))

        self.btn_gemini = QPushButton("Check with Gemini")
        self.btn_gemini.setObjectName("btnGemini")
        self.btn_gemini.clicked.connect(lambda: self._run_summarize("gemini"))

        self.btn_claude = QPushButton("Check with Claude")
        self.btn_claude.setObjectName("btnClaude")
        self.btn_claude.clicked.connect(lambda: self._run_summarize("claude"))

        for b in (self.btn_transcript, self.btn_visual, self.btn_local, self.btn_gemini, self.btn_claude):
            btn_row.addWidget(b)
        main_layout.addLayout(btn_row)

        # Progress bar + status line
        prog_row = QHBoxLayout()
        self.status_lbl = QLabel("Ready.")
        self.status_lbl.setStyleSheet("color: #9ca3af;")
        prog_row.addWidget(self.status_lbl, stretch=1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(240)
        prog_row.addWidget(self.progress_bar)
        main_layout.addLayout(prog_row)

        # Main Tabs: Transcript, Screens, Summary, Library
        self.tabs = QTabWidget()

        # Tab 1: Transcript
        self.transcript_edit = QPlainTextEdit()
        self.transcript_edit.setPlaceholderText("Transcript will appear here...")
        self.tabs.addTab(self.transcript_edit, "Transcript")

        # Tab 2: Screens (Key frames + OCR text)
        self.screens_scroll = QScrollArea()
        self.screens_scroll.setWidgetResizable(True)
        self.screens_container = QWidget()
        self.screens_layout = QVBoxLayout(self.screens_container)
        self.screens_layout.setAlignment(Qt.AlignTop)
        self.screens_placeholder = QLabel("No key frames extracted yet. Click 'Visual mode' for silent/tutorial videos.")
        self.screens_placeholder.setStyleSheet("color: #9ca3af; padding: 12px;")
        self.screens_layout.addWidget(self.screens_placeholder)
        self.screens_scroll.setWidget(self.screens_container)
        self.tabs.addTab(self.screens_scroll, "Screens")

        # Tab 3: Summary + Follow-up Q&A
        summary_tab = QWidget()
        summary_layout = QVBoxLayout(summary_tab)
        self.summary_browser = QTextBrowser()
        self.summary_browser.setOpenExternalLinks(True)
        self.summary_browser.setPlaceholderText(
            "Click 'Check locally (free)', 'Check with Gemini', or 'Check with Claude' to get the summary."
        )
        summary_layout.addWidget(self.summary_browser, stretch=1)

        followup_row = QHBoxLayout()
        self.followup_input = QLineEdit()
        self.followup_input.setPlaceholderText("Ask a follow-up question about this video (uses the same brain)...")
        self.followup_input.returnPressed.connect(self._ask_followup)
        followup_row.addWidget(self.followup_input, stretch=1)

        self.followup_btn = QPushButton("Ask")
        self.followup_btn.clicked.connect(self._ask_followup)
        followup_row.addWidget(self.followup_btn)
        summary_layout.addLayout(followup_row)

        self.tabs.addTab(summary_tab, "Summary")

        # Tab 4: Library
        lib_tab = QWidget()
        lib_layout = QVBoxLayout(lib_tab)
        lib_top = QHBoxLayout()
        lib_top.addWidget(QLabel("Saved summaries (library/ folder):"))
        lib_top.addStretch()
        refresh_lib_btn = QPushButton("Refresh")
        refresh_lib_btn.clicked.connect(self._refresh_library_list)
        lib_top.addWidget(refresh_lib_btn)
        lib_layout.addLayout(lib_top)

        self.library_list = QListWidget()
        self.library_list.itemDoubleClicked.connect(self._open_selected_library_item)
        lib_layout.addWidget(self.library_list, stretch=1)

        open_lib_btn = QPushButton("Open selected summary")
        open_lib_btn.clicked.connect(self._open_selected_library_item)
        lib_layout.addWidget(open_lib_btn)
        self.tabs.addTab(lib_tab, "Library")

        main_layout.addWidget(self.tabs, stretch=1)

    def _check_ffmpeg_banner(self):
        ok, msg = check_ffmpeg()
        if not ok:
            self.ffmpeg_banner.setText(msg)
            self.ffmpeg_banner.setVisible(True)

    def _refresh_explorer_button(self):
        if sys.platform != "win32":
            self.explorer_btn.setVisible(False)
            return
        if is_context_menu_installed():
            self.explorer_btn.setText("Remove Explorer Right-Click")
        else:
            self.explorer_btn.setText("Add Explorer Right-Click")

    def _toggle_explorer_menu(self):
        try:
            if is_context_menu_installed():
                remove_context_menu()
                QMessageBox.information(self, "Explorer Menu", "Removed 'Summarize video' from Windows File Explorer.")
            else:
                install_context_menu()
                QMessageBox.information(self, "Explorer Menu", "Added 'Summarize video' to right-click menu for video files.")
        except Exception as exc:
            QMessageBox.warning(self, "Explorer Menu Error", str(exc))
        self._refresh_explorer_button()

    def _browse_file(self):
        exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_MEDIA_EXTS))
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Video or Audio File",
            "",
            f"Media Files ({exts});;All Files (*.*)",
        )
        if path:
            self._on_file_dropped(path)

    def _on_file_dropped(self, path: str):
        self.source_input.setText(path)
        self.status_lbl.setText(f"Loaded file: {Path(path).name}")

    def _set_busy(self, busy: bool):
        for b in (
            self.btn_transcript,
            self.btn_visual,
            self.btn_local,
            self.btn_gemini,
            self.btn_claude,
            self.followup_btn,
            self.open_file_btn,
        ):
            b.setEnabled(not busy)

    def _on_progress(self, msg: str, pct: int):
        self.status_lbl.setText(msg)
        if pct < 0:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)

    def _start_worker(self, fn, on_done):
        if self.active_worker and self.active_worker.isRunning():
            QMessageBox.information(self, "Busy", "Please wait for the current task to finish.")
            return
        self._set_busy(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(5)
        worker = TaskWorker(fn)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.finished.connect(lambda res: self._handle_worker_done(res, on_done))
        worker.signals.error.connect(self._handle_worker_error)
        self.active_worker = worker
        worker.start()

    def _handle_worker_done(self, result, on_done):
        self._set_busy(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        on_done(result)

    def _handle_worker_error(self, exc: Exception):
        self._set_busy(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_lbl.setText("Error.")

        if isinstance(exc, ModelMissingError):
            reply = QMessageBox.question(
                self,
                "Download Ollama Model?",
                f"The local model '{exc.model_name}' ({exc.size_hint}) is not installed yet.\n"
                f"It is needed for {exc.purpose}.\n\n"
                "Do you want to download it now?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply == QMessageBox.Yes:
                self._pull_model_and_retry(exc.model_name)
            return

        if isinstance(exc, AuthRequiredError):
            QMessageBox.warning(self, "Login Required", str(exc))
            return

        QMessageBox.critical(self, "Error", str(exc))

    def _pull_model_and_retry(self, model_name: str):
        def task(report):
            pull_ollama_model(model_name, progress_cb=report)
            return model_name

        def done(name):
            self.status_lbl.setText(f"Downloaded {name}.")
            if self._pending_retry_brain:
                brain = self._pending_retry_brain
                self._pending_retry_brain = None
                self._run_summarize(brain)

        self._start_worker(task, done)

    def _populate_screens_tab(self, frames: list[dict]):
        while self.screens_layout.count():
            item = self.screens_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if not frames:
            lbl = QLabel("No key frames extracted.")
            lbl.setStyleSheet("color: #9ca3af; padding: 12px;")
            self.screens_layout.addWidget(lbl)
            return

        for f in frames:
            card = QFrame()
            card.setStyleSheet("background-color: #1b1f2a; border: 1px solid #2d3343; border-radius: 6px; padding: 8px;")
            row = QHBoxLayout(card)

            img_lbl = QLabel()
            pix = QPixmap(f.get("image_path", ""))
            if not pix.isNull():
                img_lbl.setPixmap(pix.scaledToWidth(280, Qt.SmoothTransformation))
            else:
                img_lbl.setText("(no image)")
            row.addWidget(img_lbl)

            text_col = QVBoxLayout()
            ts_lbl = QLabel(f"Timestamp: {f.get('timestamp_str', '0:00')}")
            ts_lbl.setStyleSheet("font-weight: 700; color: #60a5fa;")
            text_col.addWidget(ts_lbl)

            ocr_box = QPlainTextEdit()
            ocr_box.setReadOnly(True)
            ocr_box.setMaximumHeight(140)
            ocr_txt = f.get("ocr_text", "").strip()
            vdesc = f.get("vision_desc", "").strip()
            display = ""
            if vdesc:
                display += f"Visual: {vdesc}\n\n"
            display += ocr_txt or "(no on-screen text detected)"
            ocr_box.setPlainText(display)
            text_col.addWidget(ocr_box)

            row.addLayout(text_col, stretch=1)
            self.screens_layout.addWidget(card)

    def _run_extract(self, visual: bool):
        source = self.source_input.text().strip()
        if not source:
            QMessageBox.information(self, "Input needed", "Paste a video link or choose a local file first.")
            return

        cookies = self.cookies_combo.currentText()
        self.current_source = source
        self.current_visual_mode = visual

        def task(report):
            cleanup_frame_session(self.current_frames)
            transcript, title = get_transcript(source, cookies_browser=cookies, progress_cb=report)
            frames: list[dict] = []
            auto_visual = visual or (len(transcript.strip()) < MIN_SPEECH_CHARS_FOR_AUTO_VISUAL)

            if auto_visual:
                is_audio_only = (not is_url(source)) and (Path(source).suffix.lower() in SUPPORTED_AUDIO_EXTS)
                if not is_audio_only:
                    if not visual:
                        report("Little/no speech found — switching to Visual mode...", 30)
                    video_path = (
                        download_video_for_visual(source, cookies_browser=cookies, progress_cb=report)
                        if is_url(source)
                        else Path(source)
                    )
                    frames = extract_key_frames(video_path, progress_cb=report)
                    frames = run_ocr_on_frames(frames, progress_cb=report)
                    if is_url(source) and video_path.exists():
                        video_path.unlink(missing_ok=True)

            return {
                "title": title,
                "transcript": transcript,
                "frames": frames,
                "visual_mode": auto_visual,
            }

        def done(res):
            self.current_title = res["title"]
            self.current_transcript = res["transcript"]
            self.current_frames = res["frames"]
            self.current_visual_mode = res["visual_mode"]
            self.current_ocr_text = format_ocr_context(self.current_frames)

            self.transcript_edit.setPlainText(
                self.current_transcript or "(No speech detected — see Screens tab for Visual Mode.)"
            )
            self._populate_screens_tab(self.current_frames)
            self.tabs.setCurrentIndex(1 if (self.current_visual_mode and self.current_frames) else 0)
            self.status_lbl.setText("Ready to summarize.")

        self._start_worker(task, done)

    def _run_summarize(self, brain: str):
        source = self.source_input.text().strip()
        if not source and not self.transcript_edit.toPlainText().strip() and not self.current_frames:
            QMessageBox.information(self, "Input needed", "Paste a video link or choose a local file first.")
            return

        if brain in ("gemini", "claude") and self.current_visual_mode:
            QMessageBox.information(
                self,
                "Visual Mode Token Notice",
                f"Visual mode with {brain.title()} sends key frames / video and uses more tokens.",
            )

        self._pending_retry_brain = brain
        cookies = self.cookies_combo.currentText()
        local_model = self.local_model_combo.currentText()
        edited_transcript = self.transcript_edit.toPlainText().strip()
        if edited_transcript == "(No speech detected — see Screens tab for Visual Mode.)":
            edited_transcript = ""

        # Need to fetch transcript first if user clicked Check directly without Get transcript
        need_extract = (source != self.current_source) or (not edited_transcript and not self.current_frames)

        def task(report):
            transcript = edited_transcript
            title = self.current_title or get_media_title(source, cookies_browser=cookies)
            frames = self.current_frames
            visual_mode = self.current_visual_mode
            local_video_path: Path | None = None

            if need_extract and source:
                cleanup_frame_session(frames)
                transcript, title = get_transcript(source, cookies_browser=cookies, progress_cb=report)
                frames = []
                if len(transcript.strip()) < MIN_SPEECH_CHARS_FOR_AUTO_VISUAL:
                    is_audio_only = (not is_url(source)) and (Path(source).suffix.lower() in SUPPORTED_AUDIO_EXTS)
                    if not is_audio_only:
                        visual_mode = True
                        report("Little/no speech found — switching to Visual mode...", 30)
                        video_path = (
                            download_video_for_visual(source, cookies_browser=cookies, progress_cb=report)
                            if is_url(source)
                            else Path(source)
                        )
                        frames = extract_key_frames(video_path, progress_cb=report)
                        frames = run_ocr_on_frames(frames, progress_cb=report)
                        if is_url(source) and video_path.exists():
                            video_path.unlink(missing_ok=True)

            if not is_url(source) and source and Path(source).exists():
                p = Path(source)
                if p.suffix.lower() not in SUPPORTED_AUDIO_EXTS:
                    local_video_path = p

            summary = run_brain_summary(
                brain=brain,
                title=title,
                transcript=transcript,
                frames=frames,
                visual_mode=visual_mode,
                local_video_path=local_video_path,
                local_text_model=local_model,
                progress_cb=report,
            )

            ocr_text = format_ocr_context(frames)
            entry_dir = save_library_entry(
                title=title,
                source=source or title,
                brain=brain,
                visual_mode=visual_mode,
                transcript=transcript,
                ocr_text=ocr_text,
                summary=summary,
                frames=frames,
                chat_history=[],
            )
            return {
                "source": source,
                "title": title,
                "transcript": transcript,
                "frames": frames,
                "ocr_text": ocr_text,
                "visual_mode": visual_mode,
                "summary": summary,
                "brain": brain,
                "entry_dir": entry_dir,
            }

        def done(res):
            self._pending_retry_brain = None
            self.current_source = res["source"]
            self.current_title = res["title"]
            self.current_transcript = res["transcript"]
            self.current_frames = res["frames"]
            self.current_ocr_text = res["ocr_text"]
            self.current_visual_mode = res["visual_mode"]
            self.current_summary = res["summary"]
            self.current_brain = res["brain"]
            self.current_entry_dir = res["entry_dir"]
            self.chat_history = []

            self.transcript_edit.setPlainText(
                self.current_transcript or "(No speech detected — see Screens tab for Visual Mode.)"
            )
            self._populate_screens_tab(self.current_frames)
            self.summary_browser.setMarkdown(self.current_summary)
            self.tabs.setCurrentIndex(2)
            self._refresh_library_list()
            self.status_lbl.setText(f"Done! Saved to library ({res['entry_dir'].name}).")

        self._start_worker(task, done)

    def _ask_followup(self):
        question = self.followup_input.text().strip()
        if not question:
            return
        if not self.current_summary:
            QMessageBox.information(self, "No summary yet", "Summarize a video first before asking follow-up questions.")
            return

        self.followup_input.clear()
        local_model = self.local_model_combo.currentText()

        def task(report):
            report(f"Asking follow-up ({self.current_brain})...", 50)
            ans = ask_followup(
                brain=self.current_brain,
                title=self.current_title,
                transcript=self.current_transcript,
                ocr_text=self.current_ocr_text,
                summary=self.current_summary,
                history=self.chat_history,
                question=question,
                local_text_model=local_model,
            )
            return ans

        def done(ans):
            self.chat_history.append({"role": "user", "content": question})
            self.chat_history.append({"role": "assistant", "content": ans})
            if self.current_entry_dir:
                update_library_chat(self.current_entry_dir, self.chat_history)

            combined_md = self.current_summary + "\n\n---\n### Follow-up Q&A\n"
            for msg in self.chat_history:
                prefix = "**You:**" if msg["role"] == "user" else f"**{self.current_brain.title()}:**"
                combined_md += f"\n{prefix} {msg['content']}\n"
            self.summary_browser.setMarkdown(combined_md)
            self.status_lbl.setText("Follow-up answered.")

        self._start_worker(task, done)

    def _refresh_library_list(self):
        self.library_list.clear()
        for entry in list_library_entries():
            label = f"[{entry.get('date', '')[:16]}] ({entry.get('brain', '?')}) {entry.get('title', 'Untitled')}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, entry["_dir"])
            self.library_list.addItem(item)

    def _open_selected_library_item(self):
        item = self.library_list.currentItem()
        if not item:
            return
        entry_dir = item.data(Qt.UserRole)
        meta = load_library_entry(entry_dir)

        self.current_source = meta.get("source", "")
        self.current_title = meta.get("title", "")
        self.current_transcript = meta.get("transcript", "")
        self.current_ocr_text = meta.get("ocr_text", "")
        self.current_summary = meta.get("summary", "")
        self.current_brain = meta.get("brain", "local")
        self.current_visual_mode = meta.get("visual_mode", False)
        self.current_frames = meta.get("frames", [])
        self.chat_history = meta.get("chat_history", [])
        self.current_entry_dir = Path(entry_dir)

        self.source_input.setText(self.current_source)
        self.transcript_edit.setPlainText(self.current_transcript)
        self._populate_screens_tab(self.current_frames)

        combined_md = self.current_summary
        if self.chat_history:
            combined_md += "\n\n---\n### Follow-up Q&A\n"
            for msg in self.chat_history:
                prefix = "**You:**" if msg["role"] == "user" else f"**{self.current_brain.title()}:**"
                combined_md += f"\n{prefix} {msg['content']}\n"
        self.summary_browser.setMarkdown(combined_md)
        self.tabs.setCurrentIndex(2)
        self.status_lbl.setText(f"Opened from library: {self.current_title}")

    def _ensure_floating_widgets(self):
        if not hasattr(self, "floating_icon"):
            self.floating_icon = FloatingIcon(notch_mode=(sys.platform == "darwin"))
            self.quick_popup = QuickPopup()
            self.floating_icon.clicked.connect(self._toggle_quick_popup)
            self.floating_icon.openFullRequested.connect(self._restore_from_float)
            self.floating_icon.quitRequested.connect(QApplication.quit)
            self.quick_popup.openFullRequested.connect(self._restore_from_float)
            self.quick_popup.summarizeRequested.connect(self._quick_summarize)

    def _enter_float_mode(self):
        self._ensure_floating_widgets()
        self.hide()
        self.floating_icon.show()
        self.floating_icon.raise_()

    def _restore_from_float(self):
        if hasattr(self, "quick_popup"):
            self.quick_popup.hide()
        if hasattr(self, "floating_icon"):
            self.floating_icon.hide()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _toggle_quick_popup(self):
        self._ensure_floating_widgets()
        if self.quick_popup.isVisible():
            self.quick_popup.hide()
        else:
            self.quick_popup.show_near(self.floating_icon)

    def _quick_summarize(self, source: str, brain: str, visual: bool):
        self._restore_from_float()
        self.source_input.setText(source)
        self.current_visual_mode = visual
        self._run_summarize(brain)


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_QSS)
    args = sys.argv[1:]
    start_floating = "--float" in args
    non_flags = [a for a in args if not a.startswith("--")]
    initial = non_flags[0] if non_flags else None

    win = VideoSummarizerWindow(initial_source=initial)
    if start_floating:
        win._enter_float_mode()
    else:
        win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
