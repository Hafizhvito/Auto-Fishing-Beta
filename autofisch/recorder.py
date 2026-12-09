"""Lightweight temporary ROI-only sample recorder for calibrating new rod profiles.

Records ONLY the small cropped track bar strip (~20 FPS) + user LMB state into
compressed .npz chunks under `temp_captures/<rod_name>/` (~1-2 MB per catch).
Designed to be deleted cleanly once a rod profile is verified.
"""

from __future__ import annotations

import re
import shutil
import threading
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

import mss
import numpy as np

from .win32_utils import find_roblox_client_rect, get_primary_screen_size, user32

VK_LBUTTON = 0x01
TEMP_CAPTURES_DIR = Path(__file__).resolve().parent.parent / "temp_captures"


def sanitize_rod_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip().lower()).strip("_")
    return cleaned or "custom_rod"


def get_temp_storage_mb() -> float:
    if not TEMP_CAPTURES_DIR.exists():
        return 0.0
    total = sum(f.stat().st_size for f in TEMP_CAPTURES_DIR.rglob("*") if f.is_file())
    return total / (1024.0 * 1024.0)


def clear_temp_captures(rod_name: Optional[str] = None) -> None:
    if not TEMP_CAPTURES_DIR.exists():
        return
    if rod_name:
        target = TEMP_CAPTURES_DIR / sanitize_rod_name(rod_name)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
    else:
        shutil.rmtree(TEMP_CAPTURES_DIR, ignore_errors=True)


class SampleRecorder:
    """Captures cropped track-bar ROI frames at 20 FPS while the user fishes manually."""

    def __init__(self, resolve_roi_fn) -> None:
        self._resolve_roi = resolve_roi_fn
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._rod_name: str = ""
        self._frame_count: int = 0
        self._chunk_count: int = 0
        self._out_dir: Optional[Path] = None
        self._last_error: str = ""

    @property
    def is_recording(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def get_stats(self) -> Tuple[bool, str, int, float]:
        """Return (is_recording, rod_name, frames_recorded, total_temp_mb)."""
        with self._lock:
            return (
                self.is_recording,
                self._rod_name,
                self._frame_count,
                get_temp_storage_mb(),
            )

    def start(self, rod_name: str, fps: int = 20) -> Path:
        if self.is_recording:
            self.stop()
        safe_name = sanitize_rod_name(rod_name)
        out_dir = TEMP_CAPTURES_DIR / safe_name
        out_dir.mkdir(parents=True, exist_ok=True)

        # Continue numbering if user records additional catches for the same rod
        existing = sorted(out_dir.glob("chunk_*.npz"))
        start_chunk = len(existing)

        with self._lock:
            self._rod_name = safe_name
            self._frame_count = 0
            self._chunk_count = start_chunk
            self._out_dir = out_dir

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._record_loop,
            args=(out_dir, fps, start_chunk),
            name="AutoFischRecorder",
            daemon=True,
        )
        self._thread.start()
        return out_dir

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None

    def _expand_capture_region(self, roi_mon: Dict[str, int]) -> Dict[str, int]:
        """Add vertical padding above/below track ROI to capture icons, (!) badges, or clock dials."""
        sw, sh = get_primary_screen_size()
        # Use taller top padding when recording Lullaby / metronome rods so the full 180-deg dial is captured
        if "lullaby" in self._rod_name or "composition" in self._rod_name or "metronome" in self._rod_name:
            pad_top = max(40, int(roi_mon["height"] * 3.10), int(roi_mon["width"] * 0.27))
        else:
            pad_top = max(24, int(roi_mon["height"] * 0.90))
        pad_bot = max(14, int(roi_mon["height"] * 0.45))
        pad_x = max(12, int(roi_mon["width"] * 0.04))

        left = max(0, roi_mon["left"] - pad_x)
        top = max(0, roi_mon["top"] - pad_top)
        right = min(sw, roi_mon["left"] + roi_mon["width"] + pad_x)
        bottom = min(sh, roi_mon["top"] + roi_mon["height"] + pad_bot)
        return {
            "left": left,
            "top": top,
            "width": max(40, right - left),
            "height": max(20, bottom - top),
        }

    def _flush_chunk(
        self,
        out_dir: Path,
        chunk_idx: int,
        frames: list[np.ndarray],
        timestamps: list[float],
        lmb_states: list[bool],
        roi_offsets: Tuple[int, int, int, int],
    ) -> None:
        if not frames:
            return
        # Ensure uniform shape inside chunk (in case window resized mid-recording)
        target_shape = frames[0].shape
        aligned = [f for f in frames if f.shape == target_shape]
        if not aligned:
            return
        n = len(aligned)
        path = out_dir / f"chunk_{chunk_idx:03d}.npz"
        np.savez_compressed(
            path,
            frames=np.stack(aligned, axis=0),
            timestamps=np.array(timestamps[:n], dtype=np.float64),
            lmb=np.array(lmb_states[:n], dtype=np.bool_),
            roi_offsets=np.array(roi_offsets, dtype=np.int32),
        )

    def _record_loop(self, out_dir: Path, fps: int, start_chunk: int) -> None:
        dt = 1.0 / max(5, fps)
        chunk_idx = start_chunk
        buf_frames: list[np.ndarray] = []
        buf_ts: list[float] = []
        buf_lmb: list[bool] = []
        last_offsets = (0, 0, 0, 0)

        mss_cls = getattr(mss, "MSS", mss.mss)
        with mss_cls() as sct:
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                try:
                    roi_mon, _ = self._resolve_roi()
                    cap_mon = self._expand_capture_region(roi_mon)
                    raw = sct.grab(cap_mon)
                    rgb = (
                        np.frombuffer(raw.bgra, dtype=np.uint8)
                        .reshape((raw.height, raw.width, 4))[:, :, 2::-1]
                        .copy()
                    )
                    # Store where the exact track ROI sits inside this padded capture
                    offsets = (
                        roi_mon["left"] - cap_mon["left"],
                        roi_mon["top"] - cap_mon["top"],
                        roi_mon["width"],
                        roi_mon["height"],
                    )

                    # Flush early if capture dimensions changed
                    if buf_frames and rgb.shape != buf_frames[0].shape:
                        self._flush_chunk(out_dir, chunk_idx, buf_frames, buf_ts, buf_lmb, last_offsets)
                        chunk_idx += 1
                        buf_frames.clear()
                        buf_ts.clear()
                        buf_lmb.clear()

                    lmb_down = bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
                    buf_frames.append(rgb)
                    buf_ts.append(t0)
                    buf_lmb.append(lmb_down)
                    last_offsets = offsets

                    with self._lock:
                        self._frame_count += 1

                    # Flush every 100 frames (~5 seconds at 20 FPS)
                    if len(buf_frames) >= 100:
                        self._flush_chunk(out_dir, chunk_idx, buf_frames, buf_ts, buf_lmb, last_offsets)
                        chunk_idx += 1
                        buf_frames.clear()
                        buf_ts.clear()
                        buf_lmb.clear()
                except Exception as exc:
                    with self._lock:
                        self._last_error = str(exc)

                rem = dt - (time.perf_counter() - t0)
                if rem > 0.002:
                    self._stop_event.wait(timeout=rem)

        # Flush remaining frames on stop
        if buf_frames:
            self._flush_chunk(out_dir, chunk_idx, buf_frames, buf_ts, buf_lmb, last_offsets)
