"""Modern dark-glass conversational chat canvas powered by QtWebEngine + QWebChannel."""

from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QWidget

_WEB_ASSETS_DIR = Path(__file__).resolve().with_name("assets") / "web"

_FENCE_RE = re.compile(r"```([^\n`]*)\r?\n(.*?)```", re.DOTALL)

_CODE_KEYWORDS = {
    "False", "None", "True", "and", "as", "assert", "async", "await", "break",
    "class", "continue", "def", "del", "elif", "else", "except", "finally",
    "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal",
    "not", "or", "pass", "raise", "return", "try", "while", "with", "yield",
    "const", "let", "var", "function", "export", "default", "interface", "type",
    "public", "private", "static", "void", "int", "float", "str", "bool", "null",
    "true", "false", "fn", "struct", "impl", "enum", "match", "select", "where",
}

_TOKEN_RE = re.compile(
    r"(#[^\n]*|//[^\n]*|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)"
)


def _highlight_code(code: str, lang: str = "") -> str:
    """Apply lightweight offline syntax highlighting on raw code and return safe HTML."""
    out: list[str] = []
    pos = 0
    for m in _TOKEN_RE.finditer(code):
        if m.start() > pos:
            out.append(html.escape(code[pos:m.start()]))
        tok = m.group(0)
        esc = html.escape(tok)
        if tok.startswith("#") or tok.startswith("//"):
            out.append(f'<span class="tok-cmt">{esc}</span>')
        elif tok.startswith(('"', "'")):
            out.append(f'<span class="tok-str">{esc}</span>')
        elif tok[0].isdigit():
            out.append(f'<span class="tok-num">{esc}</span>')
        elif tok in _CODE_KEYWORDS:
            out.append(f'<span class="tok-kw">{esc}</span>')
        else:
            out.append(esc)
        pos = m.end()
    if pos < len(code):
        out.append(html.escape(code[pos:]))
    return "".join(out)


_INLINE_TOKEN_RE = re.compile(
    r"`([^`\n]+)`"
    r"|\[([^\]]+)\]\((https?://[^\s)]+)\)"
    r"|(https?://[^\s<>\"\']+)"
)


def _apply_emphasis(escaped_plain: str) -> str:
    """Apply bold and italic tags safely on already HTML-escaped plain text."""
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped_plain)
    return re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", out)


def _format_inline(text: str) -> str:
    """Render inline code, safe http(s) links, and emphasis with single-pass HTML escaping."""
    stashed: list[str] = []
    parts: list[str] = []
    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            parts.append(html.escape(text[pos:m.start()], quote=False))
        tok_idx = len(stashed)
        if m.group(1) is not None:
            stashed.append(f'<code class="inline-code">{html.escape(m.group(1), quote=False)}</code>')
            parts.append(f"\x00I{tok_idx}\x00")
        elif m.group(2) is not None and m.group(3) is not None:
            label, url = m.group(2), m.group(3)
            safe_href = html.escape(url, quote=True)
            stashed.append(f'<a href="{safe_href}">{_apply_emphasis(html.escape(label, quote=False))}</a>')
            parts.append(f"\x00I{tok_idx}\x00")
        elif m.group(4) is not None:
            raw_url = m.group(4)
            clean_url = raw_url.rstrip(".,;:)>]")
            trailing = raw_url[len(clean_url):]
            safe_href = html.escape(clean_url, quote=True)
            stashed.append(f'<a href="{safe_href}">{html.escape(clean_url, quote=False)}</a>')
            parts.append(f"\x00I{tok_idx}\x00")
            if trailing:
                parts.append(html.escape(trailing, quote=False))
        pos = m.end()
    if pos < len(text):
        parts.append(html.escape(text[pos:], quote=False))

    combined = _apply_emphasis("".join(parts))
    for idx, tok_html in enumerate(stashed):
        combined = combined.replace(f"\x00I{idx}\x00", tok_html)
    return combined


def _parse_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _is_table_sep(line: str) -> bool:
    stripped = line.strip()
    if "|" not in stripped:
        return False
    cells = _parse_table_row(stripped)
    return bool(cells) and all(bool(re.fullmatch(r":?-{2,}:?", c)) for c in cells)


def render_rich_markdown(text: str, highlight_code: bool = True) -> str:
    """Render Markdown (headings, lists, tables, blockquotes, syntax-highlighted code) safely to HTML."""
    src = text or ""
    code_blocks: list[str] = []

    def _extract_fence(m: re.Match[str]) -> str:
        lang = (m.group(1) or "code").strip() or "code"
        raw_code = m.group(2)
        lang_clean = re.sub(r"[^A-Za-z0-9_+.-]", "", lang)[:24] or "code"
        body_code = _highlight_code(raw_code, lang_clean) if highlight_code else html.escape(raw_code, quote=False)
        block_html = (
            '<div class="code-card">'
            '<div class="code-head">'
            f'<span class="code-lang">{html.escape(lang_clean.upper())}</span>'
            '<button class="copy-code-btn" onclick="window.ultronCopyCode(this)">Copy</button>'
            "</div>"
            f'<pre class="code-pre"><code>{body_code}</code></pre>'
            "</div>"
        )
        idx = len(code_blocks)
        code_blocks.append(block_html)
        return f"\n\x00BLOCK{idx}\x00\n"

    placeholder_text = _FENCE_RE.sub(_extract_fence, src)
    lines = placeholder_text.splitlines()
    blocks: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        block_match = re.fullmatch(r"\x00BLOCK(\d+)\x00", stripped)
        if block_match:
            blocks.append(code_blocks[int(block_match.group(1))])
            i += 1
            continue

        if re.fullmatch(r"[-*_]{3,}", stripped):
            blocks.append('<hr class="md-hr"/>')
            i += 1
            continue

        # Headings
        h_match = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if h_match:
            level = len(h_match.group(1))
            blocks.append(f"<h{level}>{_format_inline(h_match.group(2))}</h{level}>")
            i += 1
            continue

        # Markdown Table
        if "|" in stripped and i + 1 < n and _is_table_sep(lines[i + 1]):
            headers = _parse_table_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                rows.append(_parse_table_row(lines[i]))
                i += 1
            th_html = "".join(f"<th>{_format_inline(h)}</th>" for h in headers)
            tr_html_parts = []
            for row in rows:
                padded = row + [""] * max(0, len(headers) - len(row))
                tds = "".join(f"<td>{_format_inline(c)}</td>" for c in padded[:len(headers)])
                tr_html_parts.append(f"<tr>{tds}</tr>")
            blocks.append(
                '<div class="table-wrap"><table class="md-table">'
                f"<thead><tr>{th_html}</tr></thead>"
                f'<tbody>{"".join(tr_html_parts)}</tbody>'
                "</table></div>"
            )
            continue

        # Blockquote
        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append(f"<blockquote>{'<br/>'.join(_format_inline(q) for q in q_lines)}</blockquote>")
            continue

        # Unordered list
        if re.match(r"^[-*•]\s+", stripped):
            items: list[str] = []
            while i < n and re.match(r"^[-*•]\s+", lines[i].strip()):
                item_txt = re.sub(r"^[-*•]\s+", "", lines[i].strip())
                items.append(f"<li>{_format_inline(item_txt)}</li>")
                i += 1
            blocks.append(f'<ul class="md-list">{"".join(items)}</ul>')
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                item_txt = re.sub(r"^\d+\.\s+", "", lines[i].strip())
                items.append(f"<li>{_format_inline(item_txt)}</li>")
                i += 1
            blocks.append(f'<ol class="md-list">{"".join(items)}</ol>')
            continue

        # Paragraph
        p_lines: list[str] = []
        while i < n:
            cur = lines[i].strip()
            if (
                not cur
                or re.fullmatch(r"\x00BLOCK\d+\x00", cur)
                or re.match(r"^(#{1,4})\s+", cur)
                or re.match(r"^[-*•]\s+", cur)
                or re.match(r"^\d+\.\s+", cur)
                or cur.startswith(">")
                or re.fullmatch(r"[-*_]{3,}", cur)
                or ("|" in cur and i + 1 < n and _is_table_sep(lines[i + 1]))
            ):
                break
            p_lines.append(_format_inline(lines[i]))
            i += 1
        blocks.append(f"<p>{'<br/>'.join(p_lines)}</p>")

    out = "".join(blocks)
    if not out:
        return "<p></p>"
    return out


