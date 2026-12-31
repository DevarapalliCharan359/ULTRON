"""Configuration management for ULTRON."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

def resolve_data_dir() -> Path:
    """Resolve ULTRON's writable data directory, honoring optional ULTRON_DATA_DIR for test isolation."""
    raw = (os.environ.get("ULTRON_DATA_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return Path.home() / ".ultron"


def is_unmanaged_temp_log(path: Path) -> bool:
    """Return True when path is under OS temp dir and outside an explicit ULTRON_DATA_DIR."""
    import tempfile

    try:
        resolved = path.resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        if not resolved.is_relative_to(temp_root):
            return False
        raw_env = (os.environ.get("ULTRON_DATA_DIR") or "").strip()
        if raw_env:
            env_root = Path(raw_env).expanduser().resolve()
            if resolved.is_relative_to(env_root):
                return False
        return True
    except (OSError, ValueError):
        return False


CONFIG_DIR = resolve_data_dir()
CONFIG_PATH = CONFIG_DIR / "config.json"
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "outputs"
DEFAULT_DB_PATH = CONFIG_DIR / "ultron.db"
DEFAULT_RAG_DB_PATH = CONFIG_DIR / "rag.db"
DEFAULT_LOGS_DIR = CONFIG_DIR / "logs"
DEFAULT_ALLOWED_DIRS: list[str] = [
    r"C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron",
]


def is_placeholder_secret(value: str | None) -> bool:
    """Return True when an API key value is empty or an unedited template placeholder."""
    clean = (value or "").strip()
    if not clean:
        return True
    low = clean.lower()
    return (
        "paste_your_" in low
        or low.startswith("your_")
        or low.endswith("_here")
        or low in {"changeme", "placeholder", "none", "null"}
    )


def load_dotenv_file(dotenv_path: Path) -> int:
    """Load KEY=VALUE entries from .env into os.environ without overwriting existing variables."""
    if not dotenv_path.is_file():
        return 0
    loaded = 0
    try:
        for raw in dotenv_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if not key or key in os.environ:
                continue
            os.environ[key] = val
            loaded += 1
    except OSError:
        return loaded
    return loaded


def validate_startup_ai_config(cfg: UltronConfig) -> dict[str, Any]:
    """Validate active AI provider key presence without exposing secret values."""
    prov = (cfg.ai.provider or "auto").strip().lower()
    if prov == "groq":
        raw_env = os.environ.get("GROQ_API_KEY", "")
        key = (cfg.ai.groq_api_key or "").strip()
        if not key or is_placeholder_secret(key):
            reason = (
                "GROQ_API_KEY still contains placeholder text in .env. Paste your real Groq API key into .env and restart ULTRON."
                if raw_env and is_placeholder_secret(raw_env)
                else "GROQ_API_KEY is missing. Add your Groq API key to .env (AI_PROVIDER=groq) and restart ULTRON."
            )
            return {"ok": False, "provider": "groq", "model": cfg.ai.groq_model, "message": reason}
        return {"ok": True, "provider": "groq", "model": cfg.ai.groq_model, "message": f"Groq configured ({cfg.ai.groq_model})."}
    if prov == "openai":
        key = (cfg.ai.openai_api_key or "").strip()
        if not key or is_placeholder_secret(key):
            return {"ok": False, "provider": "openai", "model": cfg.ai.openai_model, "message": "OPENAI_API_KEY is missing or placeholder."}
        return {"ok": True, "provider": "openai", "model": cfg.ai.openai_model, "message": f"OpenAI configured ({cfg.ai.openai_model})."}
    return {"ok": True, "provider": prov, "model": "", "message": f"Active provider: {prov}."}


@dataclass
class EmailConfig:
    """SMTP/IMAP configuration for the Email skill."""

    email_address: str = ""
    app_password: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993


@dataclass
class VoiceConfig:
    """Voice synthesis and recognition settings."""

    tts_enabled: bool = True
    speech_mode: str = "silent_by_default"  # silent_by_default | voice_chat_only | speak_all | explicit_only
    speech_length: str = "short"  # very_short | short | conversational
    voice_profile: str = "commanding_baritone"  # deep mature masculine licensed voice profile (no voice cloning)
    tts_backend: str = "auto"  # auto | system_speech | edge_tts
    edge_tts_voice: str = "en-US-GuyNeural"
    tts_rate: int = 1  # -10 to 10 for System.Speech
    pitch_bias_pct: int = 0  # -20 to 20, expressed with SSML/Edge TTS prosody
    use_ssml: bool = True
    stream_speech: bool = True
    voice_name: str = ""  # Empty = system default
    stt_backend: str = "auto"  # auto | system_speech | faster_whisper | transformers_whisper
    whisper_model: str = "openai/whisper-tiny.en"
    listen_timeout_sec: int = 6
    wake_word: str = "ultron"
    continuous_listening: bool = False
    input_device_id: int = -1  # -1 = Windows default microphone
    input_device_name: str = ""
    output_device_id: int = -1  # -1 = Windows default speaker
    output_device_name: str = ""


MODEL_ROLES: tuple[str, ...] = (
    "general",
    "reasoning",
    "programming",
    "research",
    "math",
    "vision",
    "creative",
)

DEFAULT_MODEL_TIERS: dict[str, dict[str, str]] = {
    "groq": {
        "fast": "openai/gpt-oss-120b",
        "smart": "openai/gpt-oss-120b",
        "coding": "openai/gpt-oss-120b",
        "deep": "openai/gpt-oss-120b",
    },
    "gemini": {
        "fast": "gemini-3.5-flash-lite",
        "smart": "gemini-3.5-flash-lite",
        "coding": "gemini-3.5-flash",
        "deep": "gemini-3.5-flash",
    },
    "claude": {
        "fast": "claude-3-5-haiku-latest",
        "smart": "claude-sonnet-4-5",
        "coding": "claude-sonnet-4-5",
        "deep": "claude-sonnet-4-5",
    },
    "openai": {
        "fast": "gpt-4o-mini",
        "smart": "gpt-4o-mini",
        "coding": "gpt-4o",
        "deep": "gpt-4o",
    },
    "ollama": {
        "fast": "qwen2.5-coder:7b",
        "smart": "qwen2.5-coder:7b",
        "coding": "qwen2.5-coder:7b",
        "deep": "qwen2.5-coder:7b",
    },
}


@dataclass
class AIConfig:
    """Centralized LLM, Transformers, and RAG backend configuration."""

    provider: str = "auto"  # auto | groq | claude | gemini | openai | ollama | transformers | offline
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-120b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    anthropic_api_key: str = ""
    claude_model: str = "claude-sonnet-4-5"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5-coder:7b"
    transformers_model: str = "Qwen/Qwen2.5-0.5B-Instruct"
    transformers_embed_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    model_profiles: dict[str, dict[str, str]] = field(default_factory=dict)
    role_models: dict[str, str] = field(default_factory=dict)
    allow_model_fallback: bool = True
    allow_provider_fallback: bool = False
    fallback_provider: str = ""
    failover_chain: list[str] = field(default_factory=list)  # Opt-in ordered failover, e.g. ["gemini", "openai"]
    failover_on_statuses: list[int] = field(default_factory=lambda: [429, 404])
    disclose_model_fallback: bool = True
    output_token_limits: dict[str, int] = field(default_factory=dict)
    max_output_tokens: int = 0  # 0 = provider-safe default cap
    tier_max_tokens: dict[str, int] = field(
        default_factory=lambda: {"fast": 512, "normal": 2048, "coding": 4096, "deep": 4096}
    )
    rate_limit_rpm: int = 28
    rate_limit_tpm: int = 12000
    auto_verify_code: bool = False  # Opt-in automatic sandbox execution for self-generated Python tests
    code_verify_timeout_sec: int = 10
    stream_connect_timeout_sec: int = 10
    stream_read_timeout_sec: int = 90
    auto_continue_truncated: bool = True
    max_continuation_attempts: int = 3
    use_rag_by_default: bool = True
    rag_top_k: int = 4
    learning_top_k: int = 5
    learning_min_score: float = 0.14
    behaviour_mode: str = "ultron_classic"  # ultron_classic | friendly_companion | executive_concise | witty_strategist | calm_mentor


@dataclass
class WebConfig:
    """Secure internet access controls."""

    enabled: bool = True
    https_only: bool = True
    allow_private_network: bool = False
    use_edge_profile: bool = True
    edge_profile_path: str = r"C:\Users\DEVARAPALLI CHARAN\AppData\Local\Microsoft\Edge\User Data\Default"
    edge_executable: str = ""
    max_response_bytes: int = 5 * 1024 * 1024
    max_download_bytes: int = 100 * 1024 * 1024
    timeout_sec: int = 15
    allowed_domains: list[str] = field(default_factory=list)
    blocked_domains: list[str] = field(default_factory=list)


@dataclass
class ButlerConfig:
    """AI Butler workspace, memory, tray, hotkey, and project preferences."""

    active_project: str = ""
    db_path: str = str(DEFAULT_DB_PATH)
    rag_db_path: str = str(DEFAULT_RAG_DB_PATH)
    minimize_to_tray: bool = True
    hotkey: str = "Ctrl+Alt+U"
    proactive_alerts: bool = True
    ipc_port: int = 51789
    compact_on_hotkey: bool = False
    auto_watch_downloads: bool = False


@dataclass
class MCPConfig:
    """Model Context Protocol (MCP) server registry."""

    enabled: bool = True
    servers: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class AppearanceConfig:
    """Persistent presentation preferences for the desktop and chat canvas."""

    theme: str = "dark"  # dark | light
    accent: str = "crimson"  # crimson | violet | blue | green
    reduced_motion: bool = False
    compact_sidebar: bool = False
    avatar_visible: bool = True
    voice_visualization: bool = True
    avatar_pointer_attention: bool = True
    avatar_motion_intensity: str = "balanced"  # subtle | balanced | expressive
    visual_quality: str = "balanced"  # performance | balanced


@dataclass
class CalendarConfig:
    """Credential-safe calendar adapter configuration (local ICS or optional Google Calendar env token)."""

    enabled: bool = False
    provider: str = "none"  # none | ics | google_calendar
    ics_path: str = ""
    google_token_env: str = "GOOGLE_CALENDAR_TOKEN"
    google_calendar_id: str = "primary"


@dataclass
class AwarenessConfig:
    """Configurable environment awareness, proactive alerts, and visual permission flags."""

    enabled: bool = True
    proactive_enabled: bool = False
    cpu_warn_pct: float = 90.0
    ram_warn_pct: float = 88.0
    disk_min_gb: float = 10.0
    allow_screen_capture: bool = False
    allow_webcam_capture: bool = False


@dataclass
class FilesystemConfig:
    """Permission-gated local Windows filesystem access configuration (read-only by default)."""

    enabled: bool = True
    read_only: bool = True
    allowed_directories: list[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_DIRS))
    max_file_bytes: int = 2 * 1024 * 1024
    max_read_chars: int = 12000
    max_list_entries: int = 200
    max_search_results: int = 60
    max_analyze_files: int = 120
    confirm_writes: bool = True


@dataclass
class UltronConfig:
    """Root application configuration."""

    user_name: str = "Sir"
    output_dir: str = str(DEFAULT_OUTPUT_DIR)
    require_confirmation: bool = True
    ai: AIConfig = field(default_factory=AIConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    email: EmailConfig = field(default_factory=EmailConfig)
    web: WebConfig = field(default_factory=WebConfig)
    butler: ButlerConfig = field(default_factory=ButlerConfig)
    mcp: MCPConfig = field(default_factory=MCPConfig)
    appearance: AppearanceConfig = field(default_factory=AppearanceConfig)
    awareness: AwarenessConfig = field(default_factory=AwarenessConfig)
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    filesystem: FilesystemConfig = field(default_factory=FilesystemConfig)


def _merge_dataclass(cls: type, data: Any) -> Any:
    if not isinstance(data, dict):
        return cls()
    valid_fields = {f.name for f in fields(cls)}
    defaults = asdict(cls())
    valid: dict[str, Any] = {}
    for k, v in data.items():
        if k not in valid_fields:
            continue
        if v is None and defaults.get(k) is not None:
            valid[k] = defaults[k]
        else:
            valid[k] = v
    return cls(**valid)


def load_config(path: Path = CONFIG_PATH) -> UltronConfig:
    """Load configuration from JSON and environment variables."""
    cfg = UltronConfig()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.user_name = str(raw.get("user_name") or cfg.user_name).strip() or "Sir"
                cfg.output_dir = str(raw.get("output_dir") or cfg.output_dir)
                if isinstance(raw.get("require_confirmation"), bool):
                    cfg.require_confirmation = raw["require_confirmation"]
                cfg.ai = _merge_dataclass(AIConfig, raw.get("ai"))
                if (cfg.ai.gemini_model or "").strip() in {
                    "",
                    "gemini-1.5-flash",
                    "gemini-2.0-flash",
                    "gemini-2.5-flash",
                }:
                    cfg.ai.gemini_model = "gemini-3.5-flash-lite"
                cfg.voice = _merge_dataclass(VoiceConfig, raw.get("voice"))
                if cfg.voice.edge_tts_voice in {
                    "en-US-AndrewMultilingualNeural",
                    "en-GB-RyanNeural",
                }:
                    # Migrate legacy default voices to the US masculine baritone default.
                    cfg.voice.edge_tts_voice = "en-US-GuyNeural"
                if (cfg.voice.speech_mode or "").strip().lower() not in {
                    "silent_by_default",
                    "voice_chat_only",
                    "speak_all",
                    "explicit_only",
                }:
                    cfg.voice.speech_mode = "silent_by_default"
                if (cfg.voice.speech_length or "").strip().lower() not in {
                    "very_short",
                    "short",
                    "conversational",
                }:
                    cfg.voice.speech_length = "short"
                cfg.email = _merge_dataclass(EmailConfig, raw.get("email"))
                cfg.web = _merge_dataclass(WebConfig, raw.get("web"))
                cfg.butler = _merge_dataclass(ButlerConfig, raw.get("butler"))
                cfg.mcp = _merge_dataclass(MCPConfig, raw.get("mcp"))
                cfg.appearance = _merge_dataclass(AppearanceConfig, raw.get("appearance"))
                cfg.awareness = _merge_dataclass(AwarenessConfig, raw.get("awareness"))
                cfg.calendar = _merge_dataclass(CalendarConfig, raw.get("calendar"))
                cfg.filesystem = _merge_dataclass(FilesystemConfig, raw.get("filesystem"))
        except (OSError, ValueError, TypeError):
            pass

    cfg.ai.rag_top_k = max(1, min(50, int(cfg.ai.rag_top_k or 4)))
    if not isinstance(cfg.ai.failover_chain, list):
        cfg.ai.failover_chain = []
    cfg.ai.failover_chain = [
        str(p).strip().lower()
        for p in cfg.ai.failover_chain
        if str(p).strip().lower() in {"groq", "claude", "gemini", "openai", "ollama"}
    ]
    if not isinstance(cfg.ai.failover_on_statuses, list) or not cfg.ai.failover_on_statuses:
        cfg.ai.failover_on_statuses = [429, 404]
    else:
        parsed_codes: list[int] = []
        for code in cfg.ai.failover_on_statuses:
            try:
                ci = int(code)
                if 400 <= ci <= 599 and ci not in parsed_codes:
                    parsed_codes.append(ci)
            except (TypeError, ValueError):
                continue
        cfg.ai.failover_on_statuses = parsed_codes or [429, 404]
    if not isinstance(cfg.filesystem.allowed_directories, list):
        cfg.filesystem.allowed_directories = list(DEFAULT_ALLOWED_DIRS)
    cfg.filesystem.allowed_directories = [
        str(d).strip() for d in cfg.filesystem.allowed_directories if str(d).strip()
    ]
    cfg.filesystem.max_file_bytes = max(16 * 1024, min(25 * 1024 * 1024, int(cfg.filesystem.max_file_bytes or 2 * 1024 * 1024)))
    cfg.filesystem.max_read_chars = max(1000, min(64000, int(cfg.filesystem.max_read_chars or 12000)))
    cfg.filesystem.max_list_entries = max(10, min(1000, int(cfg.filesystem.max_list_entries or 200)))
    cfg.filesystem.max_search_results = max(5, min(300, int(cfg.filesystem.max_search_results or 60)))
    cfg.filesystem.max_analyze_files = max(10, min(500, int(cfg.filesystem.max_analyze_files or 120)))
    if not str(cfg.ai.ollama_url).strip():
        cfg.ai.ollama_url = AIConfig.ollama_url
    cfg.web.timeout_sec = max(1, min(120, int(cfg.web.timeout_sec or 15)))
    cfg.web.max_response_bytes = max(1024, int(cfg.web.max_response_bytes or 5 * 1024 * 1024))
    cfg.web.max_download_bytes = max(1024, int(cfg.web.max_download_bytes or 100 * 1024 * 1024))
    try:
        ipc_raw = int(cfg.butler.ipc_port or 0)
    except (ValueError, TypeError):
        ipc_raw = 51789
    cfg.butler.ipc_port = ipc_raw if 1024 <= ipc_raw <= 65535 else 51789

    # Decrypt DPAPI-protected credentials cleanly into memory
    from ultron.core.secrets import unprotect_secret

    cfg.ai.groq_api_key = unprotect_secret(cfg.ai.groq_api_key)
    cfg.ai.gemini_api_key = unprotect_secret(cfg.ai.gemini_api_key)
    cfg.ai.anthropic_api_key = unprotect_secret(cfg.ai.anthropic_api_key)
    cfg.ai.openai_api_key = unprotect_secret(cfg.ai.openai_api_key)
    cfg.email.app_password = unprotect_secret(cfg.email.app_password)

    # Load project-root .env securely without overwriting already-set environment variables
    load_dotenv_file(Path(__file__).resolve().parent.parent / ".env")

    # Environment overrides (AI_PROVIDER / AI_MODEL / API keys)
    env_provider = (os.environ.get("AI_PROVIDER") or "").strip().lower()
    if env_provider in {"auto", "groq", "claude", "gemini", "openai", "ollama", "transformers", "offline"}:
        cfg.ai.provider = env_provider
    env_model = (os.environ.get("AI_MODEL") or "").strip()
    env_groq = (os.environ.get("GROQ_API_KEY") or "").strip()
    if env_groq and not is_placeholder_secret(env_groq):
        cfg.ai.groq_api_key = env_groq
    if env_model:
        if cfg.ai.provider == "groq":
            cfg.ai.groq_model = env_model
        elif cfg.ai.provider == "openai":
            cfg.ai.openai_model = env_model
        elif cfg.ai.provider == "gemini":
            cfg.ai.gemini_model = env_model
        elif cfg.ai.provider == "claude":
            cfg.ai.claude_model = env_model
    env_gemini = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if env_gemini and not cfg.ai.gemini_api_key and not is_placeholder_secret(env_gemini):
        cfg.ai.gemini_api_key = env_gemini
    env_claude = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_API_KEY")
    if env_claude and not cfg.ai.anthropic_api_key and not is_placeholder_secret(env_claude):
        cfg.ai.anthropic_api_key = env_claude
    env_openai = os.environ.get("OPENAI_API_KEY")
    if env_openai and not cfg.ai.openai_api_key and not is_placeholder_secret(env_openai):
        cfg.ai.openai_api_key = env_openai
    env_openai_model = (os.environ.get("OPENAI_MODEL") or "").strip()
    if env_openai_model and cfg.ai.provider == "openai":
        cfg.ai.openai_model = env_openai_model
    if os.environ.get("ULTRON_EMAIL") and not cfg.email.email_address:
        cfg.email.email_address = os.environ["ULTRON_EMAIL"]
    if os.environ.get("ULTRON_EMAIL_PASSWORD") and not cfg.email.app_password:
        cfg.email.app_password = os.environ["ULTRON_EMAIL_PASSWORD"]

    Path(cfg.output_dir).mkdir(parents=True, exist_ok=True)
    Path(cfg.butler.db_path).parent.mkdir(parents=True, exist_ok=True)
    Path(cfg.butler.rag_db_path).parent.mkdir(parents=True, exist_ok=True)
    return cfg


def save_config(cfg: UltronConfig, path: Path = CONFIG_PATH) -> None:
    """Persist configuration to JSON with Windows DPAPI protection for API keys & passwords."""
    from ultron.core.secrets import protect_secret

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    ai_sec = payload.get("ai")
    if isinstance(ai_sec, dict):
        for k in ("groq_api_key", "gemini_api_key", "anthropic_api_key", "openai_api_key"):
            if ai_sec.get(k):
                ai_sec[k] = protect_secret(str(ai_sec[k]))
    email_sec = payload.get("email")
    if isinstance(email_sec, dict) and email_sec.get("app_password"):
        email_sec["app_password"] = protect_secret(str(email_sec["app_password"]))
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
