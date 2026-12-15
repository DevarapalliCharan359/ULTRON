"""Windows DPAPI secret protection helpers for ULTRON configuration storage."""

from __future__ import annotations

import base64
import ctypes
import os

_DPAPI_PREFIX = "dpapi:"


def is_protected(value: str) -> bool:
    """Return True if a secret string is already DPAPI-wrapped."""
    return isinstance(value, str) and value.startswith(_DPAPI_PREFIX)


if os.name == "nt":
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL

    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL

    _kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    _kernel32.LocalFree.restype = wintypes.HLOCAL


def protect_secret(plaintext: str) -> str:
    """Encrypt a secret using current-user Windows DPAPI when available."""
    if not isinstance(plaintext, str) or not plaintext:
        return ""
    if is_protected(plaintext) or os.name != "nt":
        return plaintext
    raw = plaintext.encode("utf-8")
    buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    in_blob = _DATA_BLOB(len(raw), buf)
    out_blob = _DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1
    if not _crypt32.CryptProtectData(
        ctypes.byref(in_blob), "ULTRON_SECRET", None, None, None, 0x1, ctypes.byref(out_blob)
    ):
        return plaintext
    try:
        cipher = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return _DPAPI_PREFIX + base64.b64encode(cipher).decode("ascii")
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(out_blob.pbData)


def unprotect_secret(stored: str) -> str:
    """Decrypt a DPAPI-wrapped secret, or pass through legacy plaintext unchanged."""
    if not isinstance(stored, str) or not stored:
        return ""
    if not is_protected(stored):
        return stored
    if os.name != "nt":
        return ""
    try:
        cipher = base64.b64decode(stored[len(_DPAPI_PREFIX) :], validate=True)
    except Exception:
        return ""
    if not cipher:
        return ""
    buf = (ctypes.c_ubyte * len(cipher)).from_buffer_copy(cipher)
    in_blob = _DATA_BLOB(len(cipher), buf)
    out_blob = _DATA_BLOB()
    if not _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)
    ):
        return ""
    try:
        raw = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return raw.decode("utf-8", errors="replace")
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(out_blob.pbData)
