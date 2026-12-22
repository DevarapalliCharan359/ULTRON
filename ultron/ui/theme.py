"""Quiet, polished ULTRON desktop theme tokens and Qt stylesheet."""

from __future__ import annotations

STATE_META: dict[str, dict[str, str]] = {
    "idle": {"label": "Ready", "accent": "#a69aff", "glow": "#a69aff", "badge": "READY"},
    "listening": {"label": "Listening", "accent": "#67c8c1", "glow": "#67c8c1", "badge": "LISTENING"},
    "processing": {"label": "Processing", "accent": "#38bdf8", "glow": "#38bdf8", "badge": "PROCESSING"},
    "thinking": {"label": "Thinking", "accent": "#9294ff", "glow": "#9294ff", "badge": "THINKING"},
    "researching": {"label": "Researching", "accent": "#8f9bef", "glow": "#8f9bef", "badge": "RESEARCHING"},
    "responding": {"label": "Responding", "accent": "#9e8df8", "glow": "#9e8df8", "badge": "RESPONDING"},
    "speaking": {"label": "Speaking", "accent": "#7da8f7", "glow": "#7da8f7", "badge": "SPEAKING"},
    "interrupted": {"label": "Interrupted", "accent": "#f59e0b", "glow": "#f59e0b", "badge": "INTERRUPTED"},
    "executing": {"label": "Working", "accent": "#d5ad70", "glow": "#d5ad70", "badge": "WORKING"},
    "success": {"label": "Complete", "accent": "#72b99a", "glow": "#72b99a", "badge": "COMPLETE"},
    "error": {"label": "Needs attention", "accent": "#e28d95", "glow": "#e28d95", "badge": "ERROR"},
}

_ACCENTS = {"violet": "#a69aff", "blue": "#7da8f7", "green": "#72b99a"}

PERSONALITY_PRESENTATION = {
    "ultron_classic": ("Classic Gentleman", "#a69aff"),
    "friendly_companion": ("Friendly Companion", "#67c8c1"),
    "executive_concise": ("Professional Assistant", "#7da8f7"),
    "witty_strategist": ("Playful Companion", "#e8a0ce"),
    "calm_mentor": ("Calm Mentor", "#d5ad70"),
}


def get_state_meta(state: str) -> dict[str, str]:
    return STATE_META.get((state or "idle").strip().lower(), STATE_META["idle"])


def build_ultron_stylesheet(theme: str = "dark", accent: str = "violet") -> str:
    """Return the restrained desktop stylesheet in the selected appearance."""
    light = (theme or "dark").lower() == "light"
    accent_color = _ACCENTS.get((accent or "violet").lower(), _ACCENTS["violet"])
    colors = {
        "base": "#f6f5fa" if light else "#10121b",
        "side": "#efedf6" if light else "#171a26",
        "surface": "#ffffff" if light else "#1b1e2c",
        "raised": "#f0eef8" if light else "#25283a",
        "input": "#ffffff" if light else "#1b1e2c",
        "hover": "#e8e5f6" if light else "#303349",
        "border": "#dedce9" if light else "#303449",
        "text": "#252437" if light else "#f2f0fa",
        "secondary": "#625f73" if light else "#b0aec4",
        "muted": "#777388" if light else "#89879f",
    }
    return f"""
    QMainWindow, QDialog, QWidget {{
        background-color: {colors['base']}; color: {colors['text']};
        font-family: "Segoe UI Variable", "Segoe UI"; font-size: 13px;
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
    QFrame#InputDock {{ border-radius: 18px; }}
    QFrame#BehaviourCard {{ background: {colors['surface']}; border: 1px solid {colors['border']}; border-radius: 12px; }}
    QFrame#BehaviourCard[selected="true"] {{ background: {colors['raised']}; border: 1px solid {accent_color}; }}
    QFrame#SidebarPanel QComboBox {{ padding: 7px 9px; }}
    QFrame#AttachmentChip {{ background: {colors['raised']}; border: 1px solid {colors['border']}; border-radius: 9px; }}
    QFrame#SectionDivider {{ background: {colors['border']}; max-height: 1px; min-height: 1px; border: none; }}
    QLabel {{ background: transparent; border: none; }}
    QLabel#BrandTitle {{ font-size: 15px; font-weight: 700; letter-spacing: .2px; color: {colors['text']}; }}
    QLabel#BrandSubtitle, QLabel#ShortcutHint {{ font-size: 11px; color: {colors['secondary']}; }}
    QLabel#SectionLabel {{ font-size: 10px; font-weight: 700; letter-spacing: 1px; color: {colors['muted']}; }}
    QLabel#StateBadge {{ background: {colors['raised']}; border: 1px solid {colors['border']}; border-radius: 8px; }}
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
    QTabBar::tab:hover {{ color: {colors['text']}; background: {colors['hover']}; }}
    QScrollBar:vertical {{ width: 7px; background: transparent; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {colors['border']}; border-radius: 3px; min-height: 24px; }}
    QProgressBar {{ background: {colors['raised']}; border: none; border-radius: 4px; height: 6px; text-align: center; }}
    QProgressBar::chunk {{ background: {accent_color}; border-radius: 4px; }}
    QCheckBox {{ spacing: 8px; }} QCheckBox::indicator {{ width: 16px; height: 16px; }}
    QToolTip {{ background: {colors['surface']}; color: {colors['text']}; border: 1px solid {colors['border']}; padding: 5px; }}
    """
