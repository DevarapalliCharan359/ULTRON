"""ULTRON design system tokens and dark glassmorphism QSS theme."""

from __future__ import annotations

from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().with_name("assets")
_CHEVRON_DOWN_SVG = (_ASSETS_DIR / "chevron_down.svg").as_posix()
_CHECK_SVG = (_ASSETS_DIR / "check.svg").as_posix()

PALETTE: dict[str, str] = {
    "bg_void": "#04060d",
    "bg_base": "#070b14",
    "bg_surface": "#0b111f",
    "bg_elevated": "#11192c",
    "bg_card": "#0e1628",
    "bg_input": "#0d1526",
    "bg_hover": "#16223b",
    "border_hairline": "rgba(148, 163, 184, 0.12)",
    "border_subtle": "rgba(148, 163, 184, 0.18)",
    "border_focus": "rgba(56, 189, 248, 0.55)",
    "border_crimson": "rgba(239, 68, 68, 0.45)",
    "text_primary": "#f1f5f9",
    "text_secondary": "#94a3b8",
    "text_muted": "#64748b",
    "text_accent": "#7dd3fc",
    "accent_cyan": "#38bdf8",
    "accent_blue": "#3b82f6",
    "accent_crimson": "#ef4444",
    "accent_emerald": "#10b981",
    "accent_amber": "#f59e0b",
    "accent_violet": "#a78bfa",
}

FONT_SANS = '"Segoe UI Variable", "Segoe UI", "Inter", system-ui, sans-serif'
FONT_MONO = '"Cascadia Code", "JetBrains Mono", "Consolas", monospace'

STATE_META: dict[str, dict[str, str]] = {
    "idle": {
        "label": "Standby • Neural Core Ready",
        "accent": "#38bdf8",
        "glow": "#0284c7",
        "badge": "STANDBY",
    },
    "listening": {
        "label": "Listening • Audio Stream Active",
        "accent": "#22d3ee",
        "glow": "#06b6d4",
        "badge": "LISTENING",
    },
    "thinking": {
        "label": "Reasoning • Processing Context",
        "accent": "#60a5fa",
        "glow": "#3b82f6",
        "badge": "THINKING",
    },
    "responding": {
        "label": "Synthesizing • Streaming Reply",
        "accent": "#38bdf8",
        "glow": "#0ea5e9",
        "badge": "STREAMING",
    },
    "speaking": {
        "label": "Speaking • Neural Voice Active",
        "accent": "#a78bfa",
        "glow": "#6366f1",
        "badge": "SPEAKING",
    },
    "executing": {
        "label": "Autonomous Execution • Active Goal",
        "accent": "#f59e0b",
        "glow": "#d97706",
        "badge": "EXECUTING",
    },
    "success": {
        "label": "Complete • Operation Verified",
        "accent": "#10b981",
        "glow": "#059669",
        "badge": "COMPLETE",
    },
    "error": {
        "label": "Alert • Attention Required",
        "accent": "#ef4444",
        "glow": "#dc2626",
        "badge": "ALERT",
    },
}


def get_state_meta(state: str) -> dict[str, str]:
    """Return styling metadata for a normalized core activity state."""
    return STATE_META.get((state or "idle").strip().lower(), STATE_META["idle"])


