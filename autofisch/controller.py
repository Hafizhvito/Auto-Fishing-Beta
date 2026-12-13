"""Physics-aware PD reeling controller for Fisch."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Optional

from .config import AppConfig
from .detector import DetectionResult


@dataclass
class ControlOutput:
    hold_mouse: bool
    error: float
    bar_vel: float
    fish_vel: float
    signal: float
    breaking_perfect: bool = False
    chasing_crit: bool = False
    metronome_hit: bool = False


class ReelController:
    """Computes whether Left Mouse should be held or released each frame.

    Fisch bar physics behave like a 1D double integrator (holding accelerates right,
    releasing accelerates left). A PD controller with smoothed velocity estimates
    prevents oscillation/overshoot across all rod bar widths.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._prev_bar: Optional[float] = None
        self._prev_fish: Optional[float] = None
        self._prev_fresh_t: Optional[float] = None
        self._last_fresh_fish_t: Optional[float] = None
        self._bar_vel: float = 0.0
        self._fish_vel: float = 0.0
        self._holding: bool = False
        self._last_flip_t: float = -1.0

        # Anti-Perfect Catch state (resets every catch)
        self._reel_start_t: Optional[float] = None
        self._perfect_broken: bool = False
        self._break_start_t: Optional[float] = None
        self._break_dir_right: Optional[bool] = None
        self._break_cooldown_until: float = 0.0
        self._outside_since_t: Optional[float] = None

        # Halibut Auto-CRIT (!) hold memory + 2-frame confirmation debounce:
        # 1) Requires 2 consecutive matching frames to confirm a new (!) (blocks 1-frame noise!)
        # 2) Holds the (!) drop zone for 0.90s AFTER the badge disappears while arrows fall!
        self._active_excl_x: Optional[float] = None
        self._excl_last_seen_t: Optional[float] = None
        self._pending_excl_x: Optional[float] = None
        self._pending_excl_hits: int = 0
        self._crit_chase_start_t: Optional[float] = None
        self._crit_handoff_until: float = 0.0
        self._smooth_target_x: Optional[float] = None

        # Lullaby Metronome timing latch (1 clean click per sweep pass per target box)
        self._metro_hit_zone: Optional[int] = None
        self._metro_tap_until: float = 0.0
        self._metro_cooldown_until: float = 0.0
        self._metro_outside_since: Optional[float] = None

    def reset(self) -> None:
        self._prev_bar = None
        self._prev_fish = None
        self._prev_fresh_t = None
        self._last_fresh_fish_t = None
        self._bar_vel = 0.0
        self._fish_vel = 0.0
        self._holding = False
        self._last_flip_t = -1.0
        self._reel_start_t = None
        self._perfect_broken = False
        self._break_start_t = None
        self._break_dir_right = None
        self._break_cooldown_until = 0.0
        self._outside_since_t = None
        self._active_excl_x = None
        self._excl_last_seen_t = None
        self._pending_excl_x = None
        self._pending_excl_hits = 0
        self._crit_chase_start_t = None
        self._crit_handoff_until = 0.0
        self._smooth_target_x = None
        self._metro_hit_zone = None
        self._metro_tap_until = 0.0
        self._metro_cooldown_until = 0.0
        self._metro_outside_since = None

    def update(self, det: DetectionResult, now: float) -> ControlOutput:
        if self._reel_start_t is None:
            self._reel_start_t = now

        # ------------------------------------------------------------------
        # Metronome / Clock-Dial Mode (e.g. Lullaby rod & all Compositions):
        # NEVER press LMB off-beat (misses subtract progress & buff time!).
        # Only press LMB when the sweeping needle enters a target box, once
        # per pass through each box; release after a crisp ~65ms tap (or hold
        # slightly longer only if a narrower bar needs to slide right toward fish).
        # ------------------------------------------------------------------
        if det.metronome_active:
            bar_c_m = det.bar_center if det.bar_center is not None else 0.5
            fish_x_m = det.fish_x if det.fish_x is not None else bar_c_m
            bar_w_m = det.bar_width if det.bar_width is not None else 0.85
            err_m = fish_x_m - bar_c_m

            hit_now = False
            if det.metronome_in_zone and det.metronome_zone_id is not None:
                self._metro_outside_since = None
                if (
                    det.metronome_zone_id != self._metro_hit_zone
                    and now >= self._metro_cooldown_until
                ):
                    self._holding = True
                    self._metro_hit_zone = det.metronome_zone_id
                    self._metro_tap_until = now + 0.065
                    self._metro_cooldown_until = now + 0.16
                    hit_now = True
            else:
                # Debounce exit slightly (~45ms) so a 1-frame visual flash inside a wide
                # zone (e.g. Quickening Symphony) never unlatches & double-clicks!
                if self._metro_hit_zone is not None:
                    if self._metro_outside_since is None:
                        self._metro_outside_since = now
                    elif (now - self._metro_outside_since) >= 0.045:
                        self._metro_hit_zone = None
                        self._metro_outside_since = None

            if self._holding and now >= self._metro_tap_until:
                # Hybrid hold: if bar is narrower (<78%) and fish is well to the right,
                # keep holding smoothly while still inside safe gap before next beat
                need_push_right = (bar_w_m < 0.78) and (err_m > 0.07) and (not det.metronome_in_zone)
                if not need_push_right:
                    self._holding = False

            return ControlOutput(
                hold_mouse=self._holding,
                error=err_m,
                bar_vel=0.0,
                fish_vel=0.0,
                signal=1.0 if self._holding else 0.0,
                metronome_hit=hit_now,
            )

        # Hold current output briefly if fish or bar momentarily dropped for 1 frame
        if det.fish_detected and det.fish_x is not None:
            self._last_fresh_fish_t = now
            fish_x = det.fish_x
        else:
            fish_x = self._prev_fish
        bar_c = det.bar_center if det.bar_center is not None else self._prev_bar
        bar_w = det.bar_width if det.bar_width is not None else 0.14

        if fish_x is None or bar_c is None:
            return ControlOutput(
                hold_mouse=self._holding,
                error=0.0,
                bar_vel=self._bar_vel,
                fish_vel=self._fish_vel,
                signal=0.0,
            )

        # Estimate smoothed velocities ONLY from real camera measurements.
        # Skip brief (<30ms) exact duplicate frames from 60fps Roblox vs 85-100fps bot
        # so bar_vel doesn't sawtooth, while guaranteeing >=30ms always updates cleanly
        # (prevents any frozen-frame / wall deadlock!).
        if self._prev_fresh_t is None:
            if det.bar_center is not None:
                self._prev_bar = bar_c
            if det.fish_x is not None:
                self._prev_fish = fish_x
            self._prev_fresh_t = now
        else:
            dt_f = now - self._prev_fresh_t
            is_brief_dup = (
                det.bar_center is not None
                and det.fish_x is not None
                and bar_c == self._prev_bar
                and fish_x == self._prev_fish
                and dt_f < 0.030
            )
            if not is_brief_dup and 0.004 <= dt_f <= 0.25:
                alpha_b = min(0.55, dt_f / (dt_f + 0.032))
                if self._prev_bar is not None and det.bar_center is not None:
                    inst_bv = max(-4.0, min(4.0, (bar_c - self._prev_bar) / dt_f))
                    self._bar_vel = (1.0 - alpha_b) * self._bar_vel + alpha_b * inst_bv
                alpha_f = min(0.45, dt_f / (dt_f + 0.045))
                if self._prev_fish is not None and det.fish_x is not None:
                    inst_fv = max(-4.0, min(4.0, (fish_x - self._prev_fish) / dt_f))
                    self._fish_vel = (1.0 - alpha_f) * self._fish_vel + alpha_f * inst_fv
                if det.bar_center is not None:
                    self._prev_bar = bar_c
                if det.fish_x is not None:
                    self._prev_fish = fish_x
                self._prev_fresh_t = now
            elif dt_f > 0.25:
                self._bar_vel = 0.0
                self._fish_vel = 0.0
                if det.bar_center is not None:
                    self._prev_bar = bar_c
                if det.fish_x is not None:
                    self._prev_fish = fish_x
                self._prev_fresh_t = now

        error = fish_x - bar_c

        # ------------------------------------------------------------------
        # Optional Anti-Perfect Catch: geometry-aware, retry-capable gentle
        # slip so EVERY catch cleanly breaks Perfect Catch by stepping just
        # slightly outside the bar (~0.09s), then immediately resuming PD.
        # ------------------------------------------------------------------
        if self.config.avoid_perfect_catch and not self._perfect_broken:
            bar_l = det.bar_left if det.bar_left is not None else (bar_c - bar_w * 0.5)
            bar_r = det.bar_right if det.bar_right is not None else (bar_c + bar_w * 0.5)
            clear_margin = 0.018
            outside_confirm_sec = 0.09
            is_outside = (fish_x < bar_l - clear_margin) or (fish_x > bar_r + clear_margin)

            if is_outside:
                if self._outside_since_t is None:
                    self._outside_since_t = now
                elif (now - self._outside_since_t) >= outside_confirm_sec:
                    self._perfect_broken = True
                    self._break_start_t = None
                    self._break_dir_right = None
            else:
                self._outside_since_t = None

            if not self._perfect_broken and (now - self._reel_start_t) >= 0.08:
                # Check which sides can physically place the bar outside fish_x on [0, 1]
                can_clear_right = fish_x <= (1.0 - bar_w - clear_margin)
                can_clear_left = fish_x >= (bar_w + clear_margin)

                if now >= self._break_cooldown_until:
                    if self._break_start_t is not None:
                        # If fish moved and made the current direction infeasible, pivot immediately
                        if self._break_dir_right and not can_clear_right:
                            if can_clear_left:
                                self._break_dir_right = False
                                self._break_start_t = now
                            else:
                                self._break_start_t = None
                                self._break_dir_right = None
                        elif (not self._break_dir_right) and not can_clear_left:
                            if can_clear_right:
                                self._break_dir_right = True
                                self._break_start_t = now
                            else:
                                self._break_start_t = None
                                self._break_dir_right = None
                    elif can_clear_right or can_clear_left:
                        # Start slip toward whichever feasible side requires the shortest travel
                        if can_clear_right and can_clear_left:
                            dist_right = max(0.0, (fish_x + clear_margin + bar_w * 0.5) - bar_c)
                            dist_left = max(0.0, bar_c - (fish_x - clear_margin - bar_w * 0.5))
                            self._break_dir_right = dist_right <= dist_left
                        else:
                            self._break_dir_right = can_clear_right
                        self._break_start_t = now

                    if self._break_start_t is not None:
                        if (now - self._break_start_t) < 0.85:
                            push_right = bool(self._break_dir_right)
                            # Aim PD gently just past the bar edge ("keluar sedikit aja")
                            # so the bar pre-brakes instead of flying far across the track.
                            # Keep target unclamped so near-wall slips don't stop 1px short!
                            overshoot_pad = 0.018
                            if push_right:
                                slip_target = fish_x + bar_w * 0.5 + clear_margin + overshoot_pad
                            else:
                                slip_target = fish_x - bar_w * 0.5 - clear_margin - overshoot_pad
                            slip_err = slip_target - bar_c
                            slip_sig = (
                                max(2.8, self.config.kp) * slip_err
                                - max(0.36, self.config.kd) * self._bar_vel
                            )
                            if slip_sig > 0.005:
                                self._holding = True
                            elif slip_sig < -0.005:
                                self._holding = False

                            return ControlOutput(
                                hold_mouse=self._holding,
                                error=error,
                                bar_vel=self._bar_vel,
                                fish_vel=self._fish_vel,
                                signal=slip_sig,
                                breaking_perfect=True,
                            )
                        else:
                            # Safety cap hit without confirming outside: recover progress briefly
                            # via normal PD, then automatically retry (never falsely give up!)
                            self._break_start_t = None
                            self._break_dir_right = None
                            self._break_cooldown_until = now + 0.30

        # ------------------------------------------------------------------
        # Optional Halibut Harpoon Auto-CRIT (!):
        # 1. Remember (!) position for 0.90s AFTER the badge disappears so the
        #    bar stays underneath until ALL falling harpoon arrows finish landing!
        # 2. Cover BOTH fish + (!) simultaneously whenever within bar width.
        # ------------------------------------------------------------------
        crit_hold_after_sec = 0.90
        raw_target_x = fish_x
        chasing_crit = False

        if self.config.halibut_auto_crit:
            if det.excl_x is not None:
                if (
                    self._active_excl_x is not None
                    and abs(det.excl_x - self._active_excl_x) < 0.08
                ):
                    # Same confirmed (!) badge -> lightly smooth position & refresh timer
                    self._active_excl_x = 0.65 * det.excl_x + 0.35 * self._active_excl_x
                    self._excl_last_seen_t = now
                    self._pending_excl_x = None
                    self._pending_excl_hits = 0
                else:
                    # New (!) candidate -> require 2 consecutive matching frames to confirm
                    if (
                        self._pending_excl_x is not None
                        and abs(det.excl_x - self._pending_excl_x) < 0.05
                    ):
                        self._pending_excl_hits += 1
                    else:
                        self._pending_excl_x = det.excl_x
                        self._pending_excl_hits = 1

                    if self._pending_excl_hits >= 2:
                        self._active_excl_x = det.excl_x
                        self._excl_last_seen_t = now
                        self._crit_chase_start_t = None
                        self._pending_excl_x = None
                        self._pending_excl_hits = 0
            else:
                self._pending_excl_x = None
                self._pending_excl_hits = 0
                if (
                    self._active_excl_x is not None
                    and self._excl_last_seen_t is not None
                    and (now - self._excl_last_seen_t) > crit_hold_after_sec
                ):
                    # Falling arrows have finished -> clear memory and return to fish
                    self._active_excl_x = None
                    self._excl_last_seen_t = None
                    self._crit_chase_start_t = None

            if self._active_excl_x is not None:
                excl_x = self._active_excl_x
                dist = abs(excl_x - fish_x)
                half_b = bar_w * 0.5
                # Joint coverage: whenever both fish AND (!) fit inside the bar together
                # (<= 94% of bar width), aim squarely at their midpoint so BOTH stay inside
                # the bar simultaneously with balanced margin on both sides!
                if dist <= bar_w * 0.94:
                    joint_c = 0.5 * (fish_x + excl_x)
                    raw_target_x = max(half_b, min(1.0 - half_b, joint_c))
                    chasing_crit = True
                    self._crit_chase_start_t = None
                else:
                    # Far (!): bring near edge of bar onto (!) (staying as close to fish
                    # as physically possible) and hold until falling arrow lands
                    if self._crit_chase_start_t is None:
                        self._crit_chase_start_t = now
                    if (now - self._crit_chase_start_t) <= 1.15:
                        toward_fish = 1.0 if fish_x > excl_x else -1.0
                        far_c = excl_x + toward_fish * (bar_w * 0.38)
                        raw_target_x = max(half_b, min(1.0 - half_b, far_c))
                        chasing_crit = True
        else:
            self._active_excl_x = None
            self._excl_last_seen_t = None
            self._crit_chase_start_t = None

        # Smooth target transitions ONLY during Halibut Auto-CRIT (!) and its brief
        # 0.16s handoff back to fish — NEVER add smoothing lag on fast/teleporting fish!
        if chasing_crit:
            self._crit_handoff_until = now + 0.16
        if self._smooth_target_x is None:
            target_x = raw_target_x
        elif chasing_crit or (now < self._crit_handoff_until and abs(raw_target_x - self._smooth_target_x) > 0.04):
            target_x = 0.35 * raw_target_x + 0.65 * self._smooth_target_x
        else:
            target_x = raw_target_x
        self._smooth_target_x = target_x

        error = target_x - bar_c

        # Wall / ankle snap: ONLY snap to extreme wall when we have a fresh fish
        # reading (<0.12s old) so a momentarily occluded fish at the edge NEVER
        # keeps the bar pinned endlessly against the left or right wall!
        fish_is_fresh = (
            det.fish_detected
            or (self._last_fresh_fish_t is not None and (now - self._last_fresh_fish_t) < 0.12)
        )
        edge_margin = max(0.025, min(0.135, bar_w * self.config.edge_snap_ratio))
        if fish_is_fresh and target_x <= edge_margin:
            self._holding = False
            return ControlOutput(False, error, self._bar_vel, self._fish_vel, -1.0, chasing_crit=chasing_crit)
        if fish_is_fresh and target_x >= (1.0 - edge_margin):
            self._holding = True
            return ControlOutput(True, error, self._bar_vel, self._fish_vel, 1.0, chasing_crit=chasing_crit)

        # Soft deadzone on fish_vel suppresses 1-2px detector flicker when fish is steady
        fv = self._fish_vel
        fv_clean = 0.0 if abs(fv) < 0.08 else math.copysign(abs(fv) - 0.08, fv)
        target_vel = 0.0 if chasing_crit else (self.config.fish_vel_weight * fv_clean)

        # Gentle relative quadratic stopping brake reduces overshoot on fast fish jumps
        # while staying 100% anchored to real camera bar_c (zero hallucinated drift!)
        rel_v = self._bar_vel - target_vel
        brake_pos = 0.08 * rel_v * abs(rel_v)
        signal = self.config.kp * (error - brake_pos) + self.config.kd * (target_vel - self._bar_vel)

        # Tight clean deadband (eliminates wide-bar 0.032 wobble!) + Roblox-safe 26ms
        # minimum pulse width so 60Hz Roblox never drops a click (bypassed on big error).
        db = min(self.config.deadband, 0.004)
        desired = self._holding
        if signal > db:
            desired = True
        elif signal < -db:
            desired = False

        if desired != self._holding:
            if abs(error) > 0.05 or (now - self._last_flip_t) >= 0.026:
                self._holding = desired
                self._last_flip_t = now

        return ControlOutput(
            hold_mouse=self._holding,
            error=error,
            bar_vel=self._bar_vel,
            fish_vel=self._fish_vel,
            signal=signal,
            chasing_crit=chasing_crit,
        )
