"""Always-on-top floating icon & quick-summarize popover (Windows bubble & Mac notch style)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QAction, QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class FloatingIcon(QWidget):
    """Small, draggable, always-on-top floating pill/icon."""

    clicked = Signal()
    openFullRequested = Signal()
    quitRequested = Signal()

    def __init__(self, notch_mode: bool = False):
        super().__init__()
        self.notch_mode = notch_mode
        self._dragging = False
        self._drag_offset = QPoint()
        self._press_pos = QPoint()

        self.setWindowFlags(
            Qt.WindowStaysOnTopHint
            | Qt.FramelessWindowHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Video Summarizer — Click to quick-paste & summarize (drag to move)")

        self._apply_geometry()

    def _apply_geometry(self):
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if self.notch_mode:
            w, h = 150, 32
            x = screen.center().x() - w // 2
            y = 0 if sys.platform == "darwin" else screen.top() + 4
            self.setFixedSize(w, h)
            self.move(x, y)
        else:
            w, h = 54, 54
            x = screen.right() - w - 24
            y = screen.bottom() - h - 48
            self.setFixedSize(w, h)
            self.move(x, y)

    def set_notch_mode(self, enabled: bool):
        self.notch_mode = enabled
        self._apply_geometry()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = self.rect().adjusted(2, 2, -2, -2)
        path = QPainterPath()
        if self.notch_mode:
            path.addRoundedRect(rect, 14, 14)
        else:
            path.addEllipse(rect)

        painter.fillPath(path, QColor(20, 24, 34, 240))
        painter.setPen(QPen(QColor("#3b82f6"), 2))
        painter.drawPath(path)

        painter.setPen(QColor("#f9fafb"))
        font = painter.font()
        font.setBold(True)
        font.setPointSize(10 if self.notch_mode else 11)
        painter.setFont(font)
        label = "▶ Summarize" if self.notch_mode else "VS"
        painter.drawText(rect, Qt.AlignCenter, label)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._press_pos = event.globalPosition().toPoint()
            self._drag_offset = self._press_pos - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            moved = (event.globalPosition().toPoint() - self._press_pos).manhattanLength()
            if moved < 6:
                self.clicked.emit()
            event.accept()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #1b1f2a; color: #f3f4f6; border: 1px solid #343b4e; }"
            "QMenu::item:selected { background: #2563eb; }"
        )
        act_open = menu.addAction("Open Full App")
        act_notch = menu.addAction("Snap Top-Center (Notch Style)" if not self.notch_mode else "Switch to Floating Bubble")
        menu.addSeparator()
        act_quit = menu.addAction("Quit Video Summarizer")

        chosen = menu.exec(event.globalPos())
        if chosen == act_open:
            self.openFullRequested.emit()
        elif chosen == act_notch:
            self.set_notch_mode(not self.notch_mode)
        elif chosen == act_quit:
            self.quitRequested.emit()


class QuickPopup(QWidget):
    """Compact always-on-top popover for pasting a link and running a summary."""

    summarizeRequested = Signal(str, str, bool)  # source, brain, visual
    openFullRequested = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowStaysOnTopHint
            | Qt.FramelessWindowHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedWidth(360)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setStyleSheet(
            "QFrame { background-color: #141822; border: 1px solid #3b82f6; border-radius: 10px; }"
            "QLabel { color: #f3f4f6; border: none; }"
            "QLineEdit { background: #1b1f2a; color: #f3f4f6; border: 1px solid #2d3343; border-radius: 6px; padding: 6px; }"
            "QPushButton { background: #232836; color: #f3f4f6; border: 1px solid #343b4e; border-radius: 6px; padding: 6px 10px; font-weight: 600; }"
            "QPushButton:hover { background: #2d3446; }"
            "QCheckBox { color: #d1d5db; border: none; }"
        )
        layout = QVBoxLayout(card)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 12, 12, 12)

        top = QHBoxLayout()
        title = QLabel("Quick Video Summarizer")
        title.setStyleSheet("font-weight: 700; font-size: 13px;")
        top.addWidget(title)
        top.addStretch()

        btn_full = QPushButton("Full App")
        btn_full.clicked.connect(self._on_open_full)
        top.addWidget(btn_full)

        btn_hide = QPushButton("✕")
        btn_hide.setFixedWidth(28)
        btn_hide.clicked.connect(self.hide)
        top.addWidget(btn_hide)
        layout.addLayout(top)

        input_row = QHBoxLayout()
        self.link_input = QLineEdit()
        self.link_input.setPlaceholderText("Paste YouTube / Instagram link or file path...")
        input_row.addWidget(self.link_input, stretch=1)

        btn_paste = QPushButton("Paste")
        btn_paste.clicked.connect(self._paste_clipboard)
        input_row.addWidget(btn_paste)
        layout.addLayout(input_row)

        self.visual_chk = QCheckBox("Visual mode (silent / tutorial)")
        layout.addWidget(self.visual_chk)

        btn_row = QHBoxLayout()
        btn_local = QPushButton("Local (free)")
        btn_local.setStyleSheet("background: #16a34a; border-color: #15803d; color: #fff;")
        btn_local.clicked.connect(lambda: self._trigger("local"))

        btn_gemini = QPushButton("Gemini")
        btn_gemini.setStyleSheet("background: #2563eb; border-color: #1d4ed8; color: #fff;")
        btn_gemini.clicked.connect(lambda: self._trigger("gemini"))

        btn_claude = QPushButton("Claude")
        btn_claude.setStyleSheet("background: #7c3aed; border-color: #6d28d9; color: #fff;")
        btn_claude.clicked.connect(lambda: self._trigger("claude"))

        btn_row.addWidget(btn_local)
        btn_row.addWidget(btn_gemini)
        btn_row.addWidget(btn_claude)
        layout.addLayout(btn_row)

        outer.addWidget(card)

    def _paste_clipboard(self):
        text = QApplication.clipboard().text().strip()
        if text:
            self.link_input.setText(text)

    def _trigger(self, brain: str):
        src = self.link_input.text().strip()
        if not src:
            self._paste_clipboard()
            src = self.link_input.text().strip()
        if not src:
            return
        self.hide()
        self.summarizeRequested.emit(src, brain, self.visual_chk.isChecked())

    def _on_open_full(self):
        self.hide()
        self.openFullRequested.emit()

    def show_near(self, anchor: QWidget):
        self.adjustSize()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        ag = anchor.frameGeometry()

        if ag.top() < 60:
            # Notch mode: open centered right below the notch pill
            x = ag.center().x() - self.width() // 2
            y = ag.bottom() + 8
        else:
            x = ag.right() - self.width()
            y = ag.top() - self.height() - 8

        x = max(screen.left() + 8, min(x, screen.right() - self.width() - 8))
        y = max(screen.top() + 8, min(y, screen.bottom() - self.height() - 8))
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.link_input.setFocus()
