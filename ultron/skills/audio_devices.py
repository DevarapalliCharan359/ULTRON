"""Windows 11 Audio Devices skill: enumerate mics/speakers, record/play via WinMM, and control volume."""

from __future__ import annotations

import ctypes
import math
import os
import struct
import subprocess
import time
import wave
from pathlib import Path
from typing import Any, Callable


def _is_windows() -> bool:
    return os.name == "nt"


if _is_windows():
    from ctypes import wintypes

    class WAVEINCAPSW(ctypes.Structure):
        _fields_ = [
            ("wMid", wintypes.WORD),
            ("wPid", wintypes.WORD),
            ("vDriverVersion", wintypes.UINT),
            ("szPname", ctypes.c_wchar * 32),
            ("dwFormats", wintypes.DWORD),
            ("wChannels", wintypes.WORD),
            ("wReserved1", wintypes.WORD),
        ]

    class WAVEOUTCAPSW(ctypes.Structure):
        _fields_ = [
            ("wMid", wintypes.WORD),
            ("wPid", wintypes.WORD),
            ("vDriverVersion", wintypes.UINT),
            ("szPname", ctypes.c_wchar * 32),
            ("dwFormats", wintypes.DWORD),
            ("wChannels", wintypes.WORD),
            ("wReserved1", wintypes.WORD),
            ("dwSupport", wintypes.DWORD),
        ]

    class WAVEFORMATEX(ctypes.Structure):
        _fields_ = [
            ("wFormatTag", wintypes.WORD),
            ("nChannels", wintypes.WORD),
            ("nSamplesPerSec", wintypes.DWORD),
            ("nAvgBytesPerSec", wintypes.DWORD),
            ("nBlockAlign", wintypes.WORD),
            ("wBitsPerSample", wintypes.WORD),
            ("cbSize", wintypes.WORD),
        ]

    class WAVEHDR(ctypes.Structure):
        _fields_ = [
            ("lpData", ctypes.c_void_p),
            ("dwBufferLength", wintypes.DWORD),
            ("dwBytesRecorded", wintypes.DWORD),
            ("dwUser", ctypes.c_size_t),
            ("dwFlags", wintypes.DWORD),
            ("dwLoops", wintypes.DWORD),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_size_t),
        ]

    class _MMTimeValue(ctypes.Union):
        _fields_ = [
            ("ms", wintypes.DWORD),
            ("sample", wintypes.DWORD),
            ("cb", wintypes.DWORD),
            ("padding", ctypes.c_byte * 8),
        ]

    class MMTIME(ctypes.Structure):
        _fields_ = [("wType", wintypes.UINT), ("u", _MMTimeValue)]


