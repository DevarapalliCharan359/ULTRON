"""Quiet, polished ULTRON desktop theme tokens and Qt stylesheet."""

from __future__ import annotations

STATE_META: dict[str, dict[str, str]] = {
    "idle": {"label": "Ready", "accent": "#bd4650", "glow": "#bd4650", "badge": "READY"},
    "listening": {"label": "Listening", "accent": "#da626b", "glow": "#bd4650", "badge": "LISTENING"},
    "processing": {"label": "Processing", "accent": "#c94c56", "glow": "#a63742", "badge": "PROCESSING"},
    "thinking": {"label": "Thinking", "accent": "#cf535d", "glow": "#ad3b46", "badge": "THINKING"},
    "researching": {"label": "Researching", "accent": "#b84852", "glow": "#9b303a", "badge": "RESEARCHING"},
    "responding": {"label": "Responding", "accent": "#c64c56", "glow": "#ad3944", "badge": "RESPONDING"},
    "speaking": {"label": "Speaking", "accent": "#ec636c", "glow": "#b9404b", "badge": "SPEAKING"},
    "interrupted": {"label": "Interrupted", "accent": "#b8a2a4", "glow": "#77676a", "badge": "INTERRUPTED"},
    "executing": {"label": "Working", "accent": "#d27a69", "glow": "#a54840", "badge": "WORKING"},
    "success": {"label": "Complete", "accent": "#72b99a", "glow": "#72b99a", "badge": "COMPLETE"},
    "error": {"label": "Needs attention", "accent": "#e76a72", "glow": "#a8343e", "badge": "ERROR"},
}

_ACCENTS = {"crimson": "#b94752", "violet": "#a69aff", "blue": "#7da8f7", "green": "#72b99a"}

PERSONALITY_PRESENTATION = {
    "ultron_classic": ("Classic Gentleman", "#bd4650"),
    "friendly_companion": ("Friendly Companion", "#ba7375"),
    "executive_concise": ("Professional Assistant", "#a8adb4"),
    "witty_strategist": ("Playful Companion", "#c8848a"),
    "calm_mentor": ("Calm Mentor", "#ba9b86"),
}


def get_state_meta(state: str) -> dict[str, str]:
    return STATE_META.get((state or "idle").strip().lower(), STATE_META["idle"])


def build_ultron_stylesheet(theme: str = "dark", accent: str = "crimson") -> str:
    """Return the restrained desktop stylesheet in the selected appearance."""
    light = (theme or "dark").lower() == "light"
    accent_color = _ACCENTS.get((accent or "crimson").lower(), _ACCENTS["crimson"])
    colors = {
        "base": "#f4f3f2" if light else "#0b0d10",
        "side": "#ebeae9" if light else "#111419",
        "surface": "#ffffff" if light else "#161a1f",
        "raised": "#f1efee" if light else "#1d2228",
        "input": "#ffffff" if light else "#101419",
        "hover": "#e7e4e2" if light else "#272d34",
        "border": "#d7d4d2" if light else "#292f36",
        "text": "#242528" if light else "#e7e8ea",
        "secondary": "#5e6267" if light else "#a8adb4",
        "muted": "#777a7f" if light else "#747b83",
    }
    return f"""
    QMainWindow, QDialog, QWidget {{
        background-color: {colors['base']}; color: {colors['text']};
        font-family: "Segoe UI Variable", "Segoe UI"; font-size: 13px;
    }}
    QWidget#CentralRoot {{ background: {colors['base']}; }}
    QFrame#TopNavBar {{ background: {colors['base']}; border-bottom: 1px solid {colors['border']}; min-height: 58px; }}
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
    QLabel#BrandTitle {{ font-size: 15px; font-weight: 750; letter-spacing: 1.1px; color: {colors['text']}; }}
    QWidget#BrandMark {{ background: transparent; border: none; }}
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
    QPushButton#PrimaryBtn:hover {{ background: {accent_color}; border-color: #e07178; }}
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
    QListWidget::item:selected {{ background: {colors['raised']}; color: {colors['text']}; border-left: 3px solid {accent_color}; }}
    QTabWidget::pane {{ border: 1px solid {colors['border']}; border-radius: 10px; top: -1px; background: {colors['surface']}; }}
    QTabBar::tab {{ background: transparent; color: {colors['secondary']}; padding: 10px 13px; border: none; border-left: 2px solid transparent; text-align: left; }}
    QTabBar::tab:selected {{ color: {colors['text']}; background: {colors['raised']}; border-left: 3px solid {accent_color}; }}
    QTabBar::tab:hover {{ color: {colors['text']}; background: {colors['hover']}; }}
    QScrollBar:vertical {{ width: 7px; background: transparent; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {colors['border']}; border-radius: 3px; min-height: 24px; }}
    QProgressBar {{ background: {colors['raised']}; border: none; border-radius: 4px; height: 6px; text-align: center; }}
    QProgressBar::chunk {{ background: {accent_color}; border-radius: 4px; }}
    QCheckBox {{ spacing: 8px; }} QCheckBox::indicator {{ width: 16px; height: 16px; }}
    QToolTip {{ background: {colors['surface']}; color: {colors['text']}; border: 1px solid {colors['border']}; padding: 5px; }}
    """
