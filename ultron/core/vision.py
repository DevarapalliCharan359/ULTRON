"""Permission-gated Computer Vision & Visual Understanding backend for ULTRON."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ultron.config import CONFIG_DIR

from ultron.skills import win11_settings

SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


class VisionEngine:
    """Handles uploaded images, permission-gated screenshots, OCR fallback, and webcam status."""

    def __init__(
        self,
        llm_router: Any = None,
        *,
        allow_screen: bool = False,
        allow_webcam: bool = False,
    ) -> None:
        self.llm = llm_router
        self.allow_screen = bool(allow_screen)
        self.allow_webcam = bool(allow_webcam)

    def analyze_image(
        self,
        image_path: str | Path,
        prompt: str = "Describe what you see clearly, identify any visible text, charts, diagrams, or software errors, and suggest solutions if errors appear.",
    ) -> dict[str, Any]:
        """Analyze a local uploaded image or screenshot using multimodal LLM with OCR fallback."""
        path = Path(image_path)
        if not path.is_file():
            return {"ok": False, "error": f"Image file not found: {path}"}
        if path.suffix.lower() not in SUPPORTED_IMAGE_EXTS:
            return {"ok": False, "error": f"Unsupported image format '{path.suffix}'."}
        if path.stat().st_size == 0:
            return {"ok": False, "error": "Image file is empty (0 bytes)."}

        if self.llm is not None and hasattr(self.llm, "generate_with_image"):
            res = self.llm.generate_with_image(
                prompt,
                path,
                system_prompt="You are ULTRON inspecting an image carefully. Report only what is actually visible; never guess unreadable text.",
                max_tokens=900,
            )
            if getattr(res, "ok", False) and str(getattr(res, "text", "") or "").strip():
                return {
                    "ok": True,
                    "method": "multimodal_llm",
                    "provider": str(getattr(res, "provider", "") or ""),
                    "model": str(getattr(res, "model", "") or ""),
                    "analysis": str(res.text).strip(),
                    "path": str(path),
                }

        # Fallback: local OCR text extraction (ocr_image returns str or dict depending on caller/mock)
        ocr = win11_settings.ocr_image(path)
        extracted = ""
        engine_name = "ocr"
        if isinstance(ocr, dict):
            if ocr.get("ok"):
                extracted = str(ocr.get("text") or "").strip()
                engine_name = str(ocr.get("engine") or "ocr")
        elif isinstance(ocr, str):
            extracted = ocr.strip()
        if extracted:
            analysis = f"**OCR Extracted Text** (multimodal vision API unavailable):\n```\n{extracted[:3000]}\n```"
            return {
                "ok": True,
                "method": "ocr_fallback",
                "provider": "local_ocr",
                "model": engine_name,
                "analysis": analysis,
                "ocr_text": extracted,
                "path": str(path),
            }
        return {
            "ok": False,
            "error": "No multimodal vision API or OCR text could be extracted from this image.",
            "path": str(path),
        }

    def capture_and_analyze_screen(
        self,
        prompt: str = "Inspect this screenshot for visible code, UI issues, errors, or charts and explain clearly.",
        *,
        permission_granted: bool = False,
        output_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        """Capture and analyze the active screen ONLY when explicit user permission is granted."""
        if not (permission_granted or self.allow_screen):
            return {
                "ok": False,
                "requires_permission": True,
                "error": "Screen capture requires explicit permission. Enable `allow_screen_capture` or confirm capture for this request.",
            }
        target_dir = Path(output_dir) if output_dir else CONFIG_DIR
        snap = win11_settings.capture_screenshot(target_dir)
        shot_path = snap.get("file_path") or snap.get("path")
        if not snap.get("ok") or not shot_path:
            return {"ok": False, "error": str(snap.get("message") or snap.get("error") or "Screenshot capture failed.")}
        return self.analyze_image(Path(str(shot_path)), prompt=prompt)

    def capture_webcam_frame(self, *, permission_granted: bool = False) -> dict[str, Any]:
        """Webcam capture interface — strictly gated on explicit consent and optional hardware library."""
        if not (permission_granted or self.allow_webcam):
            return {
                "ok": False,
                "requires_permission": True,
                "error": "Webcam access is disabled by default and requires explicit user permission.",
            }
        try:
            import cv2  # type: ignore  # noqa: F401
        except ImportError:
            return {
                "ok": False,
                "status": "unavailable",
                "error": "OpenCV (`opencv-python`) is not installed for webcam frame capture.",
            }
        return {
            "ok": False,
            "status": "planned",
            "error": "Interactive webcam preview/capture requires explicit UI trigger; continuous background recording is disabled.",
        }
