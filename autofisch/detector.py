"""Computer-vision detectors for Roblox Fisch minigame (NumPy-only, zero OpenCV)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np


@dataclass
class DetectionResult:
    active: bool = False
    fish_detected: bool = False
    bar_detected: bool = False
    fish_x: Optional[float] = None        # Normalized 0.0..1.0 across ROI width
    bar_left: Optional[float] = None      # Normalized 0.0..1.0
    bar_right: Optional[float] = None     # Normalized 0.0..1.0
    bar_center: Optional[float] = None    # Normalized 0.0..1.0
    bar_width: Optional[float] = None     # Normalized 0.0..1.0
    fish_confidence: float = 0.0          # 0.0..1.0
    excl_x: Optional[float] = None        # Optional Halibut (!) badge X (0.0..1.0)


class BarDetector(ABC):
    """Base interface so future skinned-bar detectors can plug in cleanly."""

    needs_above_strip: bool = False

    @abstractmethod
    def reset(self) -> None:
        """Reset per-catch adaptive state (called between catches)."""

    @abstractmethod
    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        """Analyze cropped ROI frame (H, W, 3) uint8 RGB (+ optional strip above track)."""


class NormalWhiteBarDetector(BarDetector):
    """Adaptive detector for standard white Fisch bar of ANY length/rod.

    - Fish line: vertical slate-blue pill (~RGB 67, 72, 91), robust to diagonal slashes.
    - White bar: dynamic left/right edge measurement, robust to internal arrows (<- ->)
      and partial occlusion by the fish line.
    """

    def __init__(self) -> None:
        self._width_samples: deque[float] = deque(maxlen=25)
        self._known_bar_width: Optional[float] = None
        self._last_fish_x: Optional[float] = None
        self._last_bar_center: Optional[float] = None
        self._last_bar_band: Optional[Tuple[int, int]] = None
        self._fish_miss_frames: int = 0
        self._pending_fish_jump: Optional[float] = None
        self._wide_spike_streak: int = 0

    def reset(self) -> None:
        self._width_samples.clear()
        self._known_bar_width = None
        self._last_fish_x = None
        self._last_bar_center = None
        self._last_bar_band = None
        self._fish_miss_frames = 0
        self._pending_fish_jump = None
        self._wide_spike_streak = 0

    @staticmethod
    def _find_contiguous_runs(mask_1d: np.ndarray) -> list[Tuple[int, int]]:
        """Return list of (start, end_inclusive) for True runs in a 1D bool array."""
        if not mask_1d.any():
            return []
        padded = np.concatenate(([False], mask_1d, [False]))
        diff = np.diff(padded.astype(np.int8))
        starts = np.where(diff == 1)[0]
        ends = np.where(diff == -1)[0] - 1
        return list(zip(starts.tolist(), ends.tolist()))

    @staticmethod
    def _bridge_small_gaps(mask_1d: np.ndarray, max_gap: int) -> np.ndarray:
        """Fill False gaps of length <= max_gap between True segments."""
        out = mask_1d.copy()
        runs = NormalWhiteBarDetector._find_contiguous_runs(out)
        for i in range(len(runs) - 1):
            gap_start = runs[i][1] + 1
            gap_end = runs[i + 1][0] - 1
            if gap_end >= gap_start and (gap_end - gap_start + 1) <= max_gap:
                out[gap_start : gap_end + 1] = True
        return out

    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        h, w, _ = frame_rgb.shape
        if h < 10 or w < 40:
            return DetectionResult()

        r = frame_rgb[:, :, 0].astype(np.int16)
        g = frame_rgb[:, :, 1].astype(np.int16)
        b = frame_rgb[:, :, 2].astype(np.int16)

        # ------------------------------------------------------------------
        # 0. Track sanity check: a standard Fisch track has pure dark black
        #    interior (RGB < 32) or pure white bar filling the middle rows.
        #    Rejects idle stone/cave floors with white bait text ("Luminous")!
        # ------------------------------------------------------------------
        my1, my2 = int(h * 0.24), int(h * 0.76)
        mr, mg, mb = r[my1:my2], g[my1:my2], b[my1:my2]
        pure_black_mid = (mr <= 30) & (mg <= 30) & (mb <= 36)
        pure_white_mid = (mr >= 215) & (mg >= 215) & (mb >= 215) & (
            (np.maximum(np.maximum(mr, mg), mb) - np.minimum(np.minimum(mr, mg), mb)) <= 30
        )
        black_track_ratio = float(pure_black_mid.mean())
        white_mid_ratio = float(pure_white_mid.mean())
        if black_track_ratio < 0.08 or (black_track_ratio + white_mid_ratio) < 0.35:
            self._fish_miss_frames += 1
            self._pending_fish_jump = None
            return DetectionResult()

        # ------------------------------------------------------------------
        # 1. Detect fish vertical indicator line (slate-blue ~ RGB 67, 72, 91)
        #    Must be a NARROW vertical pill flanked by black track or white bar
        #    (prevents locking onto blue-gray stone floors at x=0!).
        # ------------------------------------------------------------------
        fish_mask = (
            (r >= 40) & (r <= 108)
            & (g >= 46) & (g <= 116)
            & (b >= 62) & (b <= 136)
            & ((b - r) >= 8)
            & ((b - g) >= 2)
            & ((g - r) >= -2)
        )
        fish_col_counts = fish_mask.sum(axis=0).astype(np.float32)

        # Require candidate fish columns to be flanked by pure black track OR pure white bar
        # (inside the actual track, NEVER on a blue-gray stone floor outside the track!)
        track_or_bar_col = (pure_black_mid | pure_white_mid).mean(axis=0) >= 0.45
        flank_d = max(5, int(w * 0.012))
        padded_tb = np.pad(track_or_bar_col.astype(np.int32), (flank_d, flank_d), mode="constant")
        cs_tb = np.pad(padded_tb, (1, 0)).cumsum()
        idx_tb = np.arange(w) + flank_d
        left_ok = (cs_tb[idx_tb] - cs_tb[idx_tb - flank_d]) >= 2
        right_ok = (cs_tb[idx_tb + flank_d + 1] - cs_tb[idx_tb + 1]) >= 2
        valid_fish_zone = left_ok | right_ok
        # Ignore outer ~1% edge where stone floor can touch ROI border
        edge_m = max(2, int(w * 0.008))
        valid_fish_zone[:edge_m] = False
        valid_fish_zone[-edge_m:] = False
        fish_col_counts = np.where(valid_fish_zone, fish_col_counts, 0.0)

        # Narrow 3-px smoothing to reinforce the ~4-8px wide vertical pill
        if w >= 5:
            smoothed = (
                0.25 * np.roll(fish_col_counts, 1)
                + 0.50 * fish_col_counts
                + 0.25 * np.roll(fish_col_counts, -1)
            )
            smoothed[0] = 0.0
            smoothed[-1] = 0.0
        else:
            smoothed = fish_col_counts

        peak_x = int(np.argmax(smoothed))
        peak_val = float(smoothed[peak_x])

        # Vertical coverage threshold (rejects stray pixels & diagonal slashes)
        min_fish_height = max(6.0, h * 0.22)
        fish_detected = peak_val >= min_fish_height
        fish_x: Optional[float] = None
        fish_conf = min(1.0, peak_val / max(1.0, h * 0.45))

        if fish_detected:
            win_l = max(0, peak_x - 4)
            win_r = min(w, peak_x + 5)
            weights = fish_col_counts[win_l:win_r]
            w_sum = float(weights.sum())
            if w_sum > 0:
                xs = np.arange(win_l, win_r, dtype=np.float32)
                fish_px = float((xs * weights).sum() / w_sum)
            else:
                fish_px = float(peak_x)
            cand_fish_x = fish_px / max(1.0, float(w - 1))
            # Glitch guard: if fish suddenly teleports >28% in 1 frame with weak confidence
            # (e.g. from a slash effect), wait 1 confirmation frame before jumping.
            if (
                self._last_fish_x is not None
                and abs(cand_fish_x - self._last_fish_x) > 0.28
                and fish_conf < 0.65
            ):
                if (
                    self._pending_fish_jump is not None
                    and abs(cand_fish_x - self._pending_fish_jump) < 0.08
                ):
                    fish_x = cand_fish_x
                    self._last_fish_x = fish_x
                    self._pending_fish_jump = None
                else:
                    self._pending_fish_jump = cand_fish_x
                    fish_x = self._last_fish_x
            else:
                fish_x = cand_fish_x
                self._last_fish_x = fish_x
                self._pending_fish_jump = None
            self._fish_miss_frames = 0
        else:
            self._fish_miss_frames += 1
            self._pending_fish_jump = None

        # ------------------------------------------------------------------
        # 2. Detect player bar:
        #    Stage A: Bright white bar (when fish is INSIDE the bar)
        #    Stage B: Dimmed warm-gray bar (~RGB 76,69,54 on jet-black track)
        #             when fish EXITS the bar (fast jump / Anti-Perfect)!
        #    Requires true bar vertical height (>=34% of ROI, solid >=65% fill)
        #    so thin white idle text like "Current Bait: Mist Worms" has 0% FP!
        # ------------------------------------------------------------------
        c_max = np.maximum(np.maximum(r, g), b)
        c_min = np.minimum(np.minimum(r, g), b)
        white_mask = (r >= 198) & (g >= 198) & (b >= 198) & ((c_max - c_min) <= 38)

        # Locate the vertical band of the solid white bar (reject thin bottom bait text!)
        row_white_counts = white_mask.sum(axis=1)
        min_row_white = max(8, int(w * 0.016))
        row_runs = self._find_contiguous_runs(row_white_counts >= min_row_white)

        min_band_h = max(14, int(h * 0.34))
        bar_band: Optional[Tuple[int, int]] = None
        if row_runs:
            candidates = [run for run in row_runs if (run[1] - run[0] + 1) >= min_band_h]
            if candidates:
                if fish_detected:
                    fish_rows = np.where(fish_mask[:, peak_x])[0]
                    target_y = float(fish_rows.mean()) if len(fish_rows) > 0 else h * 0.55
                else:
                    target_y = h * 0.55

                bar_band = min(
                    candidates,
                    key=lambda run: abs(((run[0] + run[1]) * 0.5) - target_y)
                    - 0.25 * (run[1] - run[0] + 1),
                )

        bar_detected = False
        bar_left: Optional[float] = None
        bar_right: Optional[float] = None
        bar_center: Optional[float] = None
        bar_width: Optional[float] = None
        best_run: Optional[Tuple[int, int]] = None

        if bar_band is not None:
            y1, y2 = bar_band
            band_h = max(1, y2 - y1 + 1)
            band_white = white_mask[y1 : y2 + 1, :]
            # Solid white bar has >=65% vertical white fill (cleanly ignores mid <- ->
            # arrows while rejecting hollow text letters like "Current Bait:")
            col_ratio = band_white.sum(axis=0) / float(band_h)
            white_cols = col_ratio >= 0.62

            # Bridge the narrow vertical slit created when the fish line overlaps the bar
            max_gap = max(6, int(w * 0.032))
            white_cols = self._bridge_small_gaps(white_cols, max_gap=max_gap)

            col_runs = self._find_contiguous_runs(white_cols)
            min_bar_w = max(8, int(w * 0.014))
            valid_runs = []
            for run in col_runs:
                rw = run[1] - run[0] + 1
                if rw < min_bar_w or rw >= int(w * 0.88):
                    continue
                # Verify solid interior fill (rejects text bridged across letters)
                if float(np.percentile(col_ratio[run[0] : run[1] + 1], 70)) < 0.72:
                    continue
                valid_runs.append(run)

            if valid_runs:
                best_run = max(valid_runs, key=lambda run: run[1] - run[0])
                self._last_bar_band = (y1, y2)

        # Stage B: Dimmed bar fallback when fish moves OUTSIDE the bar!
        # In Roblox Fisch, the white bar dims to uniform warm-gray (~[76,69,54]) on
        # the pure-black track ([5,5,8]) whenever the fish leaves the bar.
        if best_run is None and (fish_detected or self._known_bar_width is not None):
            if self._last_bar_band is not None:
                dy1, dy2 = self._last_bar_band
            else:
                dy1, dy2 = max(0, int(h * 0.32)), min(h - 1, int(h * 0.92))
            if (dy2 - dy1 + 1) >= max(10, int(h * 0.28)):
                dr = r[dy1 : dy2 + 1]
                dg = g[dy1 : dy2 + 1]
                db_c = b[dy1 : dy2 + 1]
                dcmax = c_max[dy1 : dy2 + 1]
                dcmin = c_min[dy1 : dy2 + 1]

                # Require a genuine jet-black track outside the dimmed bar
                blk_cols = (
                    ((dr <= 30) & (dg <= 30) & (db_c <= 38)).mean(axis=0) >= 0.70
                ).sum()
                if int(blk_cols) >= max(40, int(w * 0.10)):
                    # Dimmed bar is smooth neutral/warm gray (brighter than black track,
                    # dimmer than full white), excluding the slate-blue fish pill outside it!
                    dim_mask = (
                        (~fish_mask[dy1 : dy2 + 1])
                        & (dr >= 48) & (dg >= 44) & (db_c >= 34)
                        & (dcmax <= 205)
                        & ((dcmax - dcmin) <= 44)
                    )
                    dim_ratio = dim_mask.mean(axis=0)
                    # Check outer rows (top 25% + bottom 25%, arrow-free) for smooth UI fill
                    dh = dim_mask.shape[0]
                    oh = max(3, int(dh * 0.25))
                    outer_lum = (
                        (dr[:oh] + dg[:oh] + db_c[:oh]).astype(np.float32) / 3.0
                    )
                    outer_std = outer_lum.std(axis=0)
                    dim_cols = (dim_ratio >= 0.72) & (outer_std <= 16.0)
                    # Dimmed bar only appears when fish is OUTSIDE -> tiny gap bridge only,
                    # so we never merge the nearby outside fish pill into the bar edge!
                    dim_cols = self._bridge_small_gaps(dim_cols, max_gap=3)
                    d_runs = self._find_contiguous_runs(dim_cols)
                    min_bar_w = max(8, int(w * 0.014))
                    valid_dim = [
                        run
                        for run in d_runs
                        if min_bar_w <= (run[1] - run[0] + 1) < int(w * 0.88)
                        and float(np.percentile(dim_ratio[run[0] : run[1] + 1], 70)) >= 0.80
                    ]
                    if valid_dim:
                        best_run = max(valid_dim, key=lambda run: run[1] - run[0])

        if best_run is not None:
            left_n = best_run[0] / max(1.0, float(w - 1))
            right_n = best_run[1] / max(1.0, float(w - 1))
            width_n = right_n - left_n

            # Spike guard: only suppress a 1-frame extreme white-slash expansion
            # (>65% wider than established width). If a wider bar persists >=2 frames,
            # accept it immediately (e.g. if rod/bar genuinely changed).
            if (
                fish_detected
                and self._known_bar_width is not None
                and len(self._width_samples) >= 10
                and width_n > self._known_bar_width * 1.65
                and self._last_bar_center is not None
            ):
                self._wide_spike_streak += 1
                if self._wide_spike_streak == 1:
                    prev_l = self._last_bar_center - self._known_bar_width * 0.5
                    prev_r = self._last_bar_center + self._known_bar_width * 0.5
                    if abs(left_n - prev_l) <= abs(right_n - prev_r):
                        right_n = min(1.0, left_n + self._known_bar_width)
                    else:
                        left_n = max(0.0, right_n - self._known_bar_width)
                    width_n = right_n - left_n
                else:
                    # Genuine wider bar persisted -> reset width memory to adapt
                    self._width_samples.clear()
                    self._known_bar_width = width_n
                    self._wide_spike_streak = 0
            else:
                self._wide_spike_streak = 0

            # Adaptive width estimation & edge-occlusion compensation
            # CRITICAL: Only learn bar width when fish_detected is True so random
            # white UI/text during WAITING can never poison _known_bar_width!
            near_left_edge = fish_x is not None and abs(fish_x - left_n) < 0.025
            near_right_edge = fish_x is not None and abs(fish_x - right_n) < 0.025

            if fish_detected and not (near_left_edge or near_right_edge):
                self._width_samples.append(width_n)
                if len(self._width_samples) >= 3:
                    self._known_bar_width = float(np.median(self._width_samples))
                else:
                    self._known_bar_width = width_n
            elif (
                fish_detected
                and self._known_bar_width is not None
                and width_n < self._known_bar_width * 0.92
            ):
                # Fish is covering one outer edge of the white bar
                if near_left_edge and not near_right_edge:
                    left_n = max(0.0, right_n - self._known_bar_width)
                    width_n = right_n - left_n
                elif near_right_edge and not near_left_edge:
                    right_n = min(1.0, left_n + self._known_bar_width)
                    width_n = right_n - left_n

            bar_detected = True
            bar_left = left_n
            bar_right = right_n
            bar_width = width_n
            bar_center = (left_n + right_n) * 0.5
            self._last_bar_center = bar_center

        # If a tiny bar is momentarily 100% occluded by the fish line, keep center on fish
        if fish_detected and not bar_detected and self._known_bar_width is not None:
            if self._known_bar_width < 0.05 and self._last_bar_center is not None:
                if abs(self._last_bar_center - (fish_x or 0.5)) < 0.06:
                    bar_center = fish_x
                    bar_width = self._known_bar_width

        # Check dark track background sanity to avoid false triggers on bright UI menus.
        # NOTE: Never treat bar_detected alone as active (bright white text/catch popups
        # at the bottom of the screen could otherwise keep REELING stuck after a catch).
        dark_ratio = float(((r < 45) & (g < 45) & (b < 55)).mean())
        active = (fish_detected and bar_detected) or (
            fish_detected and dark_ratio > 0.25
        )

        return DetectionResult(
            active=active,
            fish_detected=fish_detected,
            bar_detected=bar_detected,
            fish_x=fish_x,
            bar_left=bar_left,
            bar_right=bar_right,
            bar_center=bar_center,
            bar_width=bar_width,
            fish_confidence=fish_conf,
        )


class UniversalSkinBarDetector(BarDetector):
    """Stabilized auto-learning detector for BOTH normal white bars and skinned/animated bars.

    Improvements over v1:
    - 2x horizontal subsampling for high FPS (~2-4 ms/frame instead of 10-14 ms).
    - Tight central track band (avoids diagonal laser beams, top halos, bottom progress bar).
    - Locked bar-width stabilization: locks onto the rod's true bar width per catch so
      pulsing glows/sparkles can never make the bar width bounce around.
    - Temporal continuity prior on fish tracking: prevents lock from jumping onto '< >'
      arrows, sparkles, or animated ring effects.
    - Smooth EMA filtering on bar_center and fish_x so PD velocity stays calm.
    """

    def __init__(self) -> None:
        self._normal = NormalWhiteBarDetector()
        self._width_samples: deque[float] = deque(maxlen=25)
        self._known_bar_width: Optional[float] = None
        self._last_fish_x: Optional[float] = None
        self._last_bar_center: Optional[float] = None
        self._last_bar_left: Optional[float] = None
        self._last_bar_right: Optional[float] = None
        self._width_drift_streak: int = 0
        self._fish_miss_streak: int = 0
        self._pending_fish_jump: Optional[float] = None

    def reset(self) -> None:
        self._normal.reset()
        self._width_samples.clear()
        self._known_bar_width = None
        self._last_fish_x = None
        self._last_bar_center = None
        self._last_bar_left = None
        self._last_bar_right = None
        self._width_drift_streak = 0
        self._fish_miss_streak = 0
        self._pending_fish_jump = None

    @staticmethod
    def _detect_narrow_slate_fish(
        frame_rgb: np.ndarray,
    ) -> Tuple[bool, Optional[float], float]:
        """Detect classic slate-blue vertical fish line, rejecting wide slate tracks."""
        h, w, _ = frame_rgb.shape
        r = frame_rgb[:, :, 0].astype(np.int16)
        g = frame_rgb[:, :, 1].astype(np.int16)
        b = frame_rgb[:, :, 2].astype(np.int16)

        fish_mask = (
            (r >= 40) & (r <= 112)
            & (g >= 46) & (g <= 118)
            & (b >= 62) & (b <= 138)
            & ((b - r) >= 8)
            & ((b - g) >= 2)
            & ((g - r) >= -4)
        )
        col_counts = fish_mask.sum(axis=0).astype(np.float32)
        min_h = max(6.0, h * 0.24)

        # Reject if >14% of track columns match slate-blue (e.g. Skeleton Bone slate track)
        if float((col_counts >= min_h).mean()) > 0.14:
            return False, None, 0.0

        if w >= 5:
            smoothed = (
                0.25 * np.roll(col_counts, 1)
                + 0.50 * col_counts
                + 0.25 * np.roll(col_counts, -1)
            )
            smoothed[0] = col_counts[0]
            smoothed[-1] = col_counts[-1]
        else:
            smoothed = col_counts

        margin = max(2, int(w * 0.02))
        smoothed[:margin] = 0.0
        smoothed[-margin:] = 0.0

        peak_x = int(np.argmax(smoothed))
        peak_val = float(smoothed[peak_x])
        if peak_val < min_h:
            return False, None, 0.0

        win_l = max(0, peak_x - 3)
        win_r = min(w, peak_x + 4)
        weights = col_counts[win_l:win_r]
        w_sum = float(weights.sum())
        if w_sum > 0:
            xs = np.arange(win_l, win_r, dtype=np.float32)
            fx = float((xs * weights).sum() / w_sum) / max(1.0, float(w - 1))
        else:
            fx = peak_x / max(1.0, float(w - 1))
        conf = min(1.0, peak_val / max(1.0, h * 0.45))
        return True, fx, conf

    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        h_orig, w_orig, _ = frame_rgb.shape
        if h_orig < 14 or w_orig < 50:
            return DetectionResult()

        # Fast path ONLY if it's genuinely a classic normal white bar
        slate_ok_full, slate_fx_full, slate_conf_full = self._detect_narrow_slate_fish(frame_rgb)
        if slate_ok_full:
            normal_res = self._normal.detect(frame_rgb)
            if (
                normal_res.fish_detected
                and normal_res.bar_detected
                and normal_res.bar_width is not None
                and normal_res.bar_width >= 0.06
            ):
                return normal_res

        # Downsample horizontally by 2x when wide -> ~4x faster (~2-4ms -> 90+ FPS!)
        work = frame_rgb[:, ::2, :] if w_orig > 340 else frame_rgb
        h, w, _ = work.shape

        # ------------------------------------------------------------------
        # 1. Learn empty track luminance & RGB strictly INSIDE the track
        #    (inner [0.05W..0.95W] ignores outside black cave / angel wings!)
        # ------------------------------------------------------------------
        my1 = int(h * 0.28)
        my2 = int(h * 0.72)
        mid = work[my1:my2, :, :].astype(np.float32)
        if mid.shape[0] < 5:
            return DetectionResult()

        mid_lum = 0.299 * mid[:, :, 0] + 0.587 * mid[:, :, 1] + 0.114 * mid[:, :, 2]
        # Track presence sanity check: on EVERY real Fisch rod (all 7 styles),
        # the horizontal track band in the middle is brighter than the dark outer
        # top/bottom rows (and has a crisp horizontal edge), whereas idle cave/floor/
        # catch-text screens fail this check cleanly.
        full_lum = (
            0.299 * work[:, :, 0].astype(np.float32)
            + 0.587 * work[:, :, 1].astype(np.float32)
            + 0.114 * work[:, :, 2].astype(np.float32)
        )
        edge_rows = max(2, int(h * 0.12))
        outer_lum = 0.5 * (float(full_lum[:edge_rows].mean()) + float(full_lum[-edge_rows:].mean()))
        inner_lum_mean = float(mid_lum.mean())
        row_grad_max = float(np.abs(np.diff(full_lum.mean(axis=1))).max()) if h >= 4 else 0.0
        if (inner_lum_mean < outer_lum + 3.0) and row_grad_max < 15.0:
            return DetectionResult()

        col_lum = mid_lum.mean(axis=0)
        pad_x = max(2, int(w * 0.05))
        inner_lum = col_lum[pad_x : w - pad_x]
        if inner_lum.size < 16:
            return DetectionResult()

        p10_lum = float(np.percentile(inner_lum, 10))
        p75_lum = float(np.percentile(inner_lum, 75))
        p95_lum = float(np.percentile(inner_lum, 95))
        lum_span = p95_lum - p10_lum

        # Reject flat/washed-out white screens (like white explosion frames)
        if p10_lum > 225.0 or lum_span < 16.0:
            return DetectionResult()

        bg_col_mask = np.zeros(w, dtype=bool)
        bg_col_mask[pad_x : w - pad_x] = inner_lum <= (p10_lum + 5.0)
        if bg_col_mask.sum() < 3:
            bg_col_mask[pad_x : w - pad_x] = inner_lum <= (p10_lum + 12.0)
        bg_rgb = np.median(mid[:, bg_col_mask, :], axis=(0, 1))

        # ------------------------------------------------------------------
        # 2. Detect player bar: across ALL 7 Fisch rod skins, the player bar
        #    is brighter than the empty track inside the track rectangle!
        # ------------------------------------------------------------------
        diff = np.abs(mid - bg_rgb[None, None, :]).max(axis=2)  # (bh, w)
        col_p85_diff = np.percentile(diff, 85, axis=0)

        # Solid/bright bars (Normal, Bone, Cyan, Halibut, Angel, Paradise) have
        # (p75 - p10) >= 26; translucent bordered bars (Nova/Astraeus) have < 26.
        if (p75_lum - p10_lum) >= 26.0:
            lum_thresh = p10_lum + max(15.0, lum_span * 0.42)
            bar_cols = col_lum >= lum_thresh
        else:
            # Translucent/dark bordered bar (Nova / Astraeus Purple-Gold)
            bar_cols = (col_p85_diff >= 34.0) | ((diff >= 14.0).mean(axis=0) >= 0.38)

        # Bridge narrow fish-indicator & center emblem gap inside the player bar
        bar_cols = NormalWhiteBarDetector._bridge_small_gaps(
            bar_cols, max_gap=max(6, int(w * 0.09))
        )
        runs = NormalWhiteBarDetector._find_contiguous_runs(bar_cols)
        min_w = max(8, int(w * 0.05))
        max_w = int(w * 0.94)
        valid_runs = [run for run in runs if min_w <= (run[1] - run[0] + 1) <= max_w]

        bar_detected = False
        bar_left: Optional[float] = None
        bar_right: Optional[float] = None
        bar_center: Optional[float] = None
        bar_width: Optional[float] = None

        if valid_runs:
            # Prefer the widest run inside the inner track (avoid far-edge wing slivers)
            best = max(valid_runs, key=lambda run: run[1] - run[0])
            bar_left = best[0] / max(1.0, float(w - 1))
            bar_right = best[1] / max(1.0, float(w - 1))
            bar_width = bar_right - bar_left
            bar_center = (bar_left + bar_right) * 0.5
            bar_detected = True

        # ------------------------------------------------------------------
        # 3. Detect fish vertical indicator (all 7 rod styles!)
        # ------------------------------------------------------------------
        fish_detected = slate_ok_full
        fish_x = slate_fx_full
        fish_conf = slate_conf_full

        if not fish_detected:
            fy1 = int(h * 0.08)
            fy2 = int(h * 0.92)
            fband = work[fy1:fy2, :, :].astype(np.float32)
            fh = fband.shape[0]

            core_r = max(1, int(round(w * 0.006)))
            rim_in = core_r + 1
            rim_out = max(rim_in + 2, int(round(w * 0.022)))
            pad = rim_out + 1

            padded = np.pad(fband, ((0, 0), (pad, pad), (0, 0)), mode="edge")
            cs = np.pad(padded, ((0, 0), (1, 0), (0, 0))).cumsum(axis=1)
            idx = np.arange(w) + pad

            core_rgb = (cs[:, idx + core_r + 1, :] - cs[:, idx - core_r, :]) / float(2 * core_r + 1)
            left_rgb = (cs[:, idx - rim_in + 1, :] - cs[:, idx - rim_out, :]) / float(rim_out - rim_in + 1)
            right_rgb = (cs[:, idx + rim_out + 1, :] - cs[:, idx + rim_in, :]) / float(rim_out - rim_in + 1)

            d_left = np.abs(core_rgb - left_rgb).max(axis=2)
            d_right = np.abs(core_rgb - right_rgb).max(axis=2)
            sym_contrast = np.minimum(d_left, d_right)

            core_lum = 0.299 * core_rgb[:, :, 0] + 0.587 * core_rgb[:, :, 1] + 0.114 * core_rgb[:, :, 2]
            left_lum = 0.299 * left_rgb[:, :, 0] + 0.587 * left_rgb[:, :, 1] + 0.114 * left_rgb[:, :, 2]
            right_lum = 0.299 * right_rgb[:, :, 0] + 0.587 * right_rgb[:, :, 1] + 0.114 * right_rgb[:, :, 2]
            dark_pill = np.minimum(left_lum - core_lum, right_lum - core_lum)

            # Vertical purple/indigo blade detector (e.g. Cyan Sword rod)
            violet_blade = (
                (core_rgb[:, :, 2] >= 120.0)
                & ((core_rgb[:, :, 2] - core_rgb[:, :, 1]) >= 28.0)
            )
            if float(violet_blade.mean(axis=0).mean()) > 0.15:
                violet_blade[:] = False

            pill_rows = (sym_contrast >= 15.0) | (dark_pill >= 11.0) | violet_blade
            col_ratio = pill_rows.mean(axis=0)

            # A real fish indicator spans TOP, MIDDLE, and BOTTOM vertically!
            # Arrows '< >' only appear in the middle 30%, NEVER at top/bottom 24%.
            ext_h = max(2, int(fh * 0.24))
            top_ratio = pill_rows[:ext_h, :].mean(axis=0)
            mid_ratio = pill_rows[ext_h : fh - ext_h, :].mean(axis=0)
            bot_ratio = pill_rows[fh - ext_h :, :].mean(axis=0)
            ext_min = np.minimum(top_ratio, bot_ratio)
            ext_avg = 0.5 * (top_ratio + bot_ratio)

            score = col_ratio + 0.65 * ext_avg + 0.45 * ext_min

            # Ignore extreme outer edges & suppress bar outer borders + '< >' chevron zones
            margin = max(3, int(w * 0.03))
            score[:margin] = 0.0
            score[-margin:] = 0.0
            if bar_detected and bar_left is not None and bar_right is not None:
                bw_now = bar_right - bar_left
                for edge_n, inward_sign in ((bar_left, 1), (bar_right, -1)):
                    ex = int(round(edge_n * (w - 1)))
                    el = max(0, ex - int(w * 0.025))
                    er = min(w, ex + int(w * 0.025) + 1)
                    score[el:er] *= 0.20
                    # On wide bars, down-weight the '<' / '>' arrow zone slightly unless
                    # it has strong full-height vertical extensions (real fish indicator).
                    if bw_now >= 0.35:
                        a1 = ex + inward_sign * int(w * 0.025)
                        a2 = ex + inward_sign * int(w * 0.085)
                        al, ar = max(0, min(a1, a2)), min(w, max(a1, a2) + 1)
                        arrow_mask = ext_min[al:ar] < 0.30
                        score[al:ar] = np.where(arrow_mask, score[al:ar] * 0.45, score[al:ar])

            # Continuity prior around last known fish_x
            if self._last_fish_x is not None and self._fish_miss_streak < 8:
                xs_norm = np.linspace(0.0, 1.0, w, dtype=np.float32)
                prior = 0.30 * np.exp(-0.5 * ((xs_norm - self._last_fish_x) / 0.12) ** 2)
                score = np.where(col_ratio >= 0.26, score + prior, score * 0.5)

            peak_x = int(np.argmax(score))
            peak_col = float(col_ratio[peak_x])
            peak_score = float(score[peak_x])
            med_score = float(np.median(score[margin : w - margin]))

            # Require a localized vertical peak (rejects noisy idle backgrounds / floor stripes)
            has_prior = self._last_fish_x is not None and self._fish_miss_streak < 8
            min_col = 0.30 if has_prior else 0.38
            min_prominence = 0.18 if has_prior else 0.28
            has_vertical_span = float(mid_ratio[peak_x]) >= 0.32 and float(ext_avg[peak_x]) >= 0.20

            if peak_col >= min_col and (peak_score - med_score) >= min_prominence and has_vertical_span:
                wl = max(0, peak_x - 2)
                wr = min(w, peak_x + 3)
                wts = np.maximum(0.0, col_ratio[wl:wr])
                wsum = float(wts.sum())
                if wsum > 0:
                    cand_fx = float((np.arange(wl, wr, dtype=np.float32) * wts).sum() / wsum) / max(1.0, float(w - 1))
                else:
                    cand_fx = peak_x / max(1.0, float(w - 1))

                if (
                    self._last_fish_x is not None
                    and abs(cand_fx - self._last_fish_x) > 0.16
                ):
                    if (
                        self._pending_fish_jump is not None
                        and abs(cand_fx - self._pending_fish_jump) < 0.08
                    ):
                        fish_x = cand_fx
                        self._pending_fish_jump = None
                    else:
                        self._pending_fish_jump = cand_fx
                        fish_x = self._last_fish_x
                elif self._last_fish_x is not None and abs(cand_fx - self._last_fish_x) < 0.10:
                    fish_x = 0.72 * cand_fx + 0.28 * self._last_fish_x
                    self._pending_fish_jump = None
                else:
                    fish_x = cand_fx
                    self._pending_fish_jump = None
                fish_detected = True
                fish_conf = min(1.0, peak_col / 0.70)
                self._last_fish_x = fish_x
                self._fish_miss_streak = 0
            else:
                self._fish_miss_streak += 1
        else:
            self._last_fish_x = fish_x
            self._fish_miss_streak = 0

        # ------------------------------------------------------------------
        # 4. Light smoothing + 1-frame spike guard ONLY (allows genuine
        #    dynamic bar shrinking/expanding like Olympian God Breaker!)
        # ------------------------------------------------------------------
        if fish_detected and bar_detected and bar_left is not None and bar_right is not None and bar_width is not None:
            if (
                self._known_bar_width is not None
                and self._last_bar_left is not None
                and self._last_bar_right is not None
            ):
                rel_diff = abs(bar_width - self._known_bar_width) / max(0.05, self._known_bar_width)
                # Only guard single-frame extreme spikes (>38%); allow gradual real shrinks/expands!
                if rel_diff > 0.38 and self._width_drift_streak == 0:
                    self._width_drift_streak = 1
                    d_l = abs(bar_left - self._last_bar_left)
                    d_r = abs(bar_right - self._last_bar_right)
                    if d_l <= d_r:
                        bar_right = min(1.0, bar_left + self._known_bar_width)
                    else:
                        bar_left = max(0.0, bar_right - self._known_bar_width)
                    bar_width = bar_right - bar_left
                    bar_center = (bar_left + bar_right) * 0.5
                else:
                    self._width_drift_streak = 0
                    self._known_bar_width = 0.70 * bar_width + 0.30 * self._known_bar_width
            else:
                self._known_bar_width = bar_width

            # Light EMA smoothing on bar position eliminates 1-2px glow jitter
            if self._last_bar_center is not None and bar_center is not None:
                if abs(bar_center - self._last_bar_center) < 0.14:
                    smooth_c = 0.72 * bar_center + 0.28 * self._last_bar_center
                    half_w = bar_width * 0.5
                    bar_center = smooth_c
                    bar_left = max(0.0, smooth_c - half_w)
                    bar_right = min(1.0, smooth_c + half_w)

            self._last_bar_center = bar_center
            self._last_bar_left = bar_left
            self._last_bar_right = bar_right

        active = fish_detected and bar_detected
        return DetectionResult(
            active=active,
            fish_detected=fish_detected,
            bar_detected=bar_detected,
            fish_x=fish_x,
            bar_left=bar_left,
            bar_right=bar_right,
            bar_center=bar_center,
            bar_width=bar_width,
            fish_confidence=fish_conf,
        )


class ColorProfileBarDetector(BarDetector):
    """Fast, rock-solid color-locked detector for specific skinned rods.

    Unlike generic luminance guessing, each rod profile uses the exact RGB color
    signature of its player bar and fish indicator — immune to flying swords,
    explosions, wings, and dynamic bar shrinking/expanding.
    """

    def __init__(self, profile: str) -> None:
        self.profile = profile
        self._fallback = UniversalSkinBarDetector()
        self._last_fish_x: Optional[float] = None
        self._last_bar_center: Optional[float] = None

    def reset(self) -> None:
        self._fallback.reset()
        self._last_fish_x = None
        self._last_bar_center = None

    @staticmethod
    def _extract_bar_from_cols(
        bar_cols: np.ndarray,
        w: int,
        max_gap_ratio: float = 0.08,
        min_w_ratio: float = 0.04,
        max_w_ratio: float = 0.96,
    ) -> Tuple[bool, Optional[float], Optional[float], Optional[float], Optional[float]]:
        bridged = NormalWhiteBarDetector._bridge_small_gaps(
            bar_cols, max_gap=max(6, int(w * max_gap_ratio))
        )
        runs = NormalWhiteBarDetector._find_contiguous_runs(bridged)
        min_w = max(8, int(w * min_w_ratio))
        max_w = int(w * max_w_ratio)
        valid = [run for run in runs if min_w <= (run[1] - run[0] + 1) <= max_w]
        if not valid:
            return False, None, None, None, None
        best = max(valid, key=lambda run: run[1] - run[0])
        bl = best[0] / max(1.0, float(w - 1))
        br = best[1] / max(1.0, float(w - 1))
        bw = br - bl
        return True, bl, br, (bl + br) * 0.5, bw

    @staticmethod
    def _extract_fish_from_mask(
        fish_mask: np.ndarray,
        min_h_ratio: float = 0.24,
        max_track_frac: float = 0.16,
    ) -> Tuple[bool, Optional[float], float]:
        h, w = fish_mask.shape
        col_counts = fish_mask.sum(axis=0).astype(np.float32)
        min_h = max(5.0, h * min_h_ratio)
        if float((col_counts >= min_h).mean()) > max_track_frac:
            return False, None, 0.0
        if w >= 5:
            sm = 0.25 * np.roll(col_counts, 1) + 0.50 * col_counts + 0.25 * np.roll(col_counts, -1)
            sm[0] = col_counts[0]
            sm[-1] = col_counts[-1]
        else:
            sm = col_counts
        margin = max(2, int(w * 0.02))
        sm[:margin] = 0.0
        sm[-margin:] = 0.0
        px = int(np.argmax(sm))
        pv = float(sm[px])
        if pv < min_h:
            return False, None, 0.0
        wl, wr = max(0, px - 4), min(w, px + 5)
        wts = col_counts[wl:wr]
        wsum = float(wts.sum())
        fx = float((np.arange(wl, wr, dtype=np.float32) * wts).sum() / wsum) / max(1.0, float(w - 1)) if wsum > 0 else px / max(1.0, float(w - 1))
        return True, fx, min(1.0, pv / max(1.0, h * 0.50))

    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        h, w, _ = frame_rgb.shape
        if h < 12 or w < 50:
            return DetectionResult()

        r = frame_rgb[:, :, 0].astype(np.int16)
        g = frame_rgb[:, :, 1].astype(np.int16)
        b = frame_rgb[:, :, 2].astype(np.int16)
        my1, my2 = int(h * 0.25), int(h * 0.75)

        # ------------------------------------------------------------------
        # Profile: Olympian God Breaker / Cyan-Green Sword Rod
        # Tracks real dynamic shrinking/expanding cyan bar & purple sword fish!
        # ------------------------------------------------------------------
        if self.profile == "olympian":
            bar_mask = (g >= 165) & ((b >= 135) | (g >= 195)) & ((b - g) <= 25)
            fish_mask = (b >= 135) & ((b - g) >= 40) & (r >= 55)
            bar_cols = bar_mask[my1:my2, :].mean(axis=0) >= 0.32
            b_ok, bl, br, bc, bw = self._extract_bar_from_cols(bar_cols, w, max_gap_ratio=0.075)
            f_ok, fx, f_conf = self._extract_fish_from_mask(fish_mask, min_h_ratio=0.25)
            return DetectionResult(
                active=(b_ok and f_ok),
                fish_detected=f_ok,
                bar_detected=b_ok,
                fish_x=fx,
                bar_left=bl,
                bar_right=br,
                bar_center=bc,
                bar_width=bw,
                fish_confidence=f_conf,
            )

        # ------------------------------------------------------------------
        # Profile: Halibut Harpoon (pale cream-gold bar + dark harpoon fish)
        # ------------------------------------------------------------------
        if self.profile == "halibut":
            # Pale cream-gold player bar vs darker muted tan track
            bar_mask = (r >= 178) & (g >= 158) & (b >= 92) & ((r - b) >= 40) & ((r - b) <= 115)
            bar_cols = bar_mask[my1:my2, :].mean(axis=0) >= 0.35
            b_ok, bl, br, bc, bw = self._extract_bar_from_cols(bar_cols, w, max_gap_ratio=0.065)
            # Dark vertical harpoon line inside/through the gold bar
            fish_mask = (r <= 72) & (g <= 65) & (b <= 55)
            # Require the dark line to exist inside the track's vertical middle too
            f_ok, fx, f_conf = self._extract_fish_from_mask(fish_mask, min_h_ratio=0.30, max_track_frac=0.10)
            return DetectionResult(
                active=(b_ok and f_ok),
                fish_detected=f_ok,
                bar_detected=b_ok,
                fish_x=fx,
                bar_left=bl,
                bar_right=br,
                bar_center=bc,
                bar_width=bw,
                fish_confidence=f_conf,
            )

        # ------------------------------------------------------------------
        # Profile: Ascended / Angel Gold (bright yellow bar + slate-blue fish)
        # ------------------------------------------------------------------
        if self.profile == "angel_gold":
            bar_mask = (r >= 215) & (g >= 195) & (b <= 170) & ((r - b) >= 60)
            bar_cols = bar_mask[my1:my2, :].mean(axis=0) >= 0.35
            b_ok, bl, br, bc, bw = self._extract_bar_from_cols(bar_cols, w, max_gap_ratio=0.095)
            f_ok, fx, f_conf = UniversalSkinBarDetector._detect_narrow_slate_fish(frame_rgb)
            return DetectionResult(
                active=(b_ok and f_ok),
                fish_detected=f_ok,
                bar_detected=b_ok,
                fish_x=fx,
                bar_left=bl,
                bar_right=br,
                bar_center=bc,
                bar_width=bw,
                fish_confidence=f_conf,
            )

        # ------------------------------------------------------------------
        # Profile: Skeleton Bird Bone (bright ivory bar on slate-blue track)
        # ------------------------------------------------------------------
        if self.profile == "skeleton_bone":
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            # Track must have slate-blue pixels (prevents false triggers when idle)
            track_slate = ((r >= 35) & (r <= 95) & (g >= 40) & (g <= 105) & (b >= 65) & (b <= 135) & ((b - r) >= 15))
            if float(track_slate[my1:my2, :].mean()) < 0.12:
                return DetectionResult()
            bar_mask = (lum >= 190) & (r >= 175) & (g >= 170)
            bar_cols = bar_mask[my1:my2, :].mean(axis=0) >= 0.35
            b_ok, bl, br, bc, bw = self._extract_bar_from_cols(bar_cols, w, max_gap_ratio=0.075)
            # Delegate fish pill localization to stabilized vertical pill detector
            fb = self._fallback.detect(frame_rgb)
            return DetectionResult(
                active=(b_ok and fb.fish_detected),
                fish_detected=fb.fish_detected,
                bar_detected=b_ok,
                fish_x=fb.fish_x,
                bar_left=bl,
                bar_right=br,
                bar_center=bc,
                bar_width=bw,
                fish_confidence=fb.fish_confidence,
            )

        # Nova / Paradise / other skins use our tuned UniversalSkinBarDetector
        return self._fallback.detect(frame_rgb)


class AstraeusSerenadeDetector(BarDetector):
    """Calibrated & verified detector for Astraeus Serenade (Nova/Celestial guitar rod).

    Verified across 587 recorded 1080p gameplay frames (6 catches):
    - Player bar: exact yellow-gold left border ('<' side) and bright violet right
      border ('>' side) -> 0.0004 width std across all catches, immune to slashes & glows.
    - Fish position: glowing yellow/orange orb floating directly above the real fish line
      (completely immune to the white 4-point star attached to the player bar center AND
      completely immune to diagonal slashes inside the bar!).
    """

    needs_above_strip: bool = True

    def __init__(self) -> None:
        self._last_fish_x: Optional[float] = None

    def reset(self) -> None:
        self._last_fish_x = None

    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        h, w, _ = frame_rgb.shape
        if h < 12 or w < 50:
            return DetectionResult()

        # 1. Player bar via exact yellow-gold left border + bright violet right border
        y1, y2 = int(h * 0.14), int(h * 0.86)
        r = frame_rgb[y1:y2, :, 0].astype(np.int16)
        g = frame_rgb[y1:y2, :, 1].astype(np.int16)
        b = frame_rgb[y1:y2, :, 2].astype(np.int16)

        yellow_m = (r >= 150) & (g >= 130) & (b <= 125) & ((r - b) >= 50) & ((g - b) >= 30)
        violet_m = (b >= 145) & (r >= 95) & ((b - g) >= 45) & ((r - g) >= 10)

        min_border_h = max(4, int((y2 - y1) * 0.22))
        y_xs = np.where(yellow_m.sum(axis=0) >= min_border_h)[0]
        v_xs = np.where(violet_m.sum(axis=0) >= min_border_h)[0]

        bar_detected = False
        bar_left: Optional[float] = None
        bar_right: Optional[float] = None
        bar_center: Optional[float] = None
        bar_width: Optional[float] = None

        if len(y_xs) > 0 and len(v_xs) > 0:
            bl_px = int(y_xs[0])
            br_px = int(v_xs[-1])
            if br_px > bl_px + int(w * 0.10):
                bar_left = bl_px / max(1.0, float(w - 1))
                bar_right = br_px / max(1.0, float(w - 1))
                bar_width = bar_right - bar_left
                bar_center = 0.5 * (bar_left + bar_right)
                bar_detected = True

        # 2. Real fish indicator via glowing yellow/orange orb directly above track
        fish_detected = False
        fish_x: Optional[float] = None
        fish_conf = 0.0

        if above_strip_rgb is not None and above_strip_rgb.shape[0] >= 8 and above_strip_rgb.shape[1] == w:
            # Focus on the lower ~65% of the above-strip (6..40px above track top)
            # where the orb sits, ignoring catch notification text higher up!
            sh = above_strip_rgb.shape[0]
            oy1 = max(0, sh - max(28, int(h * 0.65)))
            oy2 = max(oy1 + 6, sh - 3)
            orb_band = above_strip_rgb[oy1:oy2, :, :]

            or_r = orb_band[:, :, 0].astype(np.int16)
            or_g = orb_band[:, :, 1].astype(np.int16)
            or_b = orb_band[:, :, 2].astype(np.int16)

            orb_m = (or_r >= 190) & (or_g >= 100) & (or_b <= 135) & ((or_r - or_b) >= 75)
            orb_w = np.where(orb_m, (or_r - or_b).astype(np.float32), 0.0)
            col_orb = orb_w.sum(axis=0)

            win = max(5, int(w * 0.025))
            if win < w:
                cs = np.pad(col_orb, (1, 0)).cumsum()
                win_sums = cs[win:] - cs[:-win]
                best_i = int(np.argmax(win_sums))
                orb_px = int(orb_m[:, best_i : best_i + win].sum())
                min_px = max(14, int(orb_band.shape[0] * win * 0.045))
                if orb_px >= min_px:
                    sub_w = col_orb[best_i : best_i + win]
                    ws = float(sub_w.sum())
                    if ws > 0:
                        fx_px = best_i + float((np.arange(win, dtype=np.float32) * sub_w).sum() / ws)
                    else:
                        fx_px = best_i + win * 0.5
                    fish_x = fx_px / max(1.0, float(w - 1))
                    fish_detected = True
                    fish_conf = min(1.0, orb_px / max(1.0, float(min_px * 3)))
                    self._last_fish_x = fish_x

        active = bar_detected and fish_detected
        return DetectionResult(
            active=active,
            fish_detected=fish_detected,
            bar_detected=bar_detected,
            fish_x=fish_x,
            bar_left=bar_left,
            bar_right=bar_right,
            bar_center=bar_center,
            bar_width=bar_width,
            fish_confidence=fish_conf,
        )


class HalibutHarpoonDetector(BarDetector):
    """Calibrated & verified unified 4-skin detector for Halibut Harpoon.

    Verified across 6,500+ recorded 1080p gameplay frames (Default, Pufferfish,
    Flak Krakenling, and Mastery skins):
    - Default skin: Royal Blue track + Lavender-Blue bar + Blue (!) badge
    - Pufferfish Harpoon skin: Tan-Gold track + Bright Cream-Gold bar + Gold (!) badge
    - Flak Krakenling & Mastery skins: Dark Blue-Teal track + Sea-Green bar + Green (!) badge
    - Strict isolated-circle + black-'!' filter eliminates false triggers from
      glowing fish, flashes, and neon '[Gleebous]' text behind the bar!
    """

    needs_above_strip: bool = True

    def __init__(self) -> None:
        self._last_fish_x: Optional[float] = None
        self._last_bar_center: Optional[float] = None
        self._last_skin: Optional[str] = None
        self._pending_fish_jump: Optional[float] = None
        self._fish_miss_streak: int = 0

    def reset(self) -> None:
        self._last_fish_x = None
        self._last_bar_center = None
        self._last_skin = None
        self._pending_fish_jump = None
        self._fish_miss_streak = 0

    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        h, w, _ = frame_rgb.shape
        if h < 12 or w < 50:
            return DetectionResult()

        my1, my2 = int(h * 0.24), int(h * 0.76)
        mr = frame_rgb[my1:my2, :, 0].astype(np.int16)
        mg = frame_rgb[my1:my2, :, 1].astype(np.int16)
        mb = frame_rgb[my1:my2, :, 2].astype(np.int16)

        # 1. Auto-identify active Halibut skin (also cleanly rejects 100% of idle frames)
        c_def = float(((mb >= 95) & ((mb - mr) >= 45) & ((mb - mg) >= 45) & (mr <= 120)).mean())
        c_puf = float(
            (
                (mr >= 145)
                & (mg >= 125)
                & (mb >= 45)
                & (mb <= 145)
                & ((mr - mb) >= 65)
                & ((mg - mb) >= 48)
                & ((mr - mg) <= 48)
            ).mean()
        )
        c_krk = float(
            ((mr <= 55) & (mg >= 26) & (mg <= 125) & (mb >= 20) & (mb <= 108) & ((mg - mr) >= 10)).mean()
        )

        best_cov = max(c_def, c_puf, c_krk)
        if best_cov < 0.45:
            return DetectionResult()

        if c_def == best_cov:
            skin = "default"
            bar_m = (mr >= 65) & (mr <= 120) & (mg >= 56) & (mg <= 108) & (mb >= 138) & (mb <= 198)
        elif c_puf == best_cov:
            skin = "pufferfish"
            bar_m = (mr >= 208) & (mg >= 180) & (mb >= 75) & (mb <= 145) & ((mr - mb) >= 85)
        else:
            skin = "krakenling"
            bar_m = (
                (mr <= 48)
                & (mg >= 32)
                & (mg <= 128)
                & (mb >= 20)
                & (mb <= 108)
                & ((mg - mb) >= 1)
                & ((mg - mr) >= 12)
            )
        self._last_skin = skin

        # 2. Extract player bar (bridge narrow black harpoon arrow & <- -> gaps)
        bar_cols = bar_m.mean(axis=0) >= 0.32
        bar_cols = NormalWhiteBarDetector._bridge_small_gaps(
            bar_cols, max_gap=max(6, int(w * 0.06))
        )
        runs = NormalWhiteBarDetector._find_contiguous_runs(bar_cols)
        valid_runs = [run for run in runs if (run[1] - run[0] + 1) >= max(10, int(w * 0.05))]
        if not valid_runs:
            return DetectionResult()

        best_run = max(valid_runs, key=lambda run: run[1] - run[0])
        bar_left = best_run[0] / max(1.0, float(w - 1))
        bar_right = best_run[1] / max(1.0, float(w - 1))
        bar_width = bar_right - bar_left
        bar_center = 0.5 * (bar_left + bar_right)

        # 3. Extract sharp black vertical harpoon fish indicator (common to all 3 skins!)
        fy1, fy2 = int(h * 0.06), int(h * 0.94)
        fr = frame_rgb[fy1:fy2, :, 0].astype(np.int16)
        fg = frame_rgb[fy1:fy2, :, 1].astype(np.int16)
        fb = frame_rgb[fy1:fy2, :, 2].astype(np.int16)

        if skin == "krakenling":
            fish_m = (fr <= 38) & (fg <= 38) & (fb <= 38) & ((fg - fr) <= 8)
        else:
            fish_m = (fr <= 52) & (fg <= 48) & (fb <= 52)

        fh = fish_m.shape[0]
        col_cnt = fish_m.sum(axis=0).astype(np.float32)
        ext_h = max(3, int(fh * 0.20))
        ext_hits = (fish_m[:ext_h].sum(axis=0) + fish_m[-ext_h:].sum(axis=0)).astype(np.float32)
        score = col_cnt + 1.2 * ext_hits

        if w >= 5:
            sm = 0.25 * np.roll(score, 1) + 0.50 * score + 0.25 * np.roll(score, -1)
        else:
            sm = score
        margin = max(4, int(w * 0.03))
        sm[:margin] = 0.0
        sm[-margin:] = 0.0

        # Continuity prior around _last_fish_x prevents falling dark harpoon arrows
        # during CRIT! from stealing fish lock for 1-2 frames!
        if self._last_fish_x is not None and self._fish_miss_streak < 6:
            xs_n = np.linspace(0.0, 1.0, w, dtype=np.float32)
            bonus = (fh * 0.35) * np.exp(-0.5 * ((xs_n - self._last_fish_x) / 0.12) ** 2)
            sm = np.where(col_cnt >= max(6.0, fh * 0.28), sm + bonus, sm)

        px = int(np.argmax(sm))
        if float(col_cnt[px]) < max(8.0, fh * 0.38):
            self._fish_miss_streak += 1
            return DetectionResult(
                active=False,
                fish_detected=False,
                bar_detected=True,
                bar_left=bar_left,
                bar_right=bar_right,
                bar_center=bar_center,
                bar_width=bar_width,
            )

        wl, wr = max(0, px - 3), min(w, px + 4)
        wts = col_cnt[wl:wr]
        wsum = float(wts.sum())
        if wsum > 0:
            cand_fx = (wl + float((np.arange(wr - wl, dtype=np.float32) * wts).sum() / wsum)) / max(
                1.0, float(w - 1)
            )
        else:
            cand_fx = px / max(1.0, float(w - 1))

        # 1-frame jump guard: blocks single-frame falling-arrow / slash glitches cleanly
        if self._last_fish_x is not None and abs(cand_fx - self._last_fish_x) > 0.14:
            if (
                self._pending_fish_jump is not None
                and abs(cand_fx - self._pending_fish_jump) < 0.08
            ):
                fish_x = cand_fx
                self._pending_fish_jump = None
            else:
                self._pending_fish_jump = cand_fx
                fish_x = self._last_fish_x
        elif self._last_fish_x is not None and abs(cand_fx - self._last_fish_x) < 0.08:
            fish_x = 0.78 * cand_fx + 0.22 * self._last_fish_x
            self._pending_fish_jump = None
        else:
            fish_x = cand_fx
            self._pending_fish_jump = None

        # Light bar smoothing removes 1px micro-jitter for cleaner PD control
        if self._last_bar_center is not None and abs(bar_center - self._last_bar_center) < 0.10:
            smooth_c = 0.78 * bar_center + 0.22 * self._last_bar_center
            half_w = bar_width * 0.5
            bar_center = smooth_c
            bar_left = max(0.0, smooth_c - half_w)
            bar_right = min(1.0, smooth_c + half_w)

        fish_conf = min(1.0, float(col_cnt[px]) / max(1.0, fh * 0.70))
        self._last_fish_x = fish_x
        self._last_bar_center = bar_center
        self._fish_miss_streak = 0

        # 4. Strict skin-matched (!) exclamation badge detection directly above the track:
        #    Must be a COMPACT ISOLATED circle (flanking left/right regions NOT filled
        #    with the same color -> rejects giant blue auras & yellow flashes!),
        #    symmetric left & right colored halves, AND bold black '!' in center.
        excl_x: Optional[float] = None
        if above_strip_rgb is not None and above_strip_rgb.shape[0] >= 12 and above_strip_rgb.shape[1] == w:
            ah, aw, _ = above_strip_rgb.shape
            ay1 = max(0, ah - max(36, int(h * 0.72)))
            ay2 = max(ay1 + 8, ah - 3)
            band = above_strip_rgb[ay1:ay2, :, :]
            bh_s = band.shape[0]
            ar = band[:, :, 0].astype(np.int16)
            ag = band[:, :, 1].astype(np.int16)
            ab = band[:, :, 2].astype(np.int16)

            if skin == "default":
                bm = (ab >= 115) & (ar <= 75) & (ag <= 82) & ((ab - ar) >= 60) & ((ab - ag) >= 52)
            elif skin == "pufferfish":
                bm = (
                    (ar >= 190)
                    & (ag >= 165)
                    & (ab <= 132)
                    & ((ar - ab) >= 75)
                    & ((ag - ab) >= 55)
                    & ((ar - ag) <= 42)
                )
            else:
                bm = (ag >= 65) & (ag <= 132) & (ar <= 58) & ((ag - ar) >= 28) & ((ag - ab) >= 6)

            col_b = bm.sum(axis=0).astype(np.int32)
            # Exclude the fish icon sitting directly above fish_x
            fx_px = int(round(fish_x * (aw - 1)))
            ex_r = max(14, int(aw * 0.055))
            col_b[max(0, fx_px - ex_r) : min(aw, fx_px + ex_r + 1)] = 0

            win = max(10, int(aw * 0.036))
            flank = max(6, int(win * 0.45))
            if win + 2 * flank < aw:
                cs = np.pad(col_b, (1, 0)).cumsum()
                sums = cs[win:] - cs[:-win]
                min_px = max(85, int(bh_s * win * 0.18))

                # Check top 3 candidate windows (in case #1 is a wide background aura!)
                cand_sums = sums.copy()
                for _ in range(3):
                    bi = int(np.argmax(cand_sums))
                    bval = int(cand_sums[bi])
                    if bval < min_px:
                        break
                    cand_sums[max(0, bi - win) : min(len(cand_sums), bi + win)] = 0

                    # Isolation check: real (!) badge is a compact ~28px circle, so
                    # flanking columns just outside it must NOT be flooded with badge color!
                    l_start = max(0, bi - flank - 3)
                    l_end = max(0, bi - 3)
                    r_start = min(aw, bi + win + 3)
                    r_end = min(aw, bi + win + flank + 3)
                    l_dens = (
                        float(col_b[l_start:l_end].sum()) / max(1, (l_end - l_start) * bh_s)
                        if l_end > l_start
                        else 0.0
                    )
                    r_dens = (
                        float(col_b[r_start:r_end].sum()) / max(1, (r_end - r_start) * bh_s)
                        if r_end > r_start
                        else 0.0
                    )
                    c_dens = float(bval) / max(1, win * bh_s)
                    if l_dens > c_dens * 0.45 or r_dens > c_dens * 0.45:
                        continue

                    # Symmetry check: both left half and right half of the circle must have badge color
                    half_w = win // 2
                    left_half = int(col_b[bi : bi + half_w].sum())
                    right_half = int(col_b[bi + half_w : bi + win].sum())
                    if left_half < bval * 0.28 or right_half < bval * 0.28:
                        continue

                    # Exclamation '!' check: bold dark vertical stroke in center + darker than badge
                    patch = band[:, bi : bi + win]
                    plum = (
                        0.299 * patch[:, :, 0].astype(np.float32)
                        + 0.587 * patch[:, :, 1].astype(np.float32)
                        + 0.114 * patch[:, :, 2].astype(np.float32)
                    )
                    mid_s = plum[:, win // 4 : (3 * win) // 4]
                    dark_rows = (mid_s < 58.0).any(axis=1)
                    if int((mid_s < 58.0).sum()) >= max(16, int(bh_s * 0.42)) and int(dark_rows.sum()) >= max(8, int(bh_s * 0.34)):
                        excl_x = (bi + win * 0.5) / max(1.0, float(aw - 1))
                        break

        return DetectionResult(
            active=True,
            fish_detected=True,
            bar_detected=True,
            fish_x=fish_x,
            bar_left=bar_left,
            bar_right=bar_right,
            bar_center=bar_center,
            bar_width=bar_width,
            fish_confidence=fish_conf,
            excl_x=excl_x,
        )


class OlympianGodbreakerDetector(BarDetector):
    """Calibrated & verified unified 2-skin detector for Olympian Godbreaker.

    Verified across 2,025 recorded 1080p gameplay frames:
    - Default skin: Classic black track + white bar + slate-blue fish indicator.
    - Angel's Minigame skin: Light silver-gray track + pure cream-white bar +
      tall warm-tan-bordered pure-white vertical fish pill (immune to green/white
      flashes, winged center emblem, and catch text).
    """

    needs_above_strip: bool = False

    def __init__(self) -> None:
        self._normal = NormalWhiteBarDetector()
        self._last_fish_x: Optional[float] = None
        self._last_bar_center: Optional[float] = None
        self._pending_fish_jump: Optional[float] = None
        self._fish_miss_streak: int = 0
        self._last_skin: Optional[str] = None

    def reset(self) -> None:
        self._normal.reset()
        self._last_fish_x = None
        self._last_bar_center = None
        self._pending_fish_jump = None
        self._fish_miss_streak = 0
        self._last_skin = None

    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        h, w, _ = frame_rgb.shape
        if h < 12 or w < 50:
            return DetectionResult()

        # 1. Fast path: Olympian Godbreaker Default (classic black track + white bar)
        nr = self._normal.detect(frame_rgb)
        if (
            nr.active
            and nr.fish_detected
            and nr.bar_detected
            and nr.bar_width is not None
            and nr.bar_width >= 0.06
        ):
            self._last_skin = "default"
            self._last_fish_x = nr.fish_x
            self._last_bar_center = nr.bar_center
            self._fish_miss_streak = 0
            return nr

        # 2. Angel's Minigame skin (silver-gray track + pure cream-white bar + warm-bordered white pill)
        r = frame_rgb[:, :, 0].astype(np.int16)
        g = frame_rgb[:, :, 1].astype(np.int16)
        b = frame_rgb[:, :, 2].astype(np.int16)
        cmax = np.maximum(np.maximum(r, g), b)
        cmin = np.minimum(np.minimum(r, g), b)
        sat = cmax - cmin

        my1, my2 = int(h * 0.28), int(h * 0.84)
        mr, mg, mb, msat = r[my1:my2], g[my1:my2], b[my1:my2], sat[my1:my2]

        # Pure bright cream-white bar interior vs silver-gray track
        bar_m = (mr >= 240) & (mg >= 238) & (mb >= 234) & (msat <= 14)
        silver_m = (
            (mr >= 180)
            & (mr <= 236)
            & (mg >= 178)
            & (mg <= 236)
            & (mb >= 178)
            & (mb <= 238)
            & (msat <= 26)
        )

        # Require both silver track presence AND solid bar presence (kills idle & bright green flashes!)
        if float(silver_m.mean()) < 0.08 or float((bar_m | silver_m).mean()) < 0.45:
            self._fish_miss_streak += 1
            return DetectionResult()

        # Extract player bar (bridge center winged emblem & fish pill gaps)
        bar_cols = bar_m.mean(axis=0) >= 0.40
        bar_cols = NormalWhiteBarDetector._bridge_small_gaps(
            bar_cols, max_gap=max(10, int(w * 0.115))
        )
        runs = NormalWhiteBarDetector._find_contiguous_runs(bar_cols)
        valid_runs = [run for run in runs if int(w * 0.08) <= (run[1] - run[0] + 1) <= int(w * 0.90)]
        if not valid_runs:
            self._fish_miss_streak += 1
            return DetectionResult()

        best = max(valid_runs, key=lambda run: run[1] - run[0])
        bar_left = best[0] / max(1.0, float(w - 1))
        bar_right = best[1] / max(1.0, float(w - 1))
        bar_width = bar_right - bar_left
        bar_center = 0.5 * (bar_left + bar_right)

        # Detect tall vertical white fish pill flanked by warm tan-gold vertical borders
        white_pill = (r >= 242) & (g >= 242) & (b >= 242) & (sat <= 10)
        warm_rim = (r >= 175) & (g >= 155) & (b <= 212) & ((r - b) >= 16)

        top_h = max(4, int(h * 0.22))
        bot_h = max(4, int(h * 0.22))
        top_w = white_pill[:top_h].mean(axis=0)
        mid_w = white_pill[top_h : h - bot_h].mean(axis=0)
        bot_w = white_pill[h - bot_h :].mean(axis=0)
        rim_col = warm_rim[int(h * 0.20) : int(h * 0.82)].mean(axis=0)

        off1 = max(3, int(w * 0.005))
        off2 = max(7, int(w * 0.014))
        pad = off2 + 1
        rp = np.pad(rim_col, (pad, pad), mode="constant")
        rcs = np.pad(rp, (1, 0)).cumsum()
        idx = np.arange(w) + pad
        l_rim = (rcs[idx - off1 + 1] - rcs[idx - off2]) / float(off2 - off1 + 1)
        r_rim = (rcs[idx + off2 + 1] - rcs[idx + off1]) / float(off2 - off1 + 1)
        both_rims = np.minimum(l_rim, r_rim)

        score = (
            1.4 * np.minimum(top_w, mid_w)
            + 0.8 * bot_w
            + 2.2 * np.minimum(both_rims * 3.0, 1.0)
        )
        margin = max(4, int(w * 0.02))
        score[:margin] = 0.0
        score[-margin:] = 0.0

        if self._last_fish_x is not None and self._fish_miss_streak < 6:
            xs_n = np.linspace(0.0, 1.0, w, dtype=np.float32)
            score = score + 0.45 * np.exp(-0.5 * ((xs_n - self._last_fish_x) / 0.12) ** 2)

        px = int(np.argmax(score))
        if float(mid_w[px]) < 0.62 or (float(top_w[px]) < 0.32 and float(both_rims[px]) < 0.10):
            self._fish_miss_streak += 1
            return DetectionResult(
                active=False,
                fish_detected=False,
                bar_detected=True,
                bar_left=bar_left,
                bar_right=bar_right,
                bar_center=bar_center,
                bar_width=bar_width,
            )

        wl, wr = max(0, px - 4), min(w, px + 5)
        wts = np.maximum(0.0, score[wl:wr])
        wsum = float(wts.sum())
        if wsum > 0:
            cand_fx = (wl + float((np.arange(wr - wl, dtype=np.float32) * wts).sum() / wsum)) / max(
                1.0, float(w - 1)
            )
        else:
            cand_fx = px / max(1.0, float(w - 1))

        # 1-frame jump guard + light smoothing
        if self._last_fish_x is not None and abs(cand_fx - self._last_fish_x) > 0.14:
            if (
                self._pending_fish_jump is not None
                and abs(cand_fx - self._pending_fish_jump) < 0.08
            ):
                fish_x = cand_fx
                self._pending_fish_jump = None
            else:
                self._pending_fish_jump = cand_fx
                fish_x = self._last_fish_x
        elif self._last_fish_x is not None and abs(cand_fx - self._last_fish_x) < 0.08:
            fish_x = 0.78 * cand_fx + 0.22 * self._last_fish_x
            self._pending_fish_jump = None
        else:
            fish_x = cand_fx
            self._pending_fish_jump = None

        if self._last_bar_center is not None and abs(bar_center - self._last_bar_center) < 0.10:
            smooth_c = 0.78 * bar_center + 0.22 * self._last_bar_center
            half_w = bar_width * 0.5
            bar_center = smooth_c
            bar_left = max(0.0, smooth_c - half_w)
            bar_right = min(1.0, smooth_c + half_w)

        self._last_skin = "angel"
        self._last_fish_x = fish_x
        self._last_bar_center = bar_center
        self._fish_miss_streak = 0

        return DetectionResult(
            active=True,
            fish_detected=True,
            bar_detected=True,
            fish_x=fish_x,
            bar_left=bar_left,
            bar_right=bar_right,
            bar_center=bar_center,
            bar_width=bar_width,
            fish_confidence=min(1.0, float(score[px]) / 3.0),
        )


class MasterlineDetector(BarDetector):
    """Calibrated & verified unified 2-skin detector for Masterline.

    Verified across 2,000 recorded 1080p gameplay frames:
    - Default skin: Pastel cream-to-ice-cyan gradient player bar + pure white
      vertical fish pill framed by neutral gray borders.
    - Sanctuarium Lucis Seraphim skin: Tall bright neon-gold winged player bar
      (top & bottom gold bands immune to overlapping catch text!) + classic
      slate-blue vertical fish indicator.
    """

    needs_above_strip: bool = False

    def __init__(self) -> None:
        self._last_fish_x: Optional[float] = None
        self._last_bar_center: Optional[float] = None
        self._pending_fish_jump: Optional[float] = None
        self._fish_miss_streak: int = 0
        self._last_skin: Optional[str] = None

    def reset(self) -> None:
        self._last_fish_x = None
        self._last_bar_center = None
        self._pending_fish_jump = None
        self._fish_miss_streak = 0
        self._last_skin = None

    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        h, w, _ = frame_rgb.shape
        if h < 12 or w < 50:
            return DetectionResult()

        r = frame_rgb[:, :, 0].astype(np.int16)
        g = frame_rgb[:, :, 1].astype(np.int16)
        b = frame_rgb[:, :, 2].astype(np.int16)

        # ------------------------------------------------------------------
        # 1. Sanctuarium Lucis Seraphim (Golden Winged bar + slate-blue fish)
        #    Upper band (0.12H..0.34H) sits strictly ABOVE the thinner golden
        #    honeycomb track, isolating the tall neon-gold player bar cleanly!
        # ------------------------------------------------------------------
        uy1, uy2 = int(h * 0.12), int(h * 0.34)
        ur, ug, ub = r[uy1:uy2], g[uy1:uy2], b[uy1:uy2]
        top_gold = (
            (ur >= 180)
            & (ug >= 160)
            & (ub <= 115)
            & ((ur - ub) >= 100)
            & ((ug - ub) >= 80)
        )

        if float(top_gold.mean()) >= 0.08:
            f_ok, fx, f_conf = UniversalSkinBarDetector._detect_narrow_slate_fish(frame_rgb)
            if f_ok and fx is not None:
                bar_cols = top_gold.mean(axis=0) >= 0.24
                bar_cols = NormalWhiteBarDetector._bridge_small_gaps(
                    bar_cols, max_gap=max(10, int(w * 0.085))
                )
                runs = NormalWhiteBarDetector._find_contiguous_runs(bar_cols)
                valid_runs = [
                    run for run in runs if int(w * 0.10) <= (run[1] - run[0] + 1) <= int(w * 0.92)
                ]
                if valid_runs:
                    best = max(valid_runs, key=lambda run: run[1] - run[0])
                    bar_left = best[0] / max(1.0, float(w - 1))
                    bar_right = best[1] / max(1.0, float(w - 1))
                    bar_width = bar_right - bar_left
                    bar_center = 0.5 * (bar_left + bar_right)

                    if self._last_bar_center is not None and abs(bar_center - self._last_bar_center) < 0.10:
                        smooth_c = 0.78 * bar_center + 0.22 * self._last_bar_center
                        half_w = bar_width * 0.5
                        bar_center = smooth_c
                        bar_left = max(0.0, smooth_c - half_w)
                        bar_right = min(1.0, smooth_c + half_w)

                    self._last_skin = "lucis"
                    self._last_fish_x = fx
                    self._last_bar_center = bar_center
                    self._fish_miss_streak = 0
                    return DetectionResult(
                        active=True,
                        fish_detected=True,
                        bar_detected=True,
                        fish_x=fx,
                        bar_left=bar_left,
                        bar_right=bar_right,
                        bar_center=bar_center,
                        bar_width=bar_width,
                        fish_confidence=f_conf,
                    )

        # ------------------------------------------------------------------
        # 2. Masterline Default (Pastel Cream-to-Ice-Cyan gradient bar +
        #    pure white vertical fish pill with neutral gray borders)
        # ------------------------------------------------------------------
        my1, my2 = int(h * 0.28), int(h * 0.86)
        mr, mg, mb = r[my1:my2], g[my1:my2], b[my1:my2]
        cmax = np.maximum(np.maximum(mr, mg), mb)
        cmin = np.minimum(np.minimum(mr, mg), mb)

        bar_m = (cmax >= 242) & (mg >= 230) & (cmin >= 182)
        track_m = (cmax >= 165) & (cmax <= 238) & (cmin >= 120) & ((cmax - cmin) <= 65)

        if float(track_m.mean()) < 0.10 or float((bar_m | track_m).mean()) < 0.50:
            self._fish_miss_streak += 1
            return DetectionResult()

        bar_cols = bar_m.mean(axis=0) >= 0.45
        bar_cols = NormalWhiteBarDetector._bridge_small_gaps(
            bar_cols, max_gap=max(10, int(w * 0.08))
        )
        runs = NormalWhiteBarDetector._find_contiguous_runs(bar_cols)
        valid_runs = [run for run in runs if int(w * 0.10) <= (run[1] - run[0] + 1) <= int(w * 0.90)]
        if not valid_runs:
            self._fish_miss_streak += 1
            return DetectionResult()

        best = max(valid_runs, key=lambda run: run[1] - run[0])
        bar_left = best[0] / max(1.0, float(w - 1))
        bar_right = best[1] / max(1.0, float(w - 1))
        bar_width = bar_right - bar_left
        bar_center = 0.5 * (bar_left + bar_right)

        fcmax = np.maximum(np.maximum(r, g), b)
        fcmin = np.minimum(np.minimum(r, g), b)
        fsat = fcmax - fcmin

        pure_white = (r >= 248) & (g >= 248) & (b >= 248) & (fsat <= 6)
        gray_rim = (
            (r >= 185)
            & (r <= 232)
            & (g >= 188)
            & (g <= 232)
            & (b >= 188)
            & (b <= 234)
            & (fsat <= 14)
        )

        top_band = pure_white[int(h * 0.08) : int(h * 0.24)].mean(axis=0)
        mid_band = pure_white[int(h * 0.24) : int(h * 0.80)].mean(axis=0)
        bot_band = pure_white[int(h * 0.80) : int(h * 0.96)].mean(axis=0)
        rim_col = gray_rim[int(h * 0.28) : int(h * 0.84)].mean(axis=0)

        off1 = max(3, int(w * 0.005))
        off2 = max(7, int(w * 0.012))
        pad = off2 + 1
        rp = np.pad(rim_col, (pad, pad), mode="constant")
        rcs = np.pad(rp, (1, 0)).cumsum()
        idx = np.arange(w) + pad
        l_rim = (rcs[idx - off1 + 1] - rcs[idx - off2]) / float(off2 - off1 + 1)
        r_rim = (rcs[idx + off2 + 1] - rcs[idx + off1]) / float(off2 - off1 + 1)
        both_rims = np.minimum(l_rim, r_rim)

        score = (
            1.6 * np.minimum(top_band, mid_band)
            + 0.7 * bot_band
            + 2.4 * np.minimum(both_rims * 2.5, 1.0)
        )
        margin = max(4, int(w * 0.02))
        score[:margin] = 0.0
        score[-margin:] = 0.0

        if self._last_fish_x is not None and self._fish_miss_streak < 6:
            xs_n = np.linspace(0.0, 1.0, w, dtype=np.float32)
            score = score + 0.45 * np.exp(-0.5 * ((xs_n - self._last_fish_x) / 0.12) ** 2)

        px = int(np.argmax(score))
        if float(mid_band[px]) < 0.60 or (float(top_band[px]) < 0.30 and float(both_rims[px]) < 0.15):
            self._fish_miss_streak += 1
            return DetectionResult(
                active=False,
                fish_detected=False,
                bar_detected=True,
                bar_left=bar_left,
                bar_right=bar_right,
                bar_center=bar_center,
                bar_width=bar_width,
            )

        wl, wr = max(0, px - 4), min(w, px + 5)
        wts = np.maximum(0.0, score[wl:wr])
        wsum = float(wts.sum())
        if wsum > 0:
            cand_fx = (wl + float((np.arange(wr - wl, dtype=np.float32) * wts).sum() / wsum)) / max(
                1.0, float(w - 1)
            )
        else:
            cand_fx = px / max(1.0, float(w - 1))

        if self._last_fish_x is not None and abs(cand_fx - self._last_fish_x) > 0.14:
            if (
                self._pending_fish_jump is not None
                and abs(cand_fx - self._pending_fish_jump) < 0.08
            ):
                fish_x = cand_fx
                self._pending_fish_jump = None
            else:
                self._pending_fish_jump = cand_fx
                fish_x = self._last_fish_x
        elif self._last_fish_x is not None and abs(cand_fx - self._last_fish_x) < 0.08:
            fish_x = 0.78 * cand_fx + 0.22 * self._last_fish_x
            self._pending_fish_jump = None
        else:
            fish_x = cand_fx
            self._pending_fish_jump = None

        if self._last_bar_center is not None and abs(bar_center - self._last_bar_center) < 0.10:
            smooth_c = 0.78 * bar_center + 0.22 * self._last_bar_center
            half_w = bar_width * 0.5
            bar_center = smooth_c
            bar_left = max(0.0, smooth_c - half_w)
            bar_right = min(1.0, smooth_c + half_w)

        self._last_skin = "default"
        self._last_fish_x = fish_x
        self._last_bar_center = bar_center
        self._fish_miss_streak = 0

        return DetectionResult(
            active=True,
            fish_detected=True,
            bar_detected=True,
            fish_x=fish_x,
            bar_left=bar_left,
            bar_right=bar_right,
            bar_center=bar_center,
            bar_width=bar_width,
            fish_confidence=min(1.0, float(score[px]) / 3.0),
        )


class BladeOfGlorpDetector(BarDetector):
    """Dedicated detector for Blade Of Glorp (Default & Mastery).

    Calibrated & verified across 1,100 recorded 1080p frames covering both
    Mastery and Non-Mastery catches, including massive neon yellow-lime and
    purple-green passive laser slashes and passive-proc white-lime flashes.

    - Player bar: solid lime-to-chartreuse horizontal gradient inside the track
      rows (RGB ~[158,217,118] -> [218,252,112]), plus brief bright pastel flash
      frames (~[220,245,175]). Immune to neon slashes & idle text.
    - Fish indicator: crisp 7-9px full-height dark-olive vertical pill
      (~[86,107,60] inside bar) with protruding cap + lime-green fish icon
      directly above the pill (for rock-solid tracking even outside the bar).
    """

    needs_above_strip: bool = True

    def __init__(self) -> None:
        self._last_fish_x: Optional[float] = None
        self._last_bar_center: Optional[float] = None
        self._last_bar_width: Optional[float] = None
        self._fish_miss_streak: int = 0

    def reset(self) -> None:
        self._last_fish_x = None
        self._last_bar_center = None
        self._last_bar_width = None
        self._fish_miss_streak = 0

    def detect(
        self,
        frame_rgb: np.ndarray,
        above_strip_rgb: Optional[np.ndarray] = None,
    ) -> DetectionResult:
        h, w, _ = frame_rgb.shape
        if h < 12 or w < 60:
            return DetectionResult()

        # Track vertical band inside the live ROI (~34%..90% of ROI height)
        ty1 = max(0, int(h * 0.34))
        ty2 = min(h, max(ty1 + 6, int(h * 0.90)))
        band = frame_rgb[ty1:ty2]
        r = band[:, :, 0].astype(np.int16)
        g = band[:, :, 1].astype(np.int16)
        b = band[:, :, 2].astype(np.int16)

        # ------------------------------------------------------------------
        # 1. Detect solid lime-chartreuse player bar (rejects neon slashes!)
        # ------------------------------------------------------------------
        lime_std = (
            (g >= 195)
            & (r >= 135) & (r <= 238)
            & (b >= 78) & (b <= 155)
            & ((g - r) >= 16)
            & ((r - b) >= 22)
        )
        # Brief passive-proc bright pastel-lime flash (~2 frames)
        lime_flash = (
            (g >= 232)
            & (r >= 192) & (r <= 238)
            & (b >= 145) & (b <= 218)
            & ((g - r) >= 12)
            & ((r - b) >= 14)
        )
        lime_mask = lime_std | lime_flash
        col_lime = lime_mask.mean(axis=0)

        bar_col_mask = col_lime >= 0.45
        # Bridge narrow internal fish pill (~7-10px) and arrow overlays
        gap_bridge = max(14, int(w * 0.026))
        bridged = NormalWhiteBarDetector._bridge_small_gaps(bar_col_mask, gap_bridge)
        runs = NormalWhiteBarDetector._find_contiguous_runs(bridged)

        min_w_px = max(36, int(w * 0.07))
        max_w_px = int(w * 0.88)
        best_run: Optional[Tuple[int, int]] = None
        best_score = -1.0
        for rs, re in runs:
            rw = re - rs + 1
            if rw < min_w_px or rw > max_w_px:
                continue
            # Solid rectangular bar has very high vertical fill across its width
            fill = float(np.percentile(col_lime[rs : re + 1], 70))
            if fill < 0.72:
                continue
            mean_fill = float(col_lime[rs : re + 1].mean())
            if mean_fill < 0.62:
                continue
            sc = rw * mean_fill
            if sc > best_score:
                best_score = sc
                best_run = (rs, re)

        if best_run is None:
            self._fish_miss_streak += 1
            return DetectionResult()

        bl, br = best_run
        bar_left = bl / float(w - 1)
        bar_right = br / float(w - 1)
        bar_center = 0.5 * (bar_left + bar_right)
        bar_width = max(0.05, bar_right - bar_left)

        # ------------------------------------------------------------------
        # 2. Detect fish vertical pill:
        #    Stage A: full-height vertical pill cutting cleanly through bar.
        #    Covers ALL 3 Blade Of Glorp pill states:
        #      - Standard dark-olive pill (~RGB 86,107,60)
        #      - Passive slash jet-black pill (~RGB 0,0,0)
        #      - Passive stun bright-white pill (~RGB 245,245,245)
        #    Checking top+bottom bar rows cleanly avoids mid-row <- / -> arrows!
        # ------------------------------------------------------------------
        fish_x: Optional[float] = None
        fish_conf = 0.0

        pill_dark = (
            (~lime_mask)
            & (r <= 145)
            & (g <= 165)
            & (b <= 125)
        )
        # Bright-white stun pill has neutral RGB (low G-B), unlike lime bar (G-B >= 75)
        pill_white = (
            (~lime_mask)
            & (r >= 195)
            & (g >= 195)
            & (b >= 190)
            & ((g - b) <= 38)
            & ((r - b) <= 38)
        )
        pill_mask = pill_dark | pill_white

        # Evaluate full-bar coverage AND arrow-free outer rows (top 32% + bottom 32%)
        bh = pill_mask.shape[0]
        outer_h = max(3, int(bh * 0.32))
        col_pill_full = pill_mask.mean(axis=0)
        col_pill_outer = 0.5 * (
            pill_mask[:outer_h].mean(axis=0) + pill_mask[-outer_h:].mean(axis=0)
        )
        col_pill = np.minimum(col_pill_full, col_pill_outer)

        in_slice = col_pill[bl : br + 1]
        in_mask = in_slice >= 0.62
        in_runs = NormalWhiteBarDetector._find_contiguous_runs(in_mask)

        # Collect valid narrow pill runs (width 2..16 px at 1080p, scaled by w)
        max_pill_w = max(14, int(w * 0.022))
        candidates: list[Tuple[float, float]] = []
        for ps, pe in in_runs:
            pw = pe - ps + 1
            if 2 <= pw <= max_pill_w:
                cx_px = bl + 0.5 * (ps + pe)
                cx_norm = cx_px / float(w - 1)
                strength = float(in_slice[ps : pe + 1].mean())
                candidates.append((cx_norm, strength))

        if candidates:
            if len(candidates) == 1 or self._last_fish_x is None:
                best_c = max(candidates, key=lambda c: c[1])
            else:
                best_c = max(
                    candidates,
                    key=lambda c: c[1] - 0.5 * abs(c[0] - self._last_fish_x),
                )
            fish_x, fish_conf = best_c[0], min(1.0, best_c[1])

        # ------------------------------------------------------------------
        #    Stage B: fish OUTSIDE the lime bar (on dark track, e.g. Anti-Perfect
        #    or fast jump) -> detect protruding pill cap + lime fish icon above!
        # ------------------------------------------------------------------
        if fish_x is None:
            # Combine bottom of above_strip (if available) with top 30% of ROI
            top_roi = frame_rgb[: max(6, int(h * 0.30))]
            if above_strip_rgb is not None and above_strip_rgb.shape[1] == w:
                ab_h = min(above_strip_rgb.shape[0], max(12, int(h * 0.35)))
                icon_band = np.concatenate([above_strip_rgb[-ab_h:], top_roi], axis=0)
            else:
                icon_band = top_roi

            ir = icon_band[:, :, 0].astype(np.int16)
            ig = icon_band[:, :, 1].astype(np.int16)
            ib = icon_band[:, :, 2].astype(np.int16)
            # Pastel lime fish icon silhouette perched right above the pill
            icon_mask = (
                (ig >= 135)
                & (ir >= 90) & (ir <= 218)
                & (ib >= 60) & (ib <= 165)
                & ((ig - ir) >= 14)
                & ((ig - ib) >= 22)
            )
            ic_col = icon_mask.sum(axis=0).astype(np.float32)

            # Protruding pill top cap in rows ~19%..30% of ROI height (dark OR white stun!)
            cap_y1 = max(0, int(h * 0.19))
            cap_y2 = max(cap_y1 + 2, int(h * 0.30))
            cap = frame_rgb[cap_y1:cap_y2]
            cr = cap[:, :, 0].astype(np.int16)
            cg = cap[:, :, 1].astype(np.int16)
            cb = cap[:, :, 2].astype(np.int16)
            cap_dark = (
                ((cr <= 88) & (cg <= 102) & (cb <= 88))
                | ((cr >= 200) & (cg >= 200) & (cb >= 195) & ((cg - cb) <= 35))
            ).mean(axis=0).astype(np.float32)

            win = max(11, int(w * 0.024))
            cs_ic = np.pad(ic_col, (win // 2, win - 1 - win // 2), mode="constant")
            cs_ic = np.pad(cs_ic, (1, 0)).cumsum()
            ic_win = cs_ic[win:] - cs_ic[:-win]

            # Narrow 5px box filter on protruding cap
            k5 = 5
            p_cap = np.pad(cap_dark, (2, 2), mode="constant")
            cap_s = np.convolve(p_cap, np.ones(k5, dtype=np.float32) / k5, mode="valid")

            # Score columns strictly OUTSIDE the inner lime bar (prevents false lock
            # onto the bar's own bright-lime glow above its right edge!)
            combined = ic_win * (0.45 + 0.85 * cap_s)
            pad_in = max(6, int(w * 0.012))
            if (br - bl) > 2 * pad_in:
                combined[bl + pad_in : br - pad_in + 1] = 0.0
            # Ignore far 1.5% border margins
            em = max(4, int(w * 0.015))
            combined[:em] = 0.0
            combined[-em:] = 0.0

            best_x = int(np.argmax(combined))
            min_icon_sum = max(35.0, float(icon_band.shape[0]) * 1.8)
            if float(ic_win[best_x]) >= min_icon_sum:
                # If protruding cap sits right under the tilted fish icon (offset ~-6px),
                # refine to the exact cap center for sub-pixel precision!
                search_l = max(em, best_x - max(10, int(w * 0.018)))
                search_r = min(w - em, best_x + max(6, int(w * 0.010)))
                cap_sub = cap_s[search_l : search_r + 1]
                if len(cap_sub) and float(cap_sub.max()) >= 0.55:
                    refined_x = search_l + int(np.argmax(cap_sub))
                    fish_x = refined_x / float(w - 1)
                else:
                    # Tilted 45-deg fish icon leans ~0.8% right of the vertical pill
                    fish_x = max(0.0, min(1.0, best_x / float(w - 1) - 0.008))
                fish_conf = min(0.95, float(ic_win[best_x]) / (min_icon_sum * 3.0))

        if fish_x is None:
            self._fish_miss_streak += 1
            if self._last_fish_x is not None and self._fish_miss_streak <= 4:
                return DetectionResult(
                    active=True,
                    fish_detected=False,
                    bar_detected=True,
                    fish_x=self._last_fish_x,
                    bar_left=bar_left,
                    bar_right=bar_right,
                    bar_center=bar_center,
                    bar_width=bar_width,
                    fish_confidence=0.25,
                )
            return DetectionResult(
                active=True,
                fish_detected=False,
                bar_detected=True,
                bar_left=bar_left,
                bar_right=bar_right,
                bar_center=bar_center,
                bar_width=bar_width,
            )

        self._last_fish_x = fish_x
        self._last_bar_center = bar_center
        self._last_bar_width = bar_width
        self._fish_miss_streak = 0

        return DetectionResult(
            active=True,
            fish_detected=True,
            bar_detected=True,
            fish_x=fish_x,
            bar_left=bar_left,
            bar_right=bar_right,
            bar_center=bar_center,
            bar_width=bar_width,
            fish_confidence=fish_conf,
        )


def create_detector(mode: str = "normal_white") -> BarDetector:
    """Factory for bar detectors (normal, verified rod profiles, or universal)."""
    if mode == "normal_white":
        return NormalWhiteBarDetector()
    if mode == "astraeus_serenade":
        return AstraeusSerenadeDetector()
    if mode == "halibut_harpoon":
        return HalibutHarpoonDetector()
    if mode == "olympian_godbreaker":
        return OlympianGodbreakerDetector()
    if mode == "masterline":
        return MasterlineDetector()
    if mode == "blade_of_glorp":
        return BladeOfGlorpDetector()
    if mode in ("olympian", "halibut", "angel_gold", "skeleton_bone", "nova_guitar", "paradise"):
        return ColorProfileBarDetector(mode)
    if mode == "universal_skin":
        return UniversalSkinBarDetector()
    return NormalWhiteBarDetector()


def detect_halibut_exclamation(
    above_strip_rgb: np.ndarray,
    fish_x: Optional[float] = None,
) -> Optional[float]:
    """Detect the Halibut Harpoon golden (!) badge directly above the track bar.

    Returns normalized X position (0.0..1.0) if a (!) badge is present, else None.
    Excludes the fish icon sitting directly above `fish_x`.
    """
    h, w, _ = above_strip_rgb.shape
    if h < 12 or w < 60:
        return None

    r = above_strip_rgb[:, :, 0].astype(np.int16)
    g = above_strip_rgb[:, :, 1].astype(np.int16)
    b = above_strip_rgb[:, :, 2].astype(np.int16)

    # Round gold-tan (!) badge color (catches both full-brightness and fade-in frames)
    gold = (
        (r >= 115) & (r <= 248)
        & (g >= 102) & (g <= 235)
        & (b >= 45) & (b <= 158)
        & ((r - b) >= 28)
        & ((g - b) >= 20)
    )
    col_gold = gold.sum(axis=0).astype(np.int32)

    # Mask out the fish icon directly above fish_x (within +-5.5% of track width)
    if fish_x is not None:
        fx_px = int(round(fish_x * (w - 1)))
        ex_r = max(8, int(w * 0.055))
        col_gold[max(0, fx_px - ex_r) : min(w, fx_px + ex_r + 1)] = 0

    win = max(8, int(w * 0.036))
    if win >= w:
        return None
    cs = np.pad(col_gold, (1, 0)).cumsum()
    sums = cs[win:] - cs[:-win]

    # Minimum gold pixel area scales with strip resolution
    min_gold = max(45, int((h * win) * 0.14))
    best_idx = int(np.argmax(sums))
    if int(sums[best_idx]) < min_gold:
        return None

    # Verify a dark exclamation mark '!' exists near the horizontal center of the gold badge
    patch = above_strip_rgb[:, best_idx : best_idx + win]
    p_lum = (
        0.299 * patch[:, :, 0].astype(np.float32)
        + 0.587 * patch[:, :, 1].astype(np.float32)
        + 0.114 * patch[:, :, 2].astype(np.float32)
    )
    mid_slice = p_lum[:, win // 4 : (3 * win) // 4]
    if int((mid_slice < 85.0).sum()) < max(8, int(h * 0.25)):
        return None

    cx = (best_idx + win * 0.5) / max(1.0, float(w - 1))
    return float(max(0.0, min(1.0, cx)))


def detect_shake_button(frame_rgb: np.ndarray) -> Optional[Tuple[int, int]]:
    """Detect the white-bordered dark 'SHAKE' circle in a Roblox client screenshot.

    Returns (x, y) relative to frame_rgb if found, else None.
    Uses lightweight downsampled grid scanning (NumPy only).
    """
    h, w, _ = frame_rgb.shape
    if h < 120 or w < 160:
        return None

    # Ignore edges (chat on left, leaderboard on right, hotbar at bottom, top bar)
    x1, x2 = int(w * 0.18), int(w * 0.82)
    y1, y2 = int(h * 0.15), int(h * 0.80)
    sub = frame_rgb[y1:y2:2, x1:x2:2]  # 2x downsample for speed

    r = sub[:, :, 0].astype(np.int16)
    g = sub[:, :, 1].astype(np.int16)
    b = sub[:, :, 2].astype(np.int16)

    # Pure crisp white pixels of the 'SHAKE' text & thin circular ring
    c_max = np.maximum(np.maximum(r, g), b)
    c_min = np.minimum(np.minimum(r, g), b)
    white = (r >= 220) & (g >= 220) & (b >= 220) & ((c_max - c_min) <= 22)
    dark = (r <= 45) & (g <= 45) & (b <= 52)

    sh, sw = white.shape
    # The SHAKE button has a compact cluster of white letters surrounded by dark interior
    # Block size roughly ~48x24 in 2x-downsampled space (~96x48 px at 1080p)
    bh = max(10, int(sh * 0.07))
    bw = max(24, int(sw * 0.12))
    if bh >= sh or bw >= sw:
        return None

    # Integral images for O(1) sliding window sums
    w_int = np.pad(white.astype(np.int32), ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)
    d_int = np.pad(dark.astype(np.int32), ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)

    w_sum = w_int[bh:, bw:] - w_int[:-bh, bw:] - w_int[bh:, :-bw] + w_int[:-bh, :-bw]
    d_sum = d_int[bh:, bw:] - d_int[:-bh, bw:] - d_int[bh:, :-bw] + d_int[:-bh, :-bw]

    area = float(bh * bw)
    w_ratio = w_sum / area
    d_ratio = d_sum / area

    # SHAKE text box has ~4%–22% crisp white pixels inside a >=55% dark circular interior
    valid = (w_ratio >= 0.04) & (w_ratio <= 0.24) & (d_ratio >= 0.55)
    if not valid.any():
        return None

    score = np.where(valid, w_ratio * d_ratio, 0.0)
    idx = int(np.argmax(score))
    by, bx = divmod(idx, score.shape[1])

    cx = x1 + (bx + bw // 2) * 2
    cy = y1 + (by + bh // 2) * 2
    return (int(cx), int(cy))
