"""Quiet, polished ULTRON desktop theme tokens and Qt stylesheet."""

from __future__ import annotations

STATE_META: dict[str, dict[str, str]] = {
    "idle": {"label": "Ready", "accent": "#8b7cf6", "glow": "#8b7cf6", "badge": "READY"},
    "listening": {"label": "Listening", "accent": "#6c9ef8", "glow": "#6c9ef8", "badge": "LISTENING"},
    "processing": {"label": "Processing", "accent": "#38bdf8", "glow": "#38bdf8", "badge": "PROCESSING"},
    "thinking": {"label": "Thinking", "accent": "#8b7cf6", "glow": "#8b7cf6", "badge": "THINKING"},
    "responding": {"label": "Responding", "accent": "#8b7cf6", "glow": "#8b7cf6", "badge": "RESPONDING"},
    "speaking": {"label": "Speaking", "accent": "#6c9ef8", "glow": "#6c9ef8", "badge": "SPEAKING"},
    "interrupted": {"label": "Interrupted", "accent": "#f59e0b", "glow": "#f59e0b", "badge": "INTERRUPTED"},
    "executing": {"label": "Working", "accent": "#d2a45a", "glow": "#d2a45a", "badge": "WORKING"},
    "success": {"label": "Complete", "accent": "#56a982", "glow": "#56a982", "badge": "COMPLETE"},
    "error": {"label": "Needs attention", "accent": "#d97777", "glow": "#d97777", "badge": "ERROR"},
}

_ACCENTS = {"violet": "#9b8afb", "blue": "#7da8f7", "green": "#72b99a"}


def get_state_meta(state: str) -> dict[str, str]:
    return STATE_META.get((state or "idle").strip().lower(), STATE_META["idle"])


def build_ultron_stylesheet(theme: str = "dark", accent: str = "violet") -> str:
    """Return the restrained desktop stylesheet in the selected appearance."""
    light = (theme or "dark").lower() == "light"
    accent_color = _ACCENTS.get((accent or "violet").lower(), _ACCENTS["violet"])
    colors = {
        "base": "#f7f7fa" if light else "#111116",
        "side": "#f1f1f5" if light else "#17171e",
        "surface": "#ffffff" if light else "#1c1c24",
        "raised": "#f4f3f8" if light else "#23232d",
        "input": "#ffffff" if light else "#1c1c24",
        "hover": "#eceaf4" if light else "#2b2a35",
        "border": "#e5e3eb" if light else "#2a2933",
        "text": "#22212a" if light else "#f1eff6",
        "secondary": "#6f6b79" if light else "#a6a2b0",
        "muted": "#8f8b99" if light else "#76727f",
    }
    return f"""
    QMainWindow, QDialog, QWidget {{
        background-color: {colors['base']}; color: {colors['text']};
        font-family: "Segoe UI"; font-size: 13px;
    }}
    QWidget#CentralRoot {{ background: {colors['base']}; }}
    QFrame#TopNavBar {{ background: {colors['base']}; border-bottom: 1px solid {colors['border']}; }}
    QFrame#SidebarPanel, QFrame#InspectorPanel {{ background: {colors['side']}; border: none; }}
    QFrame#SidebarPanel {{ border-right: 1px solid {colors['border']}; }}
    QFrame#InspectorPanel {{ border-left: 1px solid {colors['border']}; }}
    QFrame#GlassCard, QFrame#InspectorCard, QFrame#GoalProgressCard, QFrame#SourcesBar,
    QFrame#ConfirmBar, QFrame#InputDock, QFrame#TelemetryPill {{
        background: {colors['surface']}; border: 1px solid {colors['border']}; border-radius: 12px;
    }}
    QFrame#InputDock {{ background: {colors['input']}; border-radius: 16px; }}
    QFrame#InputDock[focused="true"] {{ border: 1px solid {accent_color}; }}
    QFrame#AttachmentChip {{ background: {colors['raised']}; border: 1px solid {colors['border']}; border-radius: 9px; }}
    QFrame#SectionDivider {{ background: {colors['border']}; max-height: 1px; min-height: 1px; border: none; }}
    QLabel {{ background: transparent; border: none; }}
    QLabel#BrandTitle {{ font-size: 15px; font-weight: 700; letter-spacing: .2px; color: {colors['text']}; }}
    QLabel#BrandSubtitle, QLabel#ShortcutHint {{ font-size: 11px; color: {colors['secondary']}; }}
    QLabel#SectionLabel {{ font-size: 10px; font-weight: 700; letter-spacing: 1px; color: {colors['muted']}; }}
    QPushButton, QToolButton {{
        background: {colors['raised']}; color: {colors['text']}; border: 1px solid {colors['border']};
        border-radius: 9px; padding: 7px 11px; font-weight: 500;
    }}
    QPushButton:hover, QToolButton:hover {{ background: {colors['hover']}; border-color: {accent_color}; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {colors['hover']}; }}
    QPushButton#PrimaryBtn {{ background: {accent_color}; color: #fff; border: 1px solid {accent_color}; font-weight: 650; }}
    QPushButton#PrimaryBtn:hover {{ background: {accent_color}; border-color: {accent_color}; }}
    QPushButton#GhostIconBtn {{ background: transparent; border-color: transparent; }}
    QPushButton#QuickActionPill {{ background: {colors['raised']}; border-color: {colors['border']}; }}
    QPushButton#CrimsonBtn {{ background: #7f373b; color: #fff; border: 1px solid #7f373b; }}
    QPushButton:checked {{ border-color: {accent_color}; color: {accent_color}; }}
    QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{
        background: {colors['input']}; color: {colors['text']}; border: 1px solid {colors['border']};
        border-radius: 8px; padding: 7px 9px; selection-background-color: {accent_color};
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {accent_color}; }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QListWidget, QTreeWidget {{ background: transparent; border: none; outline: 0; }}
    QListWidget#CompactCardList {{ background: transparent; border: none; }}
    QListWidget::item {{ color: {colors['secondary']}; border-radius: 7px; padding: 8px; }}
    QListWidget::item:hover {{ background: {colors['hover']}; color: {colors['text']}; }}
    QListWidget::item:selected {{ background: {colors['raised']}; color: {colors['text']}; border-left: 2px solid {accent_color}; }}
    QTabWidget::pane {{ border: 1px solid {colors['border']}; border-radius: 10px; top: -1px; background: {colors['surface']}; }}
    QTabBar::tab {{ background: transparent; color: {colors['secondary']}; padding: 9px 12px; border-bottom: 2px solid transparent; }}
    QTabBar::tab:selected {{ color: {colors['text']}; border-bottom-color: {accent_color}; }}
    QScrollBar:vertical {{ width: 7px; background: transparent; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {colors['border']}; border-radius: 3px; min-height: 24px; }}
    QProgressBar {{ background: {colors['raised']}; border: none; border-radius: 4px; height: 6px; text-align: center; }}
    QProgressBar::chunk {{ background: {accent_color}; border-radius: 4px; }}
    QCheckBox {{ spacing: 8px; }} QCheckBox::indicator {{ width: 16px; height: 16px; }}
    QToolTip {{ background: {colors['surface']}; color: {colors['text']}; border: 1px solid {colors['border']}; padding: 5px; }}
    """
