"""PD + physics-aware reeling controller for Fisch."""

from __future__ import annotations

from dataclasses import dataclass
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
        self._prev_t: Optional[float] = None
        self._bar_vel: float = 0.0
        self._fish_vel: float = 0.0
        self._holding: bool = False

        # Anti-Perfect Catch state (resets every catch)
        self._reel_start_t: Optional[float] = None
        self._perfect_broken: bool = False
        self._break_start_t: Optional[float] = None
        self._break_dir_right: Optional[bool] = None
        self._outside_since_t: Optional[float] = None

        # Halibut Auto-CRIT (!) hold memory + 2-frame confirmation debounce:
        # 1) Requires 2 consecutive matching frames to confirm a new (!) (blocks 1-frame noise!)
        # 2) Holds the (!) drop zone for 0.90s AFTER the badge disappears while arrows fall!
        self._active_excl_x: Optional[float] = None
        self._excl_last_seen_t: Optional[float] = None
        self._pending_excl_x: Optional[float] = None
        self._pending_excl_hits: int = 0
        self._crit_chase_start_t: Optional[float] = None
        self._smooth_target_x: Optional[float] = None

    def reset(self) -> None:
        self._prev_bar = None
        self._prev_fish = None
        self._prev_t = None
        self._bar_vel = 0.0
        self._fish_vel = 0.0
        self._holding = False
        self._reel_start_t = None
        self._perfect_broken = False
        self._break_start_t = None
        self._break_dir_right = None
        self._outside_since_t = None
        self._active_excl_x = None
        self._excl_last_seen_t = None
        self._pending_excl_x = None
        self._pending_excl_hits = 0
        self._crit_chase_start_t = None
        self._smooth_target_x = None

    def update(self, det: DetectionResult, now: float) -> ControlOutput:
        if self._reel_start_t is None:
            self._reel_start_t = now

        # Hold current output briefly if fish or bar momentarily dropped for 1 frame
        fish_x = det.fish_x if det.fish_x is not None else self._prev_fish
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

        # Estimate smoothed velocities (EMA low-pass filter suppresses pixel jitter)
        if self._prev_t is not None:
            dt = now - self._prev_t
            if 0.002 <= dt <= 0.25:
                alpha = min(0.55, dt / (dt + 0.035))
                if self._prev_bar is not None and det.bar_center is not None:
                    inst_bar_v = (bar_c - self._prev_bar) / dt
                    inst_bar_v = max(-4.0, min(4.0, inst_bar_v))
                    self._bar_vel = (1.0 - alpha) * self._bar_vel + alpha * inst_bar_v
                if self._prev_fish is not None and det.fish_x is not None:
                    inst_fish_v = (fish_x - self._prev_fish) / dt
                    inst_fish_v = max(-4.0, min(4.0, inst_fish_v))
                    self._fish_vel = (1.0 - alpha) * self._fish_vel + alpha * inst_fish_v

        self._prev_t = now
        if det.bar_center is not None:
            self._prev_bar = bar_c
        if det.fish_x is not None:
            self._prev_fish = fish_x

        error = fish_x - bar_c

        # ------------------------------------------------------------------
        # Optional Anti-Perfect Catch: intentionally slip outside bar briefly
        # once per catch (~0.12s outside), then return to normal PD tracking.
        # ------------------------------------------------------------------
        if self.config.avoid_perfect_catch and not self._perfect_broken:
            bar_l = det.bar_left if det.bar_left is not None else (bar_c - bar_w * 0.5)
            bar_r = det.bar_right if det.bar_right is not None else (bar_c + bar_w * 0.5)
            is_outside = (fish_x < bar_l - 0.012) or (fish_x > bar_r + 0.012)

            if is_outside:
                if self._outside_since_t is None:
                    self._outside_since_t = now
                elif (now - self._outside_since_t) >= 0.12:
                    self._perfect_broken = True
            else:
                self._outside_since_t = None

            # Trigger controlled slip after 0.25s of stable reeling
            if not self._perfect_broken and (now - self._reel_start_t) >= 0.25:
                if self._break_start_t is None:
                    self._break_start_t = now
                    # Push bar toward whichever side of the track has more room
                    self._break_dir_right = fish_x < 0.52

                # Safety cap (0.75s max) so we never lose the fish
                if (now - self._break_start_t) < 0.75:
                    self._holding = bool(self._break_dir_right)
                    return ControlOutput(
                        hold_mouse=self._holding,
                        error=error,
                        bar_vel=self._bar_vel,
                        fish_vel=self._fish_vel,
                        signal=1.0 if self._holding else -1.0,
                        breaking_perfect=True,
                    )
                else:
                    self._perfect_broken = True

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
                if dist <= bar_w * 0.88:
                    # Sweet spot: midpoint covers BOTH fish AND falling arrows at once!
                    raw_target_x = 0.5 * (fish_x + excl_x)
                    chasing_crit = True
                    self._crit_chase_start_t = None
                else:
                    # Far (!): bring near edge of bar onto (!) and hold until arrows land
                    if self._crit_chase_start_t is None:
                        self._crit_chase_start_t = now
                    if (now - self._crit_chase_start_t) <= 1.25:
                        toward_fish = 1.0 if fish_x > excl_x else -1.0
                        raw_target_x = max(0.05, min(0.95, excl_x + toward_fish * (bar_w * 0.35)))
                        chasing_crit = True
        else:
            self._active_excl_x = None
            self._excl_last_seen_t = None
            self._crit_chase_start_t = None

        # Smooth target transitions slightly so switching between fish and (!) glides
        # cleanly without harsh slamming or overshooting
        if self._smooth_target_x is None:
            target_x = raw_target_x
        elif chasing_crit or abs(raw_target_x - self._smooth_target_x) > 0.06:
            target_x = 0.35 * raw_target_x + 0.65 * self._smooth_target_x
        else:
            target_x = raw_target_x
        self._smooth_target_x = target_x

        error = target_x - bar_c

        # Wall / ankle snap: when target is pinned to extreme left or right,
        # keep the bar pressed cleanly against the wall without hunting.
        edge_margin = max(0.025, min(0.18, bar_w * self.config.edge_snap_ratio))
        if target_x <= edge_margin:
            self._holding = False
            return ControlOutput(False, error, self._bar_vel, self._fish_vel, -1.0, chasing_crit=chasing_crit)
        if target_x >= (1.0 - edge_margin):
            self._holding = True
            return ControlOutput(True, error, self._bar_vel, self._fish_vel, 1.0, chasing_crit=chasing_crit)

        # PD control signal: positive => accelerate right (hold), negative => left (release)
        target_vel = 0.0 if chasing_crit else (self.config.fish_vel_weight * self._fish_vel)
        signal = (
            self.config.kp * error
            + self.config.kd * (target_vel - self._bar_vel)
        )

        # Adaptive deadband: slightly calmer on wide bars (>=35% width) so movements stay neat
        db = self.config.deadband
        if bar_w >= 0.35:
            db = max(db, min(0.032, bar_w * 0.045))
        if signal > db:
            self._holding = True
        elif signal < -db:
            self._holding = False

        return ControlOutput(
            hold_mouse=self._holding,
            error=error,
            bar_vel=self._bar_vel,
            fish_vel=self._fish_vel,
            signal=signal,
            chasing_crit=chasing_crit,
        )