def list_audio_devices() -> dict[str, Any]:
    """Enumerate connected Windows microphones (inputs) and playback devices (outputs)."""
    inputs: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    pnp_endpoints: list[dict[str, str]] = []

    if _is_windows():
        winmm = ctypes.windll.winmm
        in_count = winmm.waveInGetNumDevs()
        for dev_id in range(in_count):
            caps = WAVEINCAPSW()
            if winmm.waveInGetDevCapsW(dev_id, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                inputs.append(
                    {"id": dev_id, "name": caps.szPname.strip(), "channels": int(caps.wChannels)}
                )

        out_count = winmm.waveOutGetNumDevs()
        for dev_id in range(out_count):
            caps = WAVEOUTCAPSW()
            if winmm.waveOutGetDevCapsW(dev_id, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                outputs.append(
                    {"id": dev_id, "name": caps.szPname.strip(), "channels": int(caps.wChannels)}
                )

        ps = (
            "Get-PnpDevice -Class AudioEndpoint -Status OK -ErrorAction SilentlyContinue | "
            "Select-Object FriendlyName, InstanceId | ConvertTo-Json -Compress"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0 and proc.stdout.strip():
                import json

                raw = json.loads(proc.stdout.strip())
                if isinstance(raw, dict):
                    raw = [raw]
                for item in raw or []:
                    if not isinstance(item, dict):
                        continue
                    pnp_endpoints.append(
                        {
                            "name": str(item.get("FriendlyName", "")),
                            "instance_id": str(item.get("InstanceId", "")),
                        }
                    )
        except Exception:
            pass

    return {"ok": True, "inputs": inputs, "outputs": outputs, "endpoints": pnp_endpoints}


def resolve_device(kind: str, query: str) -> dict[str, Any] | None:
    """Find a connected input ('mic') or output ('speaker') device by ID or substring."""
    devices = list_audio_devices()
    pool = devices["inputs"] if kind == "input" else devices["outputs"]
    q = ("" if query is None else str(query)).strip().lower()
    if not q:
        return None
    if q in {"default", "-1", "auto"}:
        return {"id": -1, "name": "Windows Default"}
    if q.isdigit():
        idx = int(q)
        for d in pool:
            if d["id"] == idx:
                return d
    for d in pool:
        if q in d["name"].lower():
            return d
    return None


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute normalized RMS amplitude (0.0..1.0) for 16-bit mono PCM audio."""
    if len(pcm_bytes) < 2:
        return 0.0
    count = len(pcm_bytes) // 2
    samples = struct.unpack(f"<{count}h", pcm_bytes[: count * 2])
    mean_sq = sum(s * s for s in samples) / max(count, 1)
    return min(1.0, math.sqrt(mean_sq) / 32768.0)


def audio_rms_to_level(rms: float) -> float:
    """Map linear PCM RMS to a responsive 0..1 visual level."""
    try:
        raw = float(rms)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(raw):
        return 0.0
    return min(1.0, max(0.0, (raw - 0.004) / 0.05) ** 0.7)


def record_wav_from_device(
    output_path: str | Path,
    duration_sec: float = 5.0,
    device_id: int = -1,
    sample_rate: int = 16000,
    stop_on_silence: bool = True,
    silence_threshold: float = 0.012,
    silence_tail_sec: float = 1.4,
    on_audio_level: Callable[[float], None] | None = None,
    cancel_event: Any = None,
) -> dict[str, Any]:
    """Capture 16-bit mono PCM audio with noise-adaptive VAD and interruption support."""
    if not _is_windows():
        return {"ok": False, "message": "WinMM recording is only supported on Windows."}
    if duration_sec <= 0 or duration_sec > 300:
        return {"ok": False, "message": "Recording duration must be between 0 and 300 seconds."}
    if sample_rate < 8000 or sample_rate > 192000:
        return {"ok": False, "message": "Sample rate must be between 8000 and 192000 Hz."}

    winmm = ctypes.windll.winmm
    fmt = WAVEFORMATEX(
        wFormatTag=1,
        nChannels=1,
        nSamplesPerSec=sample_rate,
        nAvgBytesPerSec=sample_rate * 2,
        nBlockAlign=2,
        wBitsPerSample=16,
        cbSize=0,
    )
    h_wave_in = ctypes.c_void_p()
    dev_arg = ctypes.c_uint(0xFFFFFFFF if device_id < 0 else int(device_id))
    res = winmm.waveInOpen(ctypes.byref(h_wave_in), dev_arg, ctypes.byref(fmt), 0, 0, 0)
    if res != 0:
        return {"ok": False, "message": f"Failed to open microphone device {device_id} (WinMM error {res})."}

    chunk_sec = 0.20
    chunk_bytes = int(sample_rate * chunk_sec) * 2
    num_chunks = max(1, int(duration_sec / chunk_sec))
    recorded = bytearray()
    pre_roll = b""
    speech_detected = False
    ambient_floor = 0.0
    quiet_chunks = 0
    quiet_limit = max(3, int(silence_tail_sec / chunk_sec))

    try:
        winmm.waveInStart(h_wave_in)
        for idx in range(num_chunks):
            if cancel_event is not None and cancel_event.is_set():
                break
            buf = ctypes.create_string_buffer(chunk_bytes)
            hdr = WAVEHDR(lpData=ctypes.cast(buf, ctypes.c_void_p), dwBufferLength=chunk_bytes)
            winmm.waveInPrepareHeader(h_wave_in, ctypes.byref(hdr), ctypes.sizeof(hdr))
            winmm.waveInAddBuffer(h_wave_in, ctypes.byref(hdr), ctypes.sizeof(hdr))
            deadline = time.monotonic() + 1.0
            while (hdr.dwFlags & 0x01) == 0 and time.monotonic() < deadline:
                if cancel_event is not None and cancel_event.is_set():
                    break
                time.sleep(0.02)
            winmm.waveInUnprepareHeader(h_wave_in, ctypes.byref(hdr), ctypes.sizeof(hdr))
            data = buf.raw[: hdr.dwBytesRecorded]
            if data:
                rms = compute_pcm16_rms(data)
                if on_audio_level is not None:
                    try:
                        on_audio_level(audio_rms_to_level(rms))
                    except Exception:
                        pass
                if not speech_detected:
                    ambient_floor = rms if idx == 0 else (0.75 * ambient_floor + 0.25 * rms)
                eff_threshold = max(float(silence_threshold), min(0.06, ambient_floor * 2.2))
                if rms >= eff_threshold:
                    if not speech_detected and pre_roll:
                        recorded.extend(pre_roll)
                    speech_detected = True
                    quiet_chunks = 0
                    recorded.extend(data)
                else:
                    if speech_detected:
                        recorded.extend(data)
                        if stop_on_silence:
                            quiet_chunks += 1
                            if quiet_chunks >= quiet_limit:
                                break
                    else:
                        pre_roll = data
        winmm.waveInStop(h_wave_in)
    finally:
        winmm.waveInReset(h_wave_in)
        winmm.waveInClose(h_wave_in)
        if on_audio_level is not None:
            try:
                on_audio_level(0.0)
            except Exception:
                pass

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(recorded))

    return {
        "ok": True,
        "wav_path": str(out_p),
        "bytes": len(recorded),
        "speech_detected": speech_detected,
    }


def play_wav_to_device(
    wav_path: str | Path,
    device_id: int = -1,
    on_audio_level: Callable[[float], None] | None = None,
    cancel_event: Any = None,
) -> dict[str, Any]:
    """Play a WAV file to a specific Windows waveOut device ID."""
    if not _is_windows():
        return {"ok": False, "message": "WinMM playback is only supported on Windows."}

    p = Path(wav_path)
    if not p.is_file():
        return {"ok": False, "message": f"WAV file not found: {p}"}

    try:
        with wave.open(str(p), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
    except (wave.Error, OSError, EOFError) as exc:
        return {"ok": False, "message": f"Invalid or unreadable WAV file '{p.name}': {exc}"}

    return play_pcm_to_device(
        frames, channels, sampwidth, framerate, device_id,
        on_audio_level=on_audio_level, cancel_event=cancel_event,
    )


def play_pcm_to_device(
    frames: bytes,
    channels: int,
    sampwidth: int,
    framerate: int,
    device_id: int = -1,
    on_audio_level: Callable[[float], None] | None = None,
    cancel_event: Any = None,
) -> dict[str, Any]:
    """Play PCM through Windows and report levels from the samples being played."""
    if not _is_windows():
        return {"ok": False, "message": "WinMM playback is only supported on Windows."}
    if channels <= 0 or sampwidth <= 0 or framerate <= 0:
        return {"ok": False, "message": "Invalid PCM stream metadata."}
    if not frames:
        return {"ok": True, "message": "Empty audio."}

    winmm = ctypes.windll.winmm
    block_align = channels * sampwidth
    fmt = WAVEFORMATEX(
        wFormatTag=1,
        nChannels=channels,
        nSamplesPerSec=framerate,
        nAvgBytesPerSec=framerate * block_align,
        nBlockAlign=block_align,
        wBitsPerSample=sampwidth * 8,
        cbSize=0,
    )
    h_wave_out = ctypes.c_void_p()
    dev_arg = ctypes.c_uint(0xFFFFFFFF if device_id < 0 else int(device_id))
    res = winmm.waveOutOpen(ctypes.byref(h_wave_out), dev_arg, ctypes.byref(fmt), 0, 0, 0)
    if res != 0:
        return {"ok": False, "message": f"Failed to open output device {device_id} (WinMM error {res})."}

    buf = ctypes.create_string_buffer(frames, len(frames))
    hdr = WAVEHDR(lpData=ctypes.cast(buf, ctypes.c_void_p), dwBufferLength=len(frames))
    prepared = False
    try:
        res = winmm.waveOutPrepareHeader(h_wave_out, ctypes.byref(hdr), ctypes.sizeof(hdr))
        if res != 0:
            return {"ok": False, "message": f"Failed to prepare audio (WinMM error {res})."}
        prepared = True
        res = winmm.waveOutWrite(h_wave_out, ctypes.byref(hdr), ctypes.sizeof(hdr))
        if res != 0:
            return {"ok": False, "message": f"Failed to play audio (WinMM error {res})."}
        est_duration = len(frames) / max(framerate * block_align, 1)
        deadline = time.monotonic() + est_duration + 3.0
        started_at = time.monotonic()
        sample_window = max(1, int(framerate * 0.05))
        last_window = -1
        position = MMTIME()
        while (hdr.dwFlags & 0x01) == 0 and time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                break
            if on_audio_level is not None and sampwidth == 2:
                current_frame = max(0, int((time.monotonic() - started_at) * framerate))
                try:
                    # Ask the output device where playback actually is.
                    position.wType = 2  # TIME_SAMPLES
                    if winmm.waveOutGetPosition(h_wave_out, ctypes.byref(position), ctypes.sizeof(position)) == 0:
                        if position.wType == 2:
                            current_frame = position.u.sample
                        elif position.wType == 4:  # TIME_BYTES
                            current_frame = position.u.cb // block_align
                        elif position.wType == 1:  # TIME_MS
                            current_frame = position.u.ms * framerate // 1000
                except (AttributeError, OSError):
                    pass
                window_idx = current_frame // sample_window
                if window_idx != last_window:
                    first = window_idx * sample_window
                    last = min(first + sample_window, len(frames) // block_align)
                    sample_bytes = frames[first * block_align : last * block_align]
                    try:
                        on_audio_level(audio_rms_to_level(compute_pcm16_rms(sample_bytes)))
                    except Exception:
                        pass
                    last_window = window_idx
            time.sleep(0.03)
    finally:
        winmm.waveOutReset(h_wave_out)
        if prepared:
            winmm.waveOutUnprepareHeader(h_wave_out, ctypes.byref(hdr), ctypes.sizeof(hdr))
        winmm.waveOutClose(h_wave_out)
        if on_audio_level is not None:
            try:
                on_audio_level(0.0)
            except Exception:
                pass
    return {"ok": True, "message": "Playback completed."}


_AUDIO_COM_CS = r"""
using System;
using System.Runtime.InteropServices;

[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {
    int RegisterControlChangeNotify(IntPtr pNotify);
    int UnregisterControlChangeNotify(IntPtr pNotify);
    int GetChannelCount(out uint pnChannelCount);
    int SetMasterVolumeLevel(float fLevelDB, ref Guid pguidEventContext);
    int SetMasterVolumeLevelScalar(float fLevel, ref Guid pguidEventContext);
    int GetMasterVolumeLevel(out float pfLevelDB);
    int GetMasterVolumeLevelScalar(out float pfLevel);
    int SetChannelVolumeLevel(uint nChannel, float fLevelDB, ref Guid pguidEventContext);
    int SetChannelVolumeLevelScalar(uint nChannel, float fLevel, ref Guid pguidEventContext);
    int GetChannelVolumeLevel(uint nChannel, out float pfLevelDB);
    int GetChannelVolumeLevelScalar(uint nChannel, out float pfLevel);
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, ref Guid pguidEventContext);
    int GetMute(out bool pbMute);
}

[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {
    int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
}

[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {
    int EnumAudioEndpoints(int dataFlow, int dwStateMask, out IntPtr ppDevices);
    int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppEndpoint);
}

[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
class MMDeviceEnumerator {}

public class UltronAudio {
    private static IAudioEndpointVolume GetVol() {
        var enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumerator());
        IMMDevice dev;
        enumerator.GetDefaultAudioEndpoint(0, 1, out dev);
        var iid = typeof(IAudioEndpointVolume).GUID;
        object obj;
        dev.Activate(ref iid, 23, IntPtr.Zero, out obj);
        return (IAudioEndpointVolume)obj;
    }
    public static string GetState() {
        var v = GetVol();
        float lvl; bool mute;
        v.GetMasterVolumeLevelScalar(out lvl);
        v.GetMute(out mute);
        return Math.Round(lvl * 100) + "|" + mute;
    }
    public static void SetLevel(int pct) {
        var v = GetVol();
        Guid g = Guid.Empty;
        float scalar = Math.Max(0f, Math.Min(1f, pct / 100f));
        v.SetMasterVolumeLevelScalar(scalar, ref g);
    }
    public static void SetMute(bool mute) {
        var v = GetVol();
        Guid g = Guid.Empty;
        v.SetMute(mute, ref g);
    }
}
"""


def _run_audio_ps(call_line: str) -> tuple[bool, str]:
    if not _is_windows():
        return False, "Windows only."
    script = f"Add-Type -TypeDefinition @'\n{_AUDIO_COM_CS}\n'@\n{call_line}"
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return True, proc.stdout.strip()
        return False, (proc.stderr or proc.stdout).strip()
    except Exception as exc:
        return False, str(exc)


def get_system_volume() -> dict[str, Any]:
    """Read Windows master output volume percentage and mute state."""
    ok, out = _run_audio_ps("[UltronAudio]::GetState()")
    if not ok or "|" not in out:
        return {"ok": False, "message": f"Could not query system audio state: {out}"}
    lvl_raw, mute = out.strip().split("|", 1)
    try:
        lvl_f = float(lvl_raw.strip())
    except ValueError:
        return {"ok": False, "message": f"Malformed system volume output: '{out}'"}
    if not math.isfinite(lvl_f):
        return {"ok": False, "message": f"Non-finite system volume reported: '{out}'"}
    lvl_i = max(0, min(100, int(round(lvl_f))))
    mute_clean = mute.strip().lower() == "true"
    return {
        "ok": True,
        "volume_percent": lvl_i,
        "muted": mute_clean,
        "message": f"System Volume: {lvl_i}% ({'Muted' if mute_clean else 'Active'})",
    }


def set_system_volume(percent: int) -> dict[str, Any]:
    """Set Windows master output volume (0..100)."""
    clamped = max(0, min(100, int(percent)))
    ok, err = _run_audio_ps(f"[UltronAudio]::SetLevel({clamped})")
    if not ok:
        return {"ok": False, "message": f"Failed to set volume: {err}"}
    return {"ok": True, "volume_percent": clamped, "message": f"Set system volume to {clamped}%."}


def set_system_mute(muted: bool) -> dict[str, Any]:
    """Mute or unmute Windows master output volume."""
    flag = "$true" if muted else "$false"
    ok, err = _run_audio_ps(f"[UltronAudio]::SetMute({flag})")
    if not ok:
        return {"ok": False, "message": f"Failed to change mute state: {err}"}
    return {"ok": True, "muted": muted, "message": f"System audio {'muted' if muted else 'unmuted'}."}