_CHAT_PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<style>
  :root {
    --bg-base: #070b14;
    --bg-card: rgba(14, 22, 40, 0.78);
    --bg-user: rgba(30, 64, 175, 0.24);
    --border-subtle: rgba(148, 163, 184, 0.14);
    --border-cyan: rgba(56, 189, 248, 0.28);
    --text-main: #f1f5f9;
    --text-dim: #94a3b8;
    --text-muted: #64748b;
    --cyan: #38bdf8;
    --blue: #3b82f6;
    --crimson: #ef4444;
    --emerald: #10b981;
  }

  * { box-sizing: border-box; }

  html {
    margin: 0;
    padding: 0;
    width: 100%;
    background: #070b14;
  }

  body {
    margin: 0;
    padding: 0;
    width: 100%;
    min-height: 100vh;
    background: #070b14;
    color: var(--text-main);
    font-family: "Segoe UI Variable", "Segoe UI", "Inter", system-ui, sans-serif;
    font-size: 13.5px;
    line-height: 1.62;
    overflow-x: hidden;
    position: relative;
  }

  /* Dynamic reactive neural backdrop (GPU composited, paused when inactive) */
  #ambient-aura {
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 0;
    background:
      radial-gradient(680px 360px at 50% -6%, rgba(56, 189, 248, 0.11), transparent 70%),
      radial-gradient(480px 320px at 85% 95%, rgba(239, 68, 68, 0.05), transparent 72%);
    transition: opacity 0.45s ease, filter 0.55s ease;
    animation: auraBreathe 7s ease-in-out infinite;
  }
  body[data-state="listening"] #ambient-aura {
    background:
      radial-gradient(720px 380px at 50% 0%, rgba(34, 211, 238, 0.17), transparent 70%),
      radial-gradient(500px 320px at 50% 100%, rgba(16, 185, 129, 0.08), transparent 72%);
  }
  body[data-state="thinking"] #ambient-aura,
  body[data-state="responding"] #ambient-aura {
    background:
      radial-gradient(740px 400px at 50% -4%, rgba(59, 130, 246, 0.18), transparent 70%),
      radial-gradient(520px 340px at 20% 80%, rgba(56, 189, 248, 0.08), transparent 72%);
  }
  body[data-state="speaking"] #ambient-aura {
    background:
      radial-gradient(720px 380px at 50% -2%, rgba(167, 139, 250, 0.18), transparent 70%),
      radial-gradient(520px 320px at 50% 95%, rgba(56, 189, 248, 0.10), transparent 72%);
  }
  body[data-state="executing"] #ambient-aura {
    background: radial-gradient(720px 380px at 50% -4%, rgba(245, 158, 11, 0.15), transparent 70%);
  }
  body[data-state="success"] #ambient-aura {
    background: radial-gradient(740px 390px at 50% 0%, rgba(16, 185, 129, 0.19), transparent 70%);
  }
  body[data-state="error"] #ambient-aura {
    background: radial-gradient(740px 390px at 50% 0%, rgba(239, 68, 68, 0.18), transparent 70%);
  }

  #ambient-grid {
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 0;
    opacity: 0.24;
    background-image:
      linear-gradient(rgba(56, 189, 248, 0.045) 1px, transparent 1px),
      linear-gradient(90deg, rgba(56, 189, 248, 0.045) 1px, transparent 1px);
    background-size: 46px 46px;
    mask-image: radial-gradient(circle at 50% 35%, #000 18%, transparent 82%);
    -webkit-mask-image: radial-gradient(circle at 50% 35%, #000 18%, transparent 82%);
  }
  #state-fx-canvas {
    position: fixed;
    inset: 0;
    z-index: 0;
    pointer-events: none;
    mix-blend-mode: screen;
    opacity: 0.86;
  }
  body[data-state="thinking"] #ambient-grid,
  body[data-state="responding"] #ambient-grid,
  body[data-state="executing"] #ambient-grid {
    opacity: 0.42;
    animation: gridDrift 10s linear infinite;
  }

  #viewport {
    position: relative;
    z-index: 1;
    width: 100%;
    max-width: 860px;
    margin: 0 auto;
    padding: 18px 20px 32px 20px;
    min-height: 100%;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  #viewport.session-fade {
    animation: sessionFadeIn 0.22s cubic-bezier(0.22, 1, 0.36, 1) both;
  }

  ::-webkit-scrollbar { width: 6px; height: 6px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, 0.22); border-radius: 3px; }
  ::-webkit-scrollbar-thumb:hover { background: rgba(56, 189, 248, 0.45); }

  /* Empty Welcome Hero */
  #welcome-hero {
    margin: auto 0;
    padding: 28px 26px 24px 26px;
    border-radius: 22px;
    background: linear-gradient(155deg, rgba(15, 23, 42, 0.78), rgba(8, 13, 25, 0.90));
    border: 1px solid rgba(56, 189, 248, 0.20);
    box-shadow: 0 22px 54px rgba(0, 0, 0, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.05);
    animation: fadeSlideUp 0.28s cubic-bezier(0.22, 1, 0.36, 1) both;
    text-align: center;
  }
  #hero-core-stage {
    display: flex;
    justify-content: center;
    margin-bottom: 10px;
  }
  #hero-core-svg {
    width: 108px;
    height: 108px;
    filter: drop-shadow(0 0 18px rgba(56, 189, 248, 0.28));
  }
  #neural-lobby {
    display: none;
    position: relative;
    flex: 1 0 270px;
    min-height: 270px;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 7px;
    text-align: center;
    animation: coreLobbyRise 0.68s cubic-bezier(0.2, 0.8, 0.2, 1) both;
  }
  #neural-lobby::before {
    content: "";
    position: absolute;
    width: 250px;
    height: 210px;
    border-radius: 50%;
    background: radial-gradient(ellipse, rgba(14, 165, 233, 0.13), rgba(56, 189, 248, 0.035) 48%, transparent 73%);
    filter: blur(8px);
    animation: auraBreathe 5s ease-in-out infinite;
    pointer-events: none;
  }
  body.show-neural-lobby #neural-lobby { display: flex; }
  body.has-user-message #neural-lobby { display: none; }
  #lobby-core-stage {
    position: relative;
    width: 168px;
    height: 168px;
    display: grid;
    place-items: center;
    z-index: 1;
  }
  #lobby-core-stage::before,
  #lobby-core-stage::after {
    content: "";
    position: absolute;
    border-radius: 50%;
    border: 1px solid rgba(56, 189, 248, 0.16);
    animation: haloPing 3.2s ease-out infinite;
    pointer-events: none;
  }
  #lobby-core-stage::before { inset: 9px; animation-delay: 1.55s; }
  #lobby-core-stage::after { inset: 0; }
  #lobby-core-svg {
    width: 154px;
    height: 154px;
    overflow: visible;
    filter: drop-shadow(0 0 22px rgba(56, 189, 248, 0.30));
  }
  .lobby-kicker {
    position: relative;
    z-index: 1;
    margin-top: 2px;
    color: #7dd3fc;
    font-size: 10px;
    font-weight: 750;
    letter-spacing: 2.8px;
  }
  .lobby-caption {
    position: relative;
    z-index: 1;
    color: rgba(148, 163, 184, 0.72);
    font-size: 11px;
    letter-spacing: 0.5px;
  }
  @keyframes coreLobbyRise {
    from { opacity: 0; transform: translateY(14px) scale(0.97); }
    to { opacity: 1; transform: translateY(0) scale(1); }
  }
  .hc-r1 { transform-origin: 60px 60px; animation: heroSpin 18s linear infinite; }
  .hc-r2 { transform-origin: 60px 60px; animation: heroSpinRev 11s linear infinite; }
  .hc-eye { transform-origin: 60px 60px; animation: coreBreathe 3.8s ease-in-out infinite; }
  .hc-halo { transform-origin: 60px 60px; animation: haloPing 2.8s ease-out infinite; }
  body[data-state="thinking"] .hc-r1,
  body[data-state="responding"] .hc-r1 { animation-duration: 2.6s; stroke: #60a5fa; }
  body[data-state="thinking"] .hc-r2 { animation-duration: 1.55s; stroke: #38bdf8; stroke-dasharray: 5 7; }
  body[data-state="thinking"] .hc-eye { animation-duration: 1.1s; fill: #60a5fa; }
  body[data-state="listening"] .hc-r1 { animation-duration: 5.2s; stroke: #22d3ee; stroke-dasharray: 6 5 2 5; }
  body[data-state="listening"] .hc-r2 { animation-duration: 3.4s; stroke: #10b981; }
  body[data-state="listening"] .hc-halo { animation-duration: 1.1s; stroke: #22d3ee; }
  body[data-state="responding"] .hc-r2 { animation-duration: 3.2s; stroke: #3b82f6; }
  body[data-state="speaking"] .hc-r1 { animation-duration: 3.2s; stroke: #a78bfa; }
  body[data-state="speaking"] .hc-r2 { animation-duration: 2.4s; stroke: #38bdf8; }
  body[data-state="speaking"] .hc-eye { animation: none; transform: scale(var(--audio-scale, 1)); fill: #a78bfa; }
  body[data-state="executing"] .hc-r1 { animation-duration: 1.9s; stroke: #f59e0b; stroke-dasharray: 3 4 14 6; }
  body[data-state="executing"] .hc-r2 { animation-duration: 2.7s; stroke: #38bdf8; }
  body[data-state="success"] .hc-r1 { stroke: #10b981; }
  body[data-state="success"] .hc-r2 { stroke: #34d399; }
  body[data-state="success"] .hc-eye { fill: #10b981; }
  body[data-state="error"] .hc-r1 { stroke: #ef4444; animation-duration: 3.8s; }
  body[data-state="error"] .hc-r2 { stroke: #f97316; animation-duration: 2.5s; }
  body[data-state="error"] .hc-eye { fill: #ef4444; }
  body[data-state="listening"] #lobby-core-stage::before { border-color: rgba(34, 211, 238, 0.38); animation-duration: 1.4s; }
  body[data-state="thinking"] #lobby-core-stage::after { border-color: rgba(96, 165, 250, 0.36); animation-duration: 2.0s; }
  body[data-state="executing"] #lobby-core-stage::before { border-color: rgba(245, 158, 11, 0.34); animation-duration: 1.6s; }
  body[data-state="success"] #lobby-core-stage::after { border-color: rgba(16, 185, 129, 0.42); }
  body[data-state="error"] #lobby-core-stage::before { border-color: rgba(239, 68, 68, 0.42); animation-duration: 1.5s; }
  .lobby-caption { transition: color 0.32s ease, letter-spacing 0.32s ease; }
  body[data-state="listening"] .lobby-caption { color: #67e8f9; }
  body[data-state="thinking"] .lobby-caption,
  body[data-state="responding"] .lobby-caption { color: #93c5fd; }
  body[data-state="speaking"] .lobby-caption { color: #c4b5fd; }
  body[data-state="executing"] .lobby-caption { color: #fcd34d; }
  body[data-state="success"] .lobby-caption { color: #6ee7b7; }
  body[data-state="error"] .lobby-caption { color: #fca5a5; }
  .hero-grid { text-align: left; }

  .hero-eyebrow {
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 2px;
    color: var(--cyan);
    text-transform: uppercase;
    margin-bottom: 6px;
  }

  .hero-title {
    font-size: 21px;
    font-weight: 700;
    margin: 0 0 8px 0;
    background: linear-gradient(90deg, #f8fafc, #7dd3fc);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }

  .hero-sub {
    color: var(--text-dim);
    margin: 0 0 18px 0;
    font-size: 13px;
  }

  .hero-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  @media (max-width: 520px) {
    .hero-grid {
      grid-template-columns: 1fr;
    }
    #neural-lobby { flex-basis: 220px; min-height: 220px; }
    #lobby-core-stage { width: 140px; height: 140px; }
    #lobby-core-svg { width: 130px; height: 130px; }
  }

  .hero-card {
    text-align: left;
    background: rgba(15, 23, 42, 0.65);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 13px;
    padding: 12px 13px;
    color: var(--text-main);
    cursor: pointer;
    transition: transform 0.16s ease, border-color 0.16s ease, background 0.16s ease;
    font-family: inherit;
  }

  .hero-card:hover {
    transform: translateY(-2px);
    border-color: rgba(56, 189, 248, 0.45);
    background: rgba(30, 41, 59, 0.72);
  }

  .hero-card-title {
    font-weight: 650;
    font-size: 12.5px;
    color: #e0f2fe;
    margin-bottom: 3px;
  }

  .hero-card-desc {
    font-size: 11.5px;
    color: var(--text-dim);
    line-height: 1.4;
  }

  /* Message Rows */
  .msg-row {
    display: flex;
    width: 100%;
    position: relative;
  }

  .msg-row.user {
    justify-content: flex-end;
    animation: msgSlideRight 0.24s cubic-bezier(0.22, 1, 0.36, 1) both;
  }

  .msg-row.ultron {
    justify-content: flex-start;
    animation: msgSlideLeft 0.26s cubic-bezier(0.22, 1, 0.36, 1) both;
  }
  body.animation-engine-ready .msg-row.user,
  body.animation-engine-ready .msg-row.ultron,
  body.animation-engine-ready #welcome-hero { animation: none; }

  .msg-bubble {
    position: relative;
    max-width: 84%;
    border-radius: 16px;
    padding: 12px 16px;
    border: 1px solid var(--border-subtle);
    transition: border-color 0.18s ease, box-shadow 0.18s ease;
  }

  .msg-row.user .msg-bubble {
    background: linear-gradient(145deg, rgba(30, 64, 175, 0.30), rgba(14, 116, 144, 0.20));
    border-color: rgba(56, 189, 248, 0.26);
    border-bottom-right-radius: 5px;
    max-width: 76%;
  }

  .msg-row.ultron .msg-bubble {
    background: rgba(12, 19, 34, 0.86);
    border-color: rgba(148, 163, 184, 0.13);
    border-left: 2px solid rgba(56, 189, 248, 0.55);
    border-bottom-left-radius: 5px;
    width: 100%;
    max-width: 100%;
  }

  .msg-row.ultron.error-msg .msg-bubble {
    border-left-color: rgba(239, 68, 68, 0.72);
    border-color: rgba(239, 68, 68, 0.22);
  }

  .msg-bubble:hover {
    border-color: rgba(56, 189, 248, 0.32);
    box-shadow: 0 10px 34px rgba(2, 8, 23, 0.28), 0 0 18px rgba(56, 189, 248, 0.045);
  }

  .msg-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 6px;
    font-size: 11px;
  }

  .msg-identity {
    display: flex;
    align-items: center;
    gap: 7px;
    font-weight: 700;
    letter-spacing: 0.9px;
  }

  .msg-row.user .msg-identity {
    color: #7dd3fc;
  }

  .msg-row.ultron .msg-identity {
    color: #f87171;
  }

  .core-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    display: inline-block;
  }

  .msg-row.user .core-dot { background: #38bdf8; box-shadow: 0 0 8px rgba(56, 189, 248, 0.65); }
  .msg-row.ultron .core-dot { background: #ef4444; box-shadow: 0 0 8px rgba(239, 68, 68, 0.65); }

  .msg-meta-right {
    display: flex;
    align-items: center;
    gap: 8px;
    color: var(--text-muted);
    font-size: 10.5px;
  }

  .msg-badge {
    padding: 1px 6px;
    border-radius: 6px;
    background: rgba(56, 189, 248, 0.10);
    border: 1px solid rgba(56, 189, 248, 0.20);
    color: #7dd3fc;
    font-size: 10px;
    font-weight: 600;
  }

  .msg-actions {
    display: flex;
    align-items: center;
    gap: 4px;
    opacity: 0;
    transition: opacity 0.16s ease;
  }

  .msg-row.ultron .msg-actions {
    opacity: 0.68;
  }

  .msg-bubble:hover .msg-actions,
  .msg-bubble:focus-within .msg-actions {
    opacity: 1;
  }

  .act-btn {
    background: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.18);
    color: var(--text-dim);
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 10.5px;
    cursor: pointer;
    font-family: inherit;
    transition: transform 0.14s ease, border-color 0.14s ease, color 0.14s ease, background 0.14s ease;
  }

  .act-btn:hover {
    color: #f8fafc;
    border-color: rgba(56, 189, 248, 0.48);
    background: rgba(30, 41, 59, 0.92);
    transform: translateY(-1px);
  }

  .act-btn.copied {
    color: #34d399;
    border-color: rgba(16, 185, 129, 0.50);
  }

  /* Markdown Typography */
  .msg-body {
    word-wrap: break-word;
    overflow-wrap: anywhere;
  }

  .msg-body p { margin: 0 0 8px 0; }
  .msg-body p:last-child { margin-bottom: 0; }
  .msg-body h1, .msg-body h2, .msg-body h3, .msg-body h4 {
    margin: 10px 0 6px 0;
    font-weight: 700;
    color: #f8fafc;
    line-height: 1.3;
  }
  .msg-body h1 { font-size: 17px; }
  .msg-body h2 { font-size: 15.5px; color: #bae6fd; }
  .msg-body h3 { font-size: 14px; color: #7dd3fc; }
  .msg-body h4 { font-size: 13.5px; }
  .msg-body ul.md-list, .msg-body ol.md-list {
    margin: 4px 0 8px 0;
    padding-left: 20px;
  }
  .msg-body li { margin: 3px 0; }
  .msg-body a {
    color: #38bdf8;
    text-decoration: none;
    border-bottom: 1px dotted rgba(56, 189, 248, 0.45);
  }
  .msg-body a:hover {
    color: #bae6fd;
    border-bottom-color: #bae6fd;
  }
  .msg-body blockquote {
    margin: 8px 0;
    padding: 6px 12px;
    border-left: 3px solid rgba(56, 189, 248, 0.55);
    background: rgba(15, 23, 42, 0.55);
    border-radius: 0 8px 8px 0;
    color: #cbd5e1;
  }
  .msg-body hr.md-hr {
    border: none;
    height: 1px;
    background: rgba(148, 163, 184, 0.16);
    margin: 10px 0;
  }
  .msg-body img {
    max-width: 100%;
    height: auto;
    border-radius: 10px;
    border: 1px solid rgba(148, 163, 184, 0.20);
    margin: 6px 0;
  }
  .mini-core {
    width: 20px;
    height: 20px;
    flex: none;
  }
  .typing-indicator {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 6px 12px;
    border-radius: 11px;
    background: rgba(15, 23, 42, 0.72);
    border: 1px solid rgba(56, 189, 248, 0.22);
    color: var(--text-dim);
    font-size: 12.5px;
  }
  .inline-code {
    font-family: "Cascadia Code", "JetBrains Mono", Consolas, monospace;
    font-size: 12.2px;
    background: rgba(15, 23, 42, 0.9);
    border: 1px solid rgba(148, 163, 184, 0.18);
    color: #7dd3fc;
    padding: 1px 5px;
    border-radius: 5px;
  }

  /* Code Blocks */
  .code-card {
    margin: 10px 0;
    border-radius: 11px;
    border: 1px solid rgba(148, 163, 184, 0.18);
    background: #060913;
    overflow: hidden;
  }
  .code-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 5px 11px;
    background: rgba(15, 23, 42, 0.85);
    border-bottom: 1px solid rgba(148, 163, 184, 0.12);
  }
  .code-lang {
    font-family: "Cascadia Code", Consolas, monospace;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.9px;
    color: #7dd3fc;
  }
  .copy-code-btn {
    background: rgba(30, 41, 59, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.18);
    color: #cbd5e1;
    font-size: 10.5px;
    padding: 2px 8px;
    border-radius: 6px;
    cursor: pointer;
    font-family: inherit;
    transition: transform 0.14s ease, border-color 0.14s ease, color 0.14s ease;
  }
  .copy-code-btn:hover {
    border-color: rgba(56, 189, 248, 0.5);
    color: #ffffff;
    transform: translateY(-1px);
  }
  .code-pre {
    margin: 0;
    padding: 11px 13px;
    overflow-x: auto;
    font-family: "Cascadia Code", "JetBrains Mono", Consolas, monospace;
    font-size: 12.2px;
    line-height: 1.5;
    color: #e2e8f0;
  }
  .tok-kw { color: #c084fc; font-weight: 600; }
  .tok-str { color: #4ade80; }
  .tok-num { color: #fbbf24; }
  .tok-cmt { color: #64748b; font-style: italic; }

  /* Tables */
  .table-wrap {
    margin: 10px 0;
    overflow-x: auto;
    border-radius: 10px;
    border: 1px solid rgba(148, 163, 184, 0.16);
  }
  .md-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12.5px;
  }
  .md-table th {
    text-align: left;
    background: rgba(15, 23, 42, 0.9);
    color: #bae6fd;
    padding: 7px 11px;
    border-bottom: 1px solid rgba(56, 189, 248, 0.25);
    font-weight: 650;
  }
  .md-table td {
    padding: 7px 11px;
    border-bottom: 1px solid rgba(148, 163, 184, 0.10);
    color: #e2e8f0;
  }
  .md-table tr:last-child td { border-bottom: none; }
  .md-table tbody tr:hover { background: rgba(30, 41, 59, 0.35); }

  /* Thinking & Streaming */
  .typing-indicator {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 2px;
    color: var(--text-dim);
    font-size: 12.5px;
  }
  .typing-indicator::before {
    content: "";
    width: 11px;
    height: 11px;
    flex: none;
    border-radius: 50%;
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-top-color: #7dd3fc;
    box-shadow: 0 0 10px rgba(56, 189, 248, 0.22);
    animation: statusOrbit 0.9s linear infinite;
  }
  .typing-dots {
    display: inline-flex;
    gap: 4px;
    align-items: center;
  }
  .typing-dots span {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--cyan);
    animation: pulseDot 1.15s infinite ease-in-out;
  }
  .typing-dots span:nth-child(2) { animation-delay: 0.18s; }
  .typing-dots span:nth-child(3) { animation-delay: 0.36s; }

  .stream-cursor {
    display: inline-block;
    width: 7px;
    height: 14px;
    background: var(--cyan);
    border-radius: 2px;
    margin-left: 3px;
    vertical-align: -2px;
    animation: blinkCursor 0.85s infinite;
    box-shadow: 0 0 10px rgba(56, 189, 248, 0.72);
  }

  #jump-latest {
    position: fixed;
    right: 22px;
    bottom: 16px;
    background: rgba(13, 21, 38, 0.94);
    border: 1px solid rgba(56, 189, 248, 0.45);
    color: #bae6fd;
    border-radius: 16px;
    padding: 5px 12px;
    font-size: 11.5px;
    font-weight: 600;
    cursor: pointer;
    box-shadow: 0 8px 20px rgba(0, 0, 0, 0.45);
    display: none;
    z-index: 50;
  }
  #jump-latest.visible { display: inline-flex; align-items: center; gap: 5px; }

  .stream-status-line {
    font-size: 11.5px;
    color: #7dd3fc;
    background: rgba(56, 189, 248, 0.08);
    border: 1px solid rgba(56, 189, 248, 0.22);
    border-radius: 8px;
    padding: 4px 9px;
    margin-bottom: 8px;
    display: inline-block;
  }

  .hero-emblem-wrap {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 8px;
  }
  .hero-emblem {
    width: 34px;
    height: 34px;
    flex: none;
  }
  .hero-ring-spin {
    transform-origin: 20px 20px;
    animation: heroSpin 9s linear infinite;
  }
  @keyframes heroSpin {
    from { transform: rotate(0deg); }
    to { transform: rotate(360deg); }
  }
  @keyframes heroSpinRev {
    from { transform: rotate(360deg); }
    to { transform: rotate(0deg); }
  }
  @keyframes coreBreathe {
    0%, 100% { transform: scale(0.95); opacity: 0.88; }
    50% { transform: scale(1.08); opacity: 1.0; }
  }
  @keyframes talkPulse {
    from { transform: scale(0.90); }
    to { transform: scale(1.16); }
  }
  @keyframes haloPing {
    0% { transform: scale(0.75); opacity: 0.45; }
    100% { transform: scale(1.18); opacity: 0; }
  }
  @keyframes auraBreathe {
    0%, 100% { opacity: 0.82; }
    50% { opacity: 1.0; }
  }
  @keyframes gridDrift {
    to { background-position: 46px 46px, -46px 0; }
  }
  @keyframes sessionFadeIn {
    from { opacity: 0.18; transform: translateY(4px); }
    to { opacity: 1; transform: translateY(0); }
  }
  body.window-inactive *, body.window-inactive #ambient-aura, body.window-inactive #ambient-grid {
    animation-play-state: paused !important;
  }
  body.reduced-motion .hero-ring-spin,
  body.reduced-motion #neural-lobby,
  body.reduced-motion #neural-lobby::before,
  body.reduced-motion #lobby-core-stage::before,
  body.reduced-motion #lobby-core-stage::after,
  body.reduced-motion .hc-r1,
  body.reduced-motion .hc-r2,
  body.reduced-motion .hc-eye,
  body.reduced-motion .hc-halo,
  body.reduced-motion .mini-core-ring { animation: none !important; }

  @keyframes fadeSlideUp {
    from { opacity: 0; transform: translateY(10px); }
    to { opacity: 1; transform: translateY(0); }
  }
  @keyframes msgSlideLeft {
    from { opacity: 0; transform: translate(-8px, 8px); }
    to { opacity: 1; transform: translate(0, 0); }
  }
  @keyframes msgSlideRight {
    from { opacity: 0; transform: translate(8px, 8px); }
    to { opacity: 1; transform: translate(0, 0); }
  }
  @keyframes pulseDot {
    0%, 80%, 100% { opacity: 0.28; transform: scale(0.82); }
    40% { opacity: 1.0; transform: scale(1.12); }
  }
  @keyframes blinkCursor {
    0%, 50% { opacity: 1; }
    51%, 100% { opacity: 0.15; }
  }
  @keyframes statusOrbit { to { transform: rotate(360deg); } }

  body.reduced-motion *, body.reduced-motion .msg-row {
    animation: none !important;
    transition: none !important;
  }
  body.reduced-motion #state-fx-canvas { display: none !important; }
  @media (prefers-reduced-motion: reduce) {
    *, .msg-row {
      animation: none !important;
      transition: none !important;
    }
    #state-fx-canvas { display: none !important; }
  }

  /* ULTRON workspace refresh: calm surfaces, readable type, restrained motion. */
  :root {
    --page: #111116; --surface: #191920; --surface-raised: #20202a; --surface-soft: #25252f;
    --line: #2a2933; --text-main: #f1eff6; --text-dim: #a6a2b0; --text-muted: #76727f;
    --accent: #9b8afb; --accent-soft: rgba(155, 138, 251, .12); --audio-level: 0;
  }
  body[data-theme="light"] {
    --page: #f7f7fa; --surface: #ffffff; --surface-raised: #f2f1f6; --surface-soft: #ebe9f1;
    --line: #e5e3eb; --text-main: #25232c; --text-dim: #6f6b79; --text-muted: #8f8b99;
    --accent-soft: rgba(115, 91, 220, .09);
  }
  body[data-accent="blue"] { --accent: #7da8f7; }
  body[data-accent="green"] { --accent: #72b99a; }
  html, body { background: var(--page) !important; color: var(--text-main); }
  body { font-size: 14px; line-height: 1.68; }
  #ambient-aura, #ambient-grid, #state-fx-canvas, #three-bg-canvas { display: none !important; }
  #viewport { max-width: 860px; padding: 28px 26px 36px; gap: 17px; }
  #welcome-hero {
    width: min(100%, 660px); margin: auto; padding: 14px 8px 8px; border: 0; border-radius: 0;
    background: transparent; box-shadow: none; text-align: left;
  }
  #hero-core-stage, #neural-lobby { display: none !important; }
  .hero-eyebrow { color: var(--text-muted); font-size: 10px; letter-spacing: 1.5px; margin-bottom: 12px !important; }
  .hero-title {
    max-width: 620px; color: var(--text-main); background: none; -webkit-text-fill-color: currentColor;
    font-size: clamp(26px, 3.2vw, 34px); font-weight: 570; letter-spacing: -.7px; line-height: 1.2; margin-bottom: 10px;
  }
  .hero-sub { color: var(--text-dim); font-size: 14px; margin-bottom: 23px; }
  .hero-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; }
  .hero-card {
    min-height: 76px; padding: 12px 13px; border-radius: 11px; background: var(--surface);
    border-color: var(--line); color: var(--text-main); transition: transform .16s ease, background .16s ease, border-color .16s ease;
  }
  .hero-card:hover { background: var(--surface-raised); border-color: var(--accent); transform: translateY(-1px); }
  .hero-card-title { color: var(--text-main); font-size: 13px; font-weight: 620; margin-bottom: 3px; }
  .hero-card-desc { color: var(--text-muted); font-size: 11.5px; }
  .msg-row { justify-content: flex-start !important; }
  .msg-row.user .msg-bubble { margin-left: auto; max-width: 78%; background: var(--surface-raised); border: 1px solid var(--line); border-radius: 14px; }
  .msg-row.ultron .msg-bubble { max-width: 100%; padding: 9px 4px; background: transparent; border: 0; border-radius: 0; box-shadow: none; }
  .msg-bubble:hover { box-shadow: none; border-color: var(--line); }
  .msg-header { margin-bottom: 6px; font-size: 10.5px; }
  .msg-identity { gap: 6px; color: var(--text-muted) !important; font-size: 10px; font-weight: 650; letter-spacing: .6px; }
  .assistant-mark { display: inline-grid; width: 17px; height: 17px; place-items: center; border-radius: 5px; color: var(--accent); background: var(--accent-soft); font-size: 10px; font-weight: 700; }
  .core-dot { display: none !important; }
  .msg-row.user .msg-identity { color: var(--text-muted) !important; }
  .msg-row.ultron .msg-identity { color: var(--text-muted) !important; }
  .msg-meta-right { color: var(--text-muted); }
  .msg-actions { opacity: .5 !important; }
  .act-btn { background: transparent; color: var(--text-muted); border: 0; }
  .act-btn:hover { color: var(--text-main); background: var(--surface-raised); border: 0; transform: none; }
  .msg-body { color: var(--text-main); }
  .msg-body h1, .msg-body h2, .msg-body h3, .msg-body h4 { color: var(--text-main) !important; }
  .msg-body h2, .msg-body h3 { font-weight: 620; }
  .msg-body a { color: var(--accent); border-bottom-color: color-mix(in srgb, var(--accent) 45%, transparent); }
  .msg-body blockquote { color: var(--text-dim); background: var(--surface-raised); border-left-color: var(--accent); }
  .msg-body hr.md-hr { background: var(--line); }
  .inline-code { color: var(--accent); background: var(--accent-soft); border: 0; }
  .msg-badge { color: var(--accent); background: var(--accent-soft); border: 0; }
  .typing-indicator { background: transparent; border: 0; padding: 4px 0; color: var(--text-dim); }
  .typing-dots span { background: var(--accent); }
  .stream-cursor { background: var(--accent); }
  #jump-latest { color: var(--text-main); background: var(--surface); border-color: var(--line); box-shadow: 0 4px 16px rgba(0, 0, 0, .12); }
  body.reduced-motion *, body.reduced-motion *::before, body.reduced-motion *::after { animation: none !important; transition-duration: .01ms !important; }
  @media (max-width: 650px) { .hero-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } #viewport { padding: 22px 14px 30px; } }
</style>
<link rel="stylesheet" href="ultron_motion.css?v=ultron-redesign-3"/>
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>
<script src="gsap.min.js"></script>
<script src="ultron_anim.js?v=ultron-redesign-3"></script>
<script type="module" src="ultron_avatar_3d.js?v=ultron-redesign-3"></script>
</head>
<body data-state="idle" data-theme="dark">
  <svg class="icon-library" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
    <symbol id="icon-write" viewBox="0 0 24 24"><path d="m4 20 4.5-1 11-11-3.5-3.5-11 11zM13.8 6.7l3.5 3.5"/></symbol>
    <symbol id="icon-learn" viewBox="0 0 24 24"><path d="M3.5 5.5c3-1.3 5.8-1.1 8.5 1v12c-2.7-2.1-5.5-2.3-8.5-1zM20.5 5.5c-3-1.3-5.8-1.1-8.5 1v12c2.7-2.1 5.5-2.3 8.5-1z"/></symbol>
    <symbol id="icon-solve" viewBox="0 0 24 24"><path d="m12 3 8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9"/></symbol>
    <symbol id="icon-brainstorm" viewBox="0 0 24 24"><path d="M12 3v4m0 10v4M3 12h4m10 0h4M5.6 5.6l2.8 2.8m7.2 7.2 2.8 2.8m0-12.8-2.8 2.8m-7.2 7.2-2.8 2.8"/><circle cx="12" cy="12" r="3"/></symbol>
    <symbol id="icon-analyze" viewBox="0 0 24 24"><path d="M4 19h16M6 15v-4m5 4V5m5 10V8m4 7v-3"/></symbol>
    <symbol id="icon-explore" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="m15.5 8.5-2 5-5 2 2-5z"/></symbol>
  </svg>
  <aside id="ultron-avatar-stage" aria-label="ULTRON identity and activity">
    <svg id="ambient-face" viewBox="0 0 360 420" role="img" aria-label="ULTRON angular metallic face">
      <defs>
        <radialGradient id="face-aura">
          <stop offset="0%" stop-color="#b83e49" stop-opacity=".2"/>
          <stop offset="65%" stop-color="#711e28" stop-opacity=".055"/>
          <stop offset="100%" stop-color="#090b0e" stop-opacity="0"/>
        </radialGradient>
        <linearGradient id="face-metal" x1="0" y1="0" x2=".88" y2="1">
          <stop offset="0%" stop-color="#e1e4e8"/>
          <stop offset="24%" stop-color="#777f89"/>
          <stop offset="52%" stop-color="#343a42"/>
          <stop offset="76%" stop-color="#9aa1a9"/>
          <stop offset="100%" stop-color="#343a41"/>
        </linearGradient>
        <linearGradient id="face-plate" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#aeb4bc"/>
          <stop offset="48%" stop-color="#69717b"/>
          <stop offset="100%" stop-color="#282e35"/>
        </linearGradient>
        <radialGradient id="eye-glow">
          <stop offset="0%" stop-color="#f0525d" stop-opacity=".58"/>
          <stop offset="100%" stop-color="#ed4a55" stop-opacity="0"/>
        </radialGradient>
        <filter id="eye-bloom" x="-80%" y="-100%" width="260%" height="300%">
          <feGaussianBlur stdDeviation="4" result="blur"/>
          <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
        </filter>
        <clipPath id="face-clip">
          <path d="M180 33 237 45 278 81 299 130 295 224 274 278 246 313 211 337 180 348 149 337 114 313 86 278 65 224 61 130 82 81 123 45Z"/>
        </clipPath>
      </defs>
      <ellipse class="face-aura" cx="180" cy="210" rx="177" ry="203" fill="url(#face-aura)"/>
      <g class="face-orbit" fill="none" stroke="#9da4ac">
        <path d="M42 170V131l24-13m252 52v-39l-24-13M57 258v31l28 13m218-44v31l-28 13" stroke-width="1" opacity=".42"/>
        <path d="M180 18v12m0 360v12" stroke-width="1.2" opacity=".48"/>
      </g>
      <g class="face-shell">
        <path class="face-head" d="M180 33 237 45 278 81 299 130 295 224 274 278 246 313 211 337 180 348 149 337 114 313 86 278 65 224 61 130 82 81 123 45Z"/>
        <path class="face-inner" d="M180 50 228 61 264 93 281 136 278 218 259 264 231 294 204 314 180 321 156 314 129 294 101 264 82 218 79 136 96 93 132 61Z"/>
        <path class="face-plate-shadow" d="M78 136 104 104 123 118 111 200 94 244 78 221ZM282 136 256 104 237 118 249 200 266 244 282 221Z"/>
        <path class="face-plate" d="M104 109 145 80 170 91 160 135 123 153 98 145ZM256 109 215 80 190 91 200 135 237 153 262 145Z"/>
        <path class="face-brow" d="M98 150 128 132 168 144 160 160 124 158 104 170ZM262 150 232 132 192 144 200 160 236 158 256 170Z"/>
        <path class="face-eye-well" d="M101 169 124 154 161 161 154 184 124 190 103 181ZM259 169 236 154 199 161 206 184 236 190 257 181Z"/>
        <ellipse class="face-eye-halo" cx="132" cy="172" rx="29" ry="16" fill="url(#eye-glow)"/>
        <ellipse class="face-eye-halo" cx="228" cy="172" rx="29" ry="16" fill="url(#eye-glow)"/>
        <path class="face-eye-lens" d="M111 172 128 162 151 166 147 177 126 181 112 178ZM249 172 232 162 209 166 213 177 234 181 248 178Z"/>
        <g class="face-eye-core face-eye-core-left"><path d="M118 171 131 166 146 168 143 174 128 176 119 175Z"/><path class="face-eye-glint" d="M126 167h9l-5 2h-7Z"/></g>
        <g class="face-eye-core face-eye-core-right"><path d="M242 171 229 166 214 168 217 174 232 176 241 175Z"/><path class="face-eye-glint" d="M234 167h-9l5 2h7Z"/></g>
        <path class="face-nose" d="M163 157 180 145 197 157 193 206 211 222 203 234 180 241 157 234 149 222 167 206Z"/>
        <path class="face-seam" d="M180 154v55m-15 10 15 8 15-8M111 203l25 24 24-7m89-17-25 24-24-7"/>
        <path class="face-plate" d="M106 197 132 191 150 217 143 249 117 259 98 239ZM254 197 228 191 210 217 217 249 243 259 262 239Z"/>
        <path class="face-seam" d="M115 217l23 15m107-15-23 15M112 245l25-6m111 6-25-6"/>
        <path class="face-mouth-cavity" d="M143 257 159 251 180 254 201 251 217 257 211 273 195 282 180 284 165 282 149 273Z"/>
        <path class="face-mouth-teeth" d="M155 262h50m-43 7h36"/>
        <path class="face-mouth-line" d="M143 257 160 250 180 253 200 250 217 257"/>
        <path class="face-mouth-lower" d="M157 278 180 283 203 278"/>
        <g class="face-jaw">
          <path class="face-plate" d="M119 269 143 280 160 291 180 296 200 291 217 280 241 269 247 300 224 323 198 337 180 341 162 337 136 323 113 300Z"/>
          <path class="face-seam" d="M130 292 151 301 180 307 209 301 230 292M145 317l35 12 35-12"/>
        </g>
        <path class="face-temple" d="M83 160h17v28H78m199-28h-17v28h22M91 222h16v26H86m183-26h-16v26h21"/>
        <path class="face-vent" d="M114 305l12 7m-8-15 14 8m102 0 14-8m-10 15 12-7M167 91l13-7 13 7"/>
        <path class="face-seam" d="M180 40v39M172 70h16M105 115l22 12m128-12-22 12"/>
        <circle cx="92" cy="198" r="2" fill="#c5c9ce"/><circle cx="268" cy="198" r="2" fill="#c5c9ce"/>
      </g>
    </svg>
    <canvas id="ultron-avatar-canvas" aria-hidden="true"></canvas>
    <div class="avatar-presence">
      <span class="avatar-status-led"></span>
      <span class="avatar-presence-copy"><strong>ULTRON</strong><span class="avatar-state-label" aria-live="polite">Core · Ready</span></span>
    </div>
  </aside>
  <div id="viewport">
    <div id="welcome-hero">
      <div class="hero-intro">
        <div class="hero-copy">
          <div class="hero-eyebrow"><span class="eyebrow-dot"></span> ULTRON WORKSPACE</div>
          <h1 class="hero-title">How can I help you today?</h1>
          <p class="hero-sub">A space to think, create, and get things done.</p>
        </div>
        <div class="identity-art" role="img" aria-label="ULTRON neural identity">
          <svg viewBox="0 0 180 180" aria-hidden="true">
            <defs>
              <radialGradient id="identity-halo">
                <stop offset="0%" stop-color="#bd4650" stop-opacity=".30"/>
                <stop offset="70%" stop-color="#bd4650" stop-opacity=".08"/>
                <stop offset="100%" stop-color="#a69aff" stop-opacity="0"/>
              </radialGradient>
              <radialGradient id="identity-core-fill" cx="32%" cy="24%" r="85%">
                <stop offset="0%" stop-color="#e9ecef"/>
                <stop offset="26%" stop-color="#b9bec5"/>
                <stop offset="70%" stop-color="#4a3035"/>
                <stop offset="100%" stop-color="#1b1d20"/>
              </radialGradient>
            </defs>
            <circle cx="90" cy="90" r="88" fill="url(#identity-halo)"/>
            <g class="identity-outer">
              <circle cx="90" cy="90" r="72" class="identity-track"/>
              <circle cx="90" cy="90" r="72" class="identity-segments"/>
              <circle cx="90" cy="18" r="2.8" class="identity-point"/>
              <circle cx="152" cy="126" r="2" class="identity-point"/>
            </g>
            <g class="identity-middle">
              <ellipse cx="90" cy="90" rx="60" ry="26" class="identity-track"/>
              <circle cx="150" cy="90" r="2.7" class="identity-point"/>
            </g>
            <g transform="rotate(34 90 90)">
              <ellipse cx="90" cy="90" rx="57" ry="25" class="identity-track secondary"/>
            </g>
            <g class="identity-center">
              <path d="M76 56 104 56 124 76 124 104 104 124 76 124 56 104 56 76Z" fill="url(#identity-core-fill)" class="identity-facet"/>
              <path d="M63 77 90 103 117 77M63 77 117 77M90 103 90 119" class="identity-lines"/>
              <circle cx="90" cy="87" r="4" class="identity-light"/>
            </g>
          </svg>
          <span class="identity-caption" aria-live="polite">Ready</span>
        </div>
      </div>
      <div class="hero-grid">
        <button class="hero-card" onclick="window.ultronQuick('Help me write a clear, polished email')">
          <svg class="hero-card-icon" aria-hidden="true"><use href="#icon-write"/></svg>
          <div class="hero-card-title">Write</div>
          <div class="hero-card-desc">Draft or refine a message</div>
        </button>
        <button class="hero-card" onclick="window.ultronQuick('Explain a topic I have been curious about in a clear way')">
          <svg class="hero-card-icon" aria-hidden="true"><use href="#icon-learn"/></svg>
          <div class="hero-card-title">Learn</div>
          <div class="hero-card-desc">Make a difficult idea clear</div>
        </button>
        <button class="hero-card" onclick="window.ultronQuick('Help me solve this step by step: ') ">
          <svg class="hero-card-icon" aria-hidden="true"><use href="#icon-solve"/></svg>
          <div class="hero-card-title">Solve</div>
          <div class="hero-card-desc">Work through a problem</div>
        </button>
        <button class="hero-card" onclick="window.ultronQuick('Help me brainstorm fresh ideas for ') ">
          <svg class="hero-card-icon" aria-hidden="true"><use href="#icon-brainstorm"/></svg>
          <div class="hero-card-title">Brainstorm</div>
          <div class="hero-card-desc">Explore a few new directions</div>
        </button>
        <button class="hero-card" onclick="window.ultronQuick('Analyze this and summarize the key points: ') ">
          <svg class="hero-card-icon" aria-hidden="true"><use href="#icon-analyze"/></svg>
          <div class="hero-card-title">Analyze</div>
          <div class="hero-card-desc">Find the useful details</div>
        </button>
        <button class="hero-card" onclick="window.ultronQuick('Help me explore ') ">
          <svg class="hero-card-icon" aria-hidden="true"><use href="#icon-explore"/></svg>
          <div class="hero-card-title">Explore</div>
          <div class="hero-card-desc">Research something in depth</div>
        </button>
      </div>
    </div>
  </div>
  <button id="jump-latest" onclick="window.ultronJumpBottom()">↓ Latest</button>

<script>
  let ultronBridge = null;
  if (typeof QWebChannel !== "undefined" && window.qt && qt.webChannelTransport) {
    new QWebChannel(qt.webChannelTransport, function(channel) {
      ultronBridge = channel.objects.ultronBridge;
    });
  }

  const viewport = document.getElementById("viewport");
  const jumpBtn = document.getElementById("jump-latest");
  const rawStore = new Map();
  let msgSeq = 0;
  let scrollFrame = 0;
  let smoothScroll = false;

  function isNearBottom() {
    const sc = document.scrollingElement || document.documentElement;
    return (sc.scrollHeight - sc.scrollTop - window.innerHeight) < 95;
  }

  window.addEventListener("scroll", function() {
    if (isNearBottom()) {
      jumpBtn.classList.remove("visible");
    } else if (document.querySelectorAll(".msg-row").length > 1) {
      jumpBtn.classList.add("visible");
    }
  }, { passive: true });

  window.ultronScrollBottom = function(force, smooth) {
    if (force || isNearBottom()) {
      smoothScroll = !!smooth && !document.body.classList.contains("reduced-motion");
      if (scrollFrame) return;
      scrollFrame = requestAnimationFrame(function() {
        scrollFrame = 0;
        const sc = document.scrollingElement || document.documentElement;
        sc.scrollTo({ top: sc.scrollHeight, behavior: smoothScroll ? "smooth" : "auto" });
        jumpBtn.classList.remove("visible");
      });
    }
  };

  window.ultronJumpBottom = function() {
    const sc = document.scrollingElement || document.documentElement;
    const reduced = document.body.classList.contains("reduced-motion");
    sc.scrollTo({ top: sc.scrollHeight, behavior: reduced ? "auto" : "smooth" });
    jumpBtn.classList.remove("visible");
  };

  window.ultronQuick = function(prompt) {
    if (ultronBridge) ultronBridge.quickPrompt(prompt);
  };

  window.ultronCopyCode = function(btn) {
    const card = btn.closest(".code-card");
    const pre = card ? card.querySelector("pre") : null;
    const txt = pre ? pre.innerText : "";
    if (ultronBridge && txt) ultronBridge.copyText(txt);
    btn.textContent = "✓ Copied";
    btn.classList.add("copied");
    setTimeout(() => {
      btn.textContent = "Copy";
      btn.classList.remove("copied");
    }, 1400);
  };

  window.ultronCopyMsg = function(id, btn) {
    const txt = rawStore.get(id) || "";
    if (ultronBridge && txt) ultronBridge.copyText(txt);
    btn.textContent = "✓ Copied";
    btn.classList.add("copied");
    setTimeout(() => {
      btn.textContent = "Copy";
      btn.classList.remove("copied");
    }, 1400);
  };

  window.ultronSpeakMsg = function(id) {
    const txt = rawStore.get(id) || "";
    if (ultronBridge && txt) ultronBridge.speakText(txt);
  };

  window.ultronRegenMsg = function() {
    if (ultronBridge && ultronBridge.requestRegenerate) ultronBridge.requestRegenerate();
  };

  window.ultronEditMsg = function(id) {
    const txt = rawStore.get(id) || "";
    if (ultronBridge && ultronBridge.requestEdit && txt) ultronBridge.requestEdit(txt);
  };

  function updateRegenButtons() {
    const allBtns = document.querySelectorAll(".regen-btn");
    allBtns.forEach(b => { b.style.display = "none"; });
    const rows = Array.from(document.querySelectorAll(".msg-row.ultron:not(#active-stream-row)"));
    if (rows.length > 0) {
      const btn = rows[rows.length - 1].querySelector(".regen-btn");
      if (btn) btn.style.display = "inline-block";
    }
  }

  function hideHero() {
    const hero = document.getElementById("welcome-hero");
    if (hero) hero.style.display = "none";
  }

  function showHero() {
    const hero = document.getElementById("welcome-hero");
    if (hero) hero.style.display = "block";
    document.body.classList.remove("show-neural-lobby", "has-user-message");
    if (window.UltronAnim) window.UltronAnim.animateStartup();
  }

  function syncNeuralLobby() {
    const hasMessages = document.querySelector(".msg-row") !== null;
    const hasUserMessage = document.querySelector(".msg-row.user") !== null;
    document.body.classList.toggle("has-user-message", hasUserMessage);
    document.body.classList.toggle("show-neural-lobby", hasMessages && !hasUserMessage);
  }

  function syncMotionAvatar() {
    const avatars = document.querySelectorAll(".msg-row.ultron");
    const activeAvatar = avatars[avatars.length - 1];
    document.querySelectorAll(".msg-row.ultron.motion-avatar").forEach(row => {
      if (row !== activeAvatar) row.classList.remove("motion-avatar");
    });
    if (activeAvatar) activeAvatar.classList.add("motion-avatar");
  }

  window.ultronClear = function() {
    document.querySelectorAll(".msg-row").forEach(el => el.remove());
    rawStore.clear();
    syncMotionAvatar();
    showHero();
    jumpBtn.classList.remove("visible");
    viewport.classList.remove("session-fade");
    void viewport.offsetWidth;
    viewport.classList.add("session-fade");
  };

  function ultronAvatarHtml() {
    return `<svg class="mini-core" viewBox="0 0 24 24" aria-hidden="true">
      <circle class="mini-core-track" cx="12" cy="12" r="9.1"></circle>
      <ellipse class="mini-core-orbit" cx="12" cy="12" rx="7.1" ry="3.1"></ellipse>
      <g class="mini-core-ring">
        <path class="mini-core-segment" d="M12 2.9a9.1 9.1 0 0 1 9.1 9.1"></path>
        <circle class="mini-core-point" cx="21.1" cy="12" r="1.15"></circle>
      </g>
      <path class="mini-core-facet" d="M9.7 8.1h4.6l2.4 2.4v3l-2.4 2.4H9.7l-2.4-2.4v-3z"></path>
      <circle class="mini-core-core" cx="12" cy="12" r="1.8"></circle>
    </svg>`;
  }

  window.ultronRemoveLastExchange = function() {
    const rows = Array.from(document.querySelectorAll(".msg-row"));
    while (rows.length > 0 && rows[rows.length - 1].classList.contains("ultron")) {
      const el = rows.pop();
      if (el.dataset.msgId) rawStore.delete(el.dataset.msgId);
      el.remove();
    }
    if (rows.length > 0 && rows[rows.length - 1].classList.contains("user")) {
      const u = rows.pop();
      if (u.dataset.msgId) rawStore.delete(u.dataset.msgId);
      u.remove();
    }
    if (document.querySelectorAll(".msg-row").length === 0) showHero();
    else syncNeuralLobby();
    syncMotionAvatar();
    updateRegenButtons();
  };

  window.ultronAppend = function(payload) {
    hideHero();
    const shouldScroll = isNearBottom();
    const id = "m" + (++msgSeq);
    rawStore.set(id, payload.raw || "");

    const row = document.createElement("div");
    const roleClass = payload.isUser ? "user" : "ultron";
    const errClass = payload.isError ? " error-msg" : "";
    row.className = "msg-row " + roleClass + errClass;
    row.dataset.msgId = id;

    const actionsHtml = payload.isUser
      ? `<div class="msg-actions">
           <button class="act-btn" title="Edit and resend prompt" onclick="window.ultronEditMsg('${id}')">✎ Edit</button>
           <button class="act-btn" onclick="window.ultronCopyMsg('${id}', this)">Copy</button>
         </div>`
      : `<div class="msg-actions">
           <button class="act-btn regen-btn" title="Regenerate response" style="display:none" onclick="window.ultronRegenMsg()">↻</button>
           <button class="act-btn" onclick="window.ultronSpeakMsg('${id}')">🔊</button>
           <button class="act-btn" onclick="window.ultronCopyMsg('${id}', this)">Copy</button>
         </div>`;

    const badgeHtml = payload.badge ? `<span class="msg-badge">${payload.badge}</span>` : "";
    const senderLabel = payload.isUser ? "You" : "ULTRON";
    const idMark = payload.isUser ? `<span class="core-dot"></span>` : ultronAvatarHtml();

    row.innerHTML = `
      <div class="msg-bubble">
        <div class="msg-header">
          <div class="msg-identity">${idMark}<span>${senderLabel}</span>${badgeHtml}</div>
          <div class="msg-meta-right">
            ${actionsHtml}
            <span>${payload.ts || ""}</span>
          </div>
        </div>
        <div class="msg-body">${payload.html || ""}</div>
      </div>
    `;
    viewport.appendChild(row);
    syncMotionAvatar();
    syncNeuralLobby();
    updateRegenButtons();
    if (window.UltronAnim) window.UltronAnim.animateMessageIn(row, !!payload.isUser);
    window.ultronScrollBottom(shouldScroll, true);
  };

  window.ultronStartStream = function(payload) {
    hideHero();
    const shouldScroll = isNearBottom();
    const existing = document.getElementById("active-stream-row");
    if (existing) existing.remove();

    const id = "m" + (++msgSeq);
    rawStore.set(id, "");

    const row = document.createElement("div");
    row.id = "active-stream-row";
    row.className = "msg-row ultron";
    row.dataset.msgId = id;
    row.innerHTML = `
      <div class="msg-bubble">
        <div class="msg-header">
          <div class="msg-identity">${ultronAvatarHtml()}<span>ULTRON</span><span class="msg-badge">REPLY</span></div>
          <div class="msg-meta-right">
            <div class="msg-actions">
              <button class="act-btn regen-btn" title="Regenerate response" style="display:none" onclick="window.ultronRegenMsg()">↻</button>
              <button class="act-btn" onclick="window.ultronSpeakMsg('${id}')">🔊</button>
              <button class="act-btn" onclick="window.ultronCopyMsg('${id}', this)">Copy</button>
            </div>
            <span class="stream-ts">${payload.ts || ""}</span>
          </div>
        </div>
        <div class="msg-body" id="active-stream-body">
          <div id="active-stream-status" class="stream-status-line" style="display:none"></div>
          <div class="typing-indicator">
            <div class="typing-dots"><span></span><span></span><span></span></div>
            <span>Putting a reply together…</span>
          </div>
        </div>
      </div>
    `;
    viewport.appendChild(row);
    syncMotionAvatar();
    syncNeuralLobby();
    updateRegenButtons();
    if (window.UltronAnim) window.UltronAnim.animateMessageIn(row, false);
    window.ultronScrollBottom(shouldScroll, true);
  };

  window.ultronUpdateStreamStatus = function(label) {
    const st = document.getElementById("active-stream-status");
    if (!st) return;
    if (label) {
      st.textContent = label;
      st.style.display = "inline-block";
    } else {
      st.style.display = "none";
    }
  };

  window.ultronUpdateStream = function(payload) {
    const body = document.getElementById("active-stream-body");
    const row = document.getElementById("active-stream-row");
    if (!body || !row) return;
    const shouldScroll = isNearBottom();
    rawStore.set(row.dataset.msgId, payload.raw || "");
    const previousCodeCount = body.querySelectorAll(".code-card").length;
    body.innerHTML = (payload.html || "") + '<span class="stream-cursor"></span>';
    Array.from(body.querySelectorAll(".code-card")).slice(previousCodeCount).forEach(function(card) {
      card.classList.add("code-arrival");
    });
    window.ultronScrollBottom(shouldScroll);
  };

  window.ultronFinishStream = function(payload) {
    const row = document.getElementById("active-stream-row");
    const body = document.getElementById("active-stream-body");
    if (!row || !body) {
      window.ultronAppend(payload);
      return;
    }
    const shouldScroll = isNearBottom();
    const id = row.dataset.msgId;
    rawStore.set(id, payload.raw || "");
    body.innerHTML = payload.html || "";
    const badge = row.querySelector(".msg-badge");
    if (badge) {
      if (payload.badge) {
        badge.textContent = payload.badge;
      } else {
        badge.remove();
      }
    }
    row.removeAttribute("id");
    body.removeAttribute("id");
    updateRegenButtons();
    window.ultronScrollBottom(shouldScroll);
  };

  window.ultronCancelStream = function() {
    const row = document.getElementById("active-stream-row");
    if (row) row.remove();
    syncMotionAvatar();
    if (document.querySelectorAll(".msg-row").length === 0) showHero();
    updateRegenButtons();
  };

  window.ultronSetReducedMotion = function(enabled) {
    document.body.classList.toggle("reduced-motion", !!enabled);
    if (window.UltronAnim) window.UltronAnim.setReducedMotion(!!enabled);
    if (window.UltronAvatar3D) window.UltronAvatar3D.setReducedMotion(!!enabled);
  };

  window.ultronSetTheme = function(theme, accent) {
    document.body.dataset.theme = theme === "light" ? "light" : "dark";
    document.body.dataset.accent = ["crimson", "violet", "blue", "green"].includes(accent) ? accent : "crimson";
  };

  window.ultronSetCoreState = function(state) {
    const requested = state || "idle";
    const active = window.UltronAnim ? window.UltronAnim.setState(requested) : requested;
    document.body.setAttribute("data-state", active);
    if (window.UltronAvatar3D) window.UltronAvatar3D.setState(active);
    syncMotionAvatar();
    if (window.UltronAvatar3D) window.UltronAvatar3D.setState(active);
    const captions = {
      idle: "Neural lattice synchronized · standing by",
      listening: "Listening · acoustic field open",
      researching: "Researching · tracing verified sources",
      thinking: "Thinking · tracing neural pathways",
      responding: "Responding · synthesizing answer",
      speaking: "Speaking · voice stream active",
      executing: "Executing · system control engaged",
      success: "Complete · operation confirmed",
      error: "Attention · recovery signal active"
    };
    const label = document.querySelector(".lobby-caption");
    if (label && !window.UltronAnim) label.textContent = captions[active] || captions.idle;
  };

  window.ultronSetWindowActive = function(active) {
    document.body.classList.toggle("window-inactive", !active);
    if (window.UltronAnim) window.UltronAnim.setWindowActive(!!active);
    if (window.UltronAvatar3D) window.UltronAvatar3D.setWindowActive(!!active);
  };

  window.ultronSetAudioLevel = function(level) {
    if (window.UltronAnim) window.UltronAnim.setAudioLevel(level);
    if (window.UltronAvatar3D) window.UltronAvatar3D.setAudioLevel(level);
  };

  window.ultronSetAvatarVisible = function(enabled) {
    const visible = !!enabled;
    document.body.classList.toggle("avatar-hidden", !visible);
    if (window.UltronAvatar3D) window.UltronAvatar3D.setVisible(visible);
  };

  window.ultronSetVoiceVisualization = function(enabled) {
    const visible = !!enabled;
    if (window.UltronAnim) window.UltronAnim.setVoiceVisualization(visible);
    if (window.UltronAvatar3D) window.UltronAvatar3D.setVoiceVisualization(visible);
  };

  window.ultronSetAvatarMotionIntensity = function(value) {
    const intensity = ["subtle", "balanced", "expressive"].includes(value) ? value : "balanced";
    if (window.UltronAnim) window.UltronAnim.setMotionIntensity(intensity);
    if (window.UltronAvatar3D) window.UltronAvatar3D.setMotionIntensity(intensity);
  };

  window.ultronSetVisualQuality = function(value) {
    const quality = value === "performance" ? "performance" : "balanced";
    document.body.classList.toggle("visual-quality-performance", quality === "performance");
    if (window.UltronAvatar3D) window.UltronAvatar3D.setVisualQuality(quality);
  };

  window.ultronSetPointerAttention = function(enabled) {
    if (window.UltronAnim) window.UltronAnim.setPointerAttention(!!enabled);
    if (window.UltronAvatar3D) window.UltronAvatar3D.setPointerAttention(!!enabled);
  };

  document.addEventListener("visibilitychange", function() {
    window.ultronSetWindowActive(!document.hidden);
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function() {
      if (window.UltronAnim) window.UltronAnim.init();
    });
  } else {
    if (window.UltronAnim) window.UltronAnim.init();
  }
</script>
</body>
</html>
"""


class _UltronBridge(QObject):
    """Bridge exposed over QWebChannel from JS chat canvas to Python HUD."""

    copyRequested = Signal(str)
    speakRequested = Signal(str)
    quickPromptRequested = Signal(str)
    regenerateRequested = Signal()
    editRequested = Signal(str)

    @Slot(str)
    def copyText(self, text: str) -> None:
        clip = QApplication.clipboard()
        if clip is not None:
            clip.setText(text or "")
        self.copyRequested.emit(text or "")

    @Slot(str)
    def speakText(self, text: str) -> None:
        self.speakRequested.emit(text or "")

    @Slot(str)
    def quickPrompt(self, prompt: str) -> None:
        self.quickPromptRequested.emit(prompt or "")

    @Slot()
    def requestRegenerate(self) -> None:
        self.regenerateRequested.emit()

    @Slot(str)
    def requestEdit(self, text: str) -> None:
        self.editRequested.emit(text or "")


class _UltronWebPage(QWebEnginePage):
    """WebEngine page that safely intercepts clicked links instead of navigating away."""

    externalLinkClicked = Signal(QUrl)

    def acceptNavigationRequest(self, url: QUrl, nav_type: QWebEnginePage.NavigationType, is_main_frame: bool) -> bool:  # noqa: N802
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            self.externalLinkClicked.emit(url)
            return False
        # Allow internal about:blank / data / qrc bootstrap and bundled assets/web/ only
        scheme = (url.scheme() or "").lower()
        if scheme in {"about", "data", "qrc", ""}:
            return True
        if scheme == "file":
            try:
                local_p = Path(url.toLocalFile()).resolve()
                web_root = _WEB_ASSETS_DIR.resolve()
                if local_p == web_root or local_p.is_relative_to(web_root):
                    return True
            except Exception:
                return False
        self.externalLinkClicked.emit(url)
        return False


class ChatCanvasWidget(QWebEngineView):
    """Hardware-accelerated conversational feed with animated messages & live streaming."""

    linkClicked = Signal(QUrl)
    quickPromptRequested = Signal(str)
    speakRequested = Signal(str)
    textCopied = Signal(str)
    regenerateRequested = Signal()
    editPromptRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ready: bool = False
        self._pending_js: list[str] = []
        self._messages: list[dict[str, Any]] = []
        self._stream_active: bool = False

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        web_page = _UltronWebPage(self)
        web_page.setBackgroundColor(QColor("#070b14"))
        web_page.externalLinkClicked.connect(self.linkClicked.emit)
        self.setPage(web_page)

        settings = web_page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)

        self._bridge = _UltronBridge(self)
        self._bridge.copyRequested.connect(self.textCopied.emit)
        self._bridge.speakRequested.connect(self.speakRequested.emit)
        self._bridge.quickPromptRequested.connect(self.quickPromptRequested.emit)
        self._bridge.regenerateRequested.connect(self.regenerateRequested.emit)
        self._bridge.editRequested.connect(self.editPromptRequested.emit)

        self._channel = QWebChannel(web_page)
        self._channel.registerObject("ultronBridge", self._bridge)
        web_page.setWebChannel(self._channel)

        self.loadFinished.connect(self._on_load_finished)
        base_url = QUrl.fromLocalFile(str(_WEB_ASSETS_DIR) + "/") if _WEB_ASSETS_DIR.is_dir() else QUrl("qrc:///")
        page_html = _CHAT_PAGE_HTML
        # Qt's offscreen test backend cannot provide a stable WebGL surface. Exercise the
        # vector fallback there; the normal Windows desktop keeps the procedural 3D layer.
        if QApplication.platformName().strip().lower() == "offscreen":
            page_html = page_html.replace(
                '<script type="module" src="ultron_avatar_3d.js?v=ultron-redesign-3"></script>',
                "<script>window.ULTRON_DISABLE_3D = true;</script>",
            )
        self.setHtml(page_html, base_url)

    def _on_load_finished(self, ok: bool) -> None:
        self._ready = bool(ok)
        if self._pending_js:
            queued = self._pending_js[:]
            self._pending_js.clear()
            for js in queued:
                self.page().runJavaScript(js)

    def _run_js(self, script: str) -> None:
        if not self._ready:
            self._pending_js.append(script)
            return
        self.page().runJavaScript(script)

    @staticmethod
    def _timestamp_now() -> str:
        return datetime.now().strftime("%H:%M")

    def clear_messages(self) -> None:
        self._messages.clear()
        self._stream_active = False
        self._run_js("window.ultronClear && window.ultronClear();")

    def clear(self) -> None:
        """Alias for clear_messages()."""
        self.clear_messages()

    def append_message(
        self,
        sender: str,
        text: str,
        *,
        is_user: bool | None = None,
        badge: str = "",
        ts: str = "",
        is_error: bool = False,
    ) -> None:
        user_flag = (sender.strip().upper() in {"YOU", "USER"}) if is_user is None else bool(is_user)
        timestamp = ts or self._timestamp_now()
        rendered_html = render_rich_markdown(text)
        payload = {
            "sender": sender,
            "raw": text,
            "html": rendered_html,
            "isUser": user_flag,
            "badge": badge,
            "ts": timestamp,
            "isError": is_error,
        }
        self._messages.append(payload)
        self._run_js(f"window.ultronAppend && window.ultronAppend({json.dumps(payload)});")

    def start_stream(self, ts: str = "") -> None:
        self._stream_active = True
        payload = {"ts": ts or self._timestamp_now()}
        self._run_js(f"window.ultronStartStream && window.ultronStartStream({json.dumps(payload)});")

    def update_stream(self, partial_text: str) -> None:
        if not self._stream_active:
            self.start_stream()
        payload = {
            "raw": partial_text or "",
            "html": render_rich_markdown(partial_text or ""),
        }
        self._run_js(f"window.ultronUpdateStream && window.ultronUpdateStream({json.dumps(payload)});")

    def update_stream_status(self, label: str) -> None:
        if self._stream_active:
            self._run_js(f"window.ultronUpdateStreamStatus && window.ultronUpdateStreamStatus({json.dumps(label or '')});")

    def finish_stream(self, final_text: str, *, badge: str = "", ts: str = "", is_error: bool = False) -> None:
        payload = {
            "sender": "ULTRON",
            "raw": final_text,
            "html": render_rich_markdown(final_text),
            "isUser": False,
            "badge": badge,
            "ts": ts or self._timestamp_now(),
            "isError": is_error,
        }
        if not self._stream_active:
            self.append_message("ULTRON", final_text, is_user=False, badge=badge, ts=payload["ts"], is_error=is_error)
            return
        self._stream_active = False
        self._messages.append(payload)
        self._run_js(f"window.ultronFinishStream && window.ultronFinishStream({json.dumps(payload)});")

    def cancel_stream(self) -> None:
        if self._stream_active:
            self._stream_active = False
            self._run_js("window.ultronCancelStream && window.ultronCancelStream();")

    def remove_last_exchange(self) -> None:
        while self._messages and not self._messages[-1].get("isUser"):
            self._messages.pop()
        if self._messages and self._messages[-1].get("isUser"):
            self._messages.pop()
        self._run_js("window.ultronRemoveLastExchange && window.ultronRemoveLastExchange();")

    def set_reduced_motion(self, enabled: bool) -> None:
        self._run_js(f"window.ultronSetReducedMotion && window.ultronSetReducedMotion({json.dumps(bool(enabled))});")

    def set_theme(self, theme: str = "dark", accent: str = "crimson") -> None:
        normalized = "light" if (theme or "dark").lower() == "light" else "dark"
        accent_name = accent if accent in {"crimson", "violet", "blue", "green"} else "crimson"
        self.page().setBackgroundColor(QColor("#f7f7fa" if normalized == "light" else "#111116"))
        self._run_js(
            f"window.ultronSetTheme && window.ultronSetTheme({json.dumps(normalized)}, {json.dumps(accent_name)});"
        )

    def set_core_state(self, state: str) -> None:
        clean = (state or "idle").strip().lower()
        self._run_js(f"window.ultronSetCoreState && window.ultronSetCoreState({json.dumps(clean)});")

    def set_window_active(self, active: bool) -> None:
        self._run_js(f"window.ultronSetWindowActive && window.ultronSetWindowActive({json.dumps(bool(active))});")

    def set_audio_level(self, level: float) -> None:
        val = max(0.0, min(1.0, float(level)))
        self._run_js(f"window.ultronSetAudioLevel && window.ultronSetAudioLevel({val:.3f});")

    def set_avatar_visible(self, visible: bool) -> None:
        self._run_js(f"window.ultronSetAvatarVisible && window.ultronSetAvatarVisible({json.dumps(bool(visible))});")

    def set_voice_visualization_enabled(self, enabled: bool) -> None:
        self._run_js(f"window.ultronSetVoiceVisualization && window.ultronSetVoiceVisualization({json.dumps(bool(enabled))});")

    def set_avatar_motion_intensity(self, intensity: str) -> None:
        value = intensity if intensity in {"subtle", "balanced", "expressive"} else "balanced"
        self._run_js(f"window.ultronSetAvatarMotionIntensity && window.ultronSetAvatarMotionIntensity({json.dumps(value)});")

    def set_visual_quality(self, quality: str) -> None:
        value = "performance" if quality == "performance" else "balanced"
        self._run_js(f"window.ultronSetVisualQuality && window.ultronSetVisualQuality({json.dumps(value)});")

    def set_pointer_attention_enabled(self, enabled: bool) -> None:
        self._run_js(f"window.ultronSetPointerAttention && window.ultronSetPointerAttention({json.dumps(bool(enabled))});")

    def message_count(self) -> int:
        return len(self._messages)