def build_ultron_stylesheet() -> str:
    """Return the unified dark-glass PySide6 stylesheet for ULTRON."""
    return f"""
    QMainWindow, QDialog {{
        background-color: {PALETTE["bg_base"]};
        color: {PALETTE["text_primary"]};
        font-family: {FONT_SANS};
        font-size: 13px;
    }}

    QWidget {{
        color: {PALETTE["text_primary"]};
        font-family: {FONT_SANS};
    }}

    QWidget#CentralRoot {{
        background-color: {PALETTE["bg_base"]};
    }}

    QFrame#SidebarPanel, QFrame#InspectorPanel {{
        background-color: {PALETTE["bg_surface"]};
        border: none;
    }}

    QFrame#SidebarPanel {{
        border-right: 1px solid rgba(148, 163, 184, 0.11);
    }}

    QFrame#InspectorPanel {{
        border-left: 1px solid rgba(148, 163, 184, 0.11);
    }}

    QFrame#TopNavBar {{
        background-color: rgba(11, 17, 31, 0.92);
        border-bottom: 1px solid rgba(148, 163, 184, 0.11);
    }}

    QFrame#GlassCard, QFrame#InputDock, QFrame#GoalProgressCard, QFrame#SourcesBar, QFrame#ConfirmBar, QFrame#InspectorCard {{
        background-color: rgba(15, 23, 42, 0.68);
        border: 1px solid rgba(148, 163, 184, 0.13);
        border-radius: 14px;
    }}

    QFrame#InputDock {{
        background-color: rgba(13, 21, 38, 0.92);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 18px;
    }}

    QFrame#InputDock[focused="true"] {{
        border: 1px solid rgba(56, 189, 248, 0.58);
        background-color: rgba(14, 24, 44, 0.98);
    }}

    QFrame#AttachmentChip {{
        background-color: rgba(56, 189, 248, 0.12);
        border: 1px solid rgba(56, 189, 248, 0.30);
        border-radius: 10px;
    }}

    QFrame#TelemetryPill {{
        background-color: rgba(15, 23, 42, 0.72);
        border: 1px solid rgba(148, 163, 184, 0.14);
        border-radius: 12px;
    }}

    QFrame#SectionDivider {{
        background-color: rgba(148, 163, 184, 0.10);
        max-height: 1px;
        min-height: 1px;
        border: none;
    }}

    QLabel {{
        background: transparent;
        border: none;
    }}

    QLabel#BrandTitle {{
        font-size: 15px;
        font-weight: 700;
        letter-spacing: 2.2px;
        color: {PALETTE["text_primary"]};
    }}

    QLabel#BrandSubtitle {{
        font-size: 11px;
        color: {PALETTE["text_secondary"]};
    }}

    QLabel#SectionLabel {{
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 1.4px;
        color: {PALETTE["text_muted"]};
        text-transform: uppercase;
    }}

    QLabel#StateBadge {{
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 1.1px;
        padding: 3px 9px;
        border-radius: 10px;
        background-color: rgba(56, 189, 248, 0.12);
        border: 1px solid rgba(56, 189, 248, 0.28);
        color: {PALETTE["text_accent"]};
    }}

    QLabel#ShortcutHint {{
        font-size: 11px;
        color: {PALETTE["text_muted"]};
    }}

    QPushButton, QToolButton {{
        background-color: rgba(17, 25, 44, 0.78);
        color: {PALETTE["text_primary"]};
        border: 1px solid rgba(148, 163, 184, 0.14);
        border-radius: 9px;
        padding: 6px 11px;
        font-size: 12px;
        font-weight: 500;
    }}

    QPushButton:hover, QToolButton:hover {{
        background-color: rgba(30, 41, 59, 0.92);
        border-color: rgba(56, 189, 248, 0.42);
        color: #ffffff;
    }}

    QPushButton:pressed, QToolButton:pressed {{
        background-color: rgba(15, 23, 42, 0.95);
        border-color: rgba(56, 189, 248, 0.65);
    }}

    QPushButton:disabled, QToolButton:disabled {{
        color: {PALETTE["text_muted"]};
        background-color: rgba(15, 23, 42, 0.35);
        border-color: rgba(148, 163, 184, 0.08);
    }}

    QPushButton:checked, QToolButton:checked {{
        background-color: rgba(56, 189, 248, 0.16);
        border-color: rgba(56, 189, 248, 0.50);
        color: #bae6fd;
    }}

    QPushButton#PrimaryBtn {{
        background: qlineargradient(
            x1:0, y1:0, x2:1, y2:1,
            stop:0 #0284c7, stop:1 #2563eb
        );
        color: #ffffff;
        border: 1px solid rgba(125, 211, 252, 0.45);
        border-radius: 10px;
        font-weight: 600;
        padding: 7px 14px;
    }}

    QPushButton#PrimaryBtn:hover {{
        background: qlineargradient(
            x1:0, y1:0, x2:1, y2:1,
            stop:0 #0ea5e9, stop:1 #3b82f6
        );
        border-color: rgba(186, 230, 253, 0.72);
    }}

    QPushButton#CrimsonBtn {{
        background: qlineargradient(
            x1:0, y1:0, x2:1, y2:1,
            stop:0 #991b1b, stop:1 #dc2626
        );
        color: #ffffff;
        border: 1px solid rgba(248, 113, 113, 0.45);
        border-radius: 10px;
        font-weight: 600;
    }}

    QPushButton#CrimsonBtn:hover {{
        background: qlineargradient(
            x1:0, y1:0, x2:1, y2:1,
            stop:0 #b91c1c, stop:1 #ef4444
        );
    }}

    QPushButton#GhostIconBtn, QToolButton#GhostIconBtn {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 5px 8px;
        color: {PALETTE["text_secondary"]};
    }}

    QPushButton#GhostIconBtn:hover, QToolButton#GhostIconBtn:hover {{
        background-color: rgba(30, 41, 59, 0.72);
        border-color: rgba(148, 163, 184, 0.16);
        color: {PALETTE["text_primary"]};
    }}

    QPushButton#GhostIconBtn:checked, QToolButton#GhostIconBtn:checked {{
        background-color: rgba(56, 189, 248, 0.15);
        border-color: rgba(56, 189, 248, 0.36);
        color: #7dd3fc;
    }}

    QPushButton#QuickActionPill, QToolButton#QuickActionPill {{
        background-color: rgba(15, 23, 42, 0.72);
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 14px;
        padding: 5px 12px;
        font-size: 11.5px;
        color: {PALETTE["text_secondary"]};
    }}

    QPushButton#QuickActionPill:hover, QToolButton#QuickActionPill:hover {{
        background-color: rgba(56, 189, 248, 0.14);
        border-color: rgba(56, 189, 248, 0.42);
        color: #e0f2fe;
    }}

    QPushButton#QuickActionPill:checked, QToolButton#QuickActionPill:checked {{
        background-color: rgba(56, 189, 248, 0.18);
        border-color: rgba(56, 189, 248, 0.55);
        color: #bae6fd;
    }}

    QToolButton#QuickActionPill::menu-indicator {{
        image: none;
        width: 0px;
    }}

    QPushButton#DeckBtn {{
        background-color: rgba(15, 23, 42, 0.75);
        border: 1px solid rgba(148, 163, 184, 0.14);
        border-radius: 10px;
        padding: 8px 8px;
        font-size: 11.5px;
        text-align: left;
    }}

    QPushButton#DeckBtn:hover {{
        background-color: rgba(30, 41, 59, 0.90);
        border-color: rgba(56, 189, 248, 0.42);
    }}

    QLineEdit, QPlainTextEdit, QTextEdit {{
        background-color: rgba(10, 16, 30, 0.85);
        color: {PALETTE["text_primary"]};
        border: 1px solid rgba(148, 163, 184, 0.15);
        border-radius: 9px;
        padding: 6px 10px;
        selection-background-color: rgba(56, 189, 248, 0.32);
    }}

    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{
        border-color: rgba(56, 189, 248, 0.52);
    }}

    QTextEdit#PromptEdit {{
        background-color: transparent;
        border: none;
        padding: 4px 4px;
        font-size: 13.5px;
        color: {PALETTE["text_primary"]};
    }}

    QComboBox {{
        background-color: rgba(15, 23, 42, 0.82);
        color: {PALETTE["text_primary"]};
        border: 1px solid rgba(148, 163, 184, 0.15);
        border-radius: 9px;
        padding: 5px 10px;
        min-height: 22px;
        font-size: 12px;
    }}

    QComboBox:hover {{
        border-color: rgba(56, 189, 248, 0.40);
    }}

    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: center right;
        border: none;
        width: 24px;
    }}

    QComboBox::down-arrow {{
        image: url("{_CHEVRON_DOWN_SVG}");
        width: 11px;
        height: 11px;
    }}

    QComboBox QAbstractItemView {{
        background-color: {PALETTE["bg_elevated"]};
        color: {PALETTE["text_primary"]};
        border: 1px solid rgba(56, 189, 248, 0.32);
        border-radius: 8px;
        padding: 4px;
        selection-background-color: rgba(56, 189, 248, 0.22);
    }}

    QListWidget {{
        background-color: transparent;
        border: none;
        outline: none;
        padding: 2px;
    }}

    QListWidget#CompactCardList {{
        background-color: rgba(10, 16, 30, 0.55);
        border: 1px solid rgba(148, 163, 184, 0.10);
        border-radius: 10px;
        padding: 4px;
    }}

    QListWidget::item {{
        border-radius: 8px;
        padding: 6px 9px;
        margin: 1px 0px;
        color: {PALETTE["text_secondary"]};
        border: 1px solid transparent;
    }}

    QListWidget::item:hover {{
        background-color: rgba(30, 41, 59, 0.60);
        color: {PALETTE["text_primary"]};
    }}

    QListWidget::item:selected {{
        background-color: rgba(56, 189, 248, 0.14);
        border: 1px solid rgba(56, 189, 248, 0.30);
        border-left: 3px solid {PALETTE["accent_cyan"]};
        color: #e0f2fe;
    }}

    QTabWidget::pane {{
        background-color: rgba(11, 17, 31, 0.65);
        border: 1px solid rgba(148, 163, 184, 0.11);
        border-radius: 12px;
        top: -1px;
        padding: 6px;
    }}

    QTabBar::tab {{
        background-color: transparent;
        color: {PALETTE["text_secondary"]};
        border: none;
        border-bottom: 2px solid transparent;
        padding: 7px 9px;
        margin-right: 2px;
        font-size: 11.5px;
        font-weight: 600;
    }}

    QTabBar::tab:hover {{
        color: {PALETTE["text_primary"]};
    }}

    QTabBar::tab:selected {{
        color: {PALETTE["accent_cyan"]};
        border-bottom: 2px solid {PALETTE["accent_cyan"]};
    }}

    QSlider::groove:horizontal {{
        height: 4px;
        background: rgba(148, 163, 184, 0.18);
        border-radius: 2px;
    }}

    QSlider::sub-page:horizontal {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284c7, stop:1 #38bdf8);
        border-radius: 2px;
    }}

    QSlider::handle:horizontal {{
        background: #e0f2fe;
        border: 2px solid #38bdf8;
        width: 13px;
        height: 13px;
        margin: -5px 0;
        border-radius: 7px;
    }}

    QProgressBar {{
        background-color: rgba(148, 163, 184, 0.12);
        border: none;
        border-radius: 3px;
        height: 5px;
        text-align: center;
    }}

    QProgressBar::chunk {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284c7, stop:1 #38bdf8);
        border-radius: 3px;
    }}

    QMenu {{
        background-color: {PALETTE["bg_elevated"]};
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-radius: 10px;
        padding: 5px;
    }}

    QMenu::item {{
        padding: 6px 14px;
        border-radius: 6px;
        color: {PALETTE["text_primary"]};
    }}

    QMenu::item:selected {{
        background-color: rgba(56, 189, 248, 0.18);
        color: #e0f2fe;
    }}

    QMenu::separator {{
        height: 1px;
        background: rgba(148, 163, 184, 0.14);
        margin: 4px 8px;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
        margin: 4px 0;
    }}

    QScrollBar::handle:vertical {{
        background: rgba(148, 163, 184, 0.22);
        border-radius: 3px;
        min-height: 28px;
    }}

    QScrollBar::handle:vertical:hover {{
        background: rgba(56, 189, 248, 0.45);
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}

    QScrollBar:horizontal {{
        background: transparent;
        height: 6px;
    }}

    QScrollBar::handle:horizontal {{
        background: rgba(148, 163, 184, 0.22);
        border-radius: 3px;
    }}

    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: transparent;
        width: 0px;
    }}

    QToolTip {{
        background-color: {PALETTE["bg_elevated"]};
        color: {PALETTE["text_primary"]};
        border: 1px solid rgba(56, 189, 248, 0.35);
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 11px;
    }}

    QCheckBox {{
        spacing: 8px;
        color: {PALETTE["text_primary"]};
    }}

    QCheckBox::indicator {{
        width: 15px;
        height: 15px;
        border-radius: 4px;
        border: 1px solid rgba(148, 163, 184, 0.30);
        background-color: rgba(10, 16, 30, 0.85);
    }}

    QCheckBox::indicator:checked {{
        background-color: #0284c7;
        border-color: #38bdf8;
        image: url("{_CHECK_SVG}");
    }}

    QFrame#VoiceWaveBar {{
        background-color: rgba(10, 18, 34, 0.88);
        border: 1px solid rgba(56, 189, 248, 0.30);
        border-radius: 12px;
    }}

    QFrame#ToastBanner {{
        background-color: rgba(13, 21, 38, 0.96);
        border: 1px solid rgba(56, 189, 248, 0.45);
        border-radius: 14px;
    }}

    QFrame#ToastBanner[kind="error"] {{
        border-color: rgba(239, 68, 68, 0.60);
    }}

    QFrame#ToastBanner[kind="success"] {{
        border-color: rgba(16, 185, 129, 0.55);
    }}

    QFrame#BehaviourCard {{
        background-color: rgba(15, 23, 42, 0.68);
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 11px;
    }}

    QFrame#BehaviourCard:hover {{
        border-color: rgba(56, 189, 248, 0.38);
        background-color: rgba(22, 34, 59, 0.82);
    }}

    QFrame#BehaviourCard[selected="true"] {{
        border: 1px solid rgba(56, 189, 248, 0.72);
        background-color: rgba(14, 116, 144, 0.18);
    }}
    """
