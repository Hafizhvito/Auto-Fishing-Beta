"""Lightweight Tkinter control panel & ROI calibration overlay (0 extra deps)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Optional

from .config import AppConfig
from .recorder import SampleRecorder, clear_temp_captures, get_temp_storage_mb
from .state_machine import BotState, FishingBot
from .win32_utils import (
    VK_ESCAPE,
    VK_F1,
    VK_F2,
    VK_F3,
    VK_F4,
    HotkeyPoller,
    enable_dpi_awareness,
    find_roblox_client_rect,
)

# Color palette (clean dark UI)
BG_MAIN = "#12151c"
BG_CARD = "#1b202b"
BG_INPUT = "#252c3b"
FG_TEXT = "#e6ebf5"
FG_MUTED = "#8d99ae"
ACCENT_BLUE = "#3b82f6"
ACCENT_GREEN = "#22c55e"
ACCENT_AMBER = "#f59e0b"
ACCENT_RED = "#ef4444"

PID_PRESETS = {
    "Balanced (Default)": (2.6, 0.38, 0.65),
    "Aggressive (Fast Fish)": (3.4, 0.45, 0.80),
    "Smooth (Wide Bar)": (1.9, 0.32, 0.50),
}

# (key, label): (cast_hold, recast_delay, wait_timeout, post_cast, reel_grace)
SPEED_PRESETS = {
    "turbo": ("Turbo (Ultra Cepat)", (0.16, 0.48, 3.5, 0.06, 0.35)),
    "fast": ("Fast (Ngebut / Lure 100%)", (0.18, 0.55, 4.0, 0.08, 0.40)),
    "medium": ("Medium (Seimbang)", (0.45, 0.80, 6.0, 0.10, 0.45)),
    "slow": ("Slow (Santai / Anti-Lag)", (0.75, 1.25, 10.0, 0.15, 0.60)),
}
SPEED_LABEL_TO_KEY = {label: key for key, (label, _) in SPEED_PRESETS.items()}

SHAKE_LABELS = {
    "off": "Off (Lure 100%)",
    "navigation": "UI Navigation (\\ + Enter)",
    "click": "Auto-Click Tombol SHAKE (Beta / Testing)",
}
SHAKE_LABEL_TO_KEY = {v: k for k, v in SHAKE_LABELS.items()}

# Verified rod profiles appear here as each rod is calibrated & verified
DETECTOR_LABELS = {
    "normal_white": "Normal (Bar Putih)",
    "astraeus_serenade": "Astraeus Serenade (Default / Mastery)",
    "halibut_harpoon": "Halibut Harpoon (All Skins + CRIT !)",
    "olympian_godbreaker": "Olympian Godbreaker (Default / Angel's)",
    "masterline": "Masterline (Default / Lucis Seraphim)",
    "blade_of_glorp": "Blade Of Glorp (Default / Mastery)",
    "universal_skin": "Universal / Auto",
}
DETECTOR_LABEL_TO_KEY = {v: k for k, v in DETECTOR_LABELS.items()}

DETECTOR_NOTES = {
    "astraeus_serenade": "Note: Default, mastery/non-mastery skin (skin lain mungkin beda bar).",
    "halibut_harpoon": "Note: Support Default (Biru), Pufferfish (Emas), Krakenling & Mastery (Hijau).",
    "olympian_godbreaker": "Note: Support Default (Bar Putih) & Angel's Minigame (Silver-Putih).",
    "masterline": "Note: Support Default (Pastel Cream-Cyan) & Sanctuarium Lucis Seraphim (Emas).",
    "blade_of_glorp": "Note: Support Default & Mastery (bar lime-hijau, kebal efek slash laser).",
}


class RoiCalibrationOverlay:
    """Fullscreen translucent drag-box overlay for calibrating the track bar ROI."""

    def __init__(self, parent: tk.Tk, on_selected) -> None:
        self._parent = parent
        self._on_selected = on_selected
        self._start_x = 0
        self._start_y = 0
        self._rect_id: Optional[int] = None

        self.win = tk.Toplevel(parent)
        self.win.attributes("-fullscreen", True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.32)
        self.win.configure(bg="#000000", cursor="crosshair")

        self.canvas = tk.Canvas(
            self.win, bg="#000000", highlightthickness=0, cursor="crosshair"
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        sw = self.win.winfo_screenwidth()
        self.canvas.create_text(
            sw // 2,
            70,
            text="Drag kotak melingkupi TRACK BAR minigame Fisch (ujung kiri ke kanan)\nTekan ESC atau klik kanan untuk batal",
            fill="#ffffff",
            font=("Segoe UI", 14, "bold"),
            justify=tk.CENTER,
        )

        self.canvas.bind("<ButtonPress-1>", self._on_down)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_up)
        self.canvas.bind("<ButtonPress-3>", lambda _e: self._cancel())
        self.win.bind("<Escape>", lambda _e: self._cancel())
        self.win.focus_force()

    def _on_down(self, event: tk.Event) -> None:
        self._start_x = event.x_root
        self._start_y = event.y_root
        if self._rect_id is not None:
            self.canvas.delete(self._rect_id)
        self._rect_id = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y, outline="#22c55e", width=3
        )

    def _on_drag(self, event: tk.Event) -> None:
        if self._rect_id is not None:
            x0 = self._start_x - self.win.winfo_rootx()
            y0 = self._start_y - self.win.winfo_rooty()
            self.canvas.coords(self._rect_id, x0, y0, event.x, event.y)

    def _on_up(self, event: tk.Event) -> None:
        x1 = min(self._start_x, event.x_root)
        y1 = min(self._start_y, event.y_root)
        x2 = max(self._start_x, event.x_root)
        y2 = max(self._start_y, event.y_root)
        self.win.destroy()
        if (x2 - x1) >= 40 and (y2 - y1) >= 12:
            self._on_selected(x1, y1, x2, y2)

    def _cancel(self) -> None:
        self.win.destroy()


class AutoFischApp:
    def __init__(self) -> None:
        enable_dpi_awareness()
        self.config = AppConfig.load()
        if self.config.detector_mode not in DETECTOR_LABELS:
            self.config.detector_mode = "normal_white"
            self.config.save()
        self.bot = FishingBot(self.config)
        self.recorder = SampleRecorder(self.bot.resolve_roi)
        self.hotkeys = HotkeyPoller((VK_F1, VK_F2, VK_F3, VK_F4, VK_ESCAPE))
        self._calibrating = False

        self.root = tk.Tk()
        self.root.title("Auto-FISCH")
        self.root.configure(bg=BG_MAIN)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._setup_styles()
        self._build_ui()
        self._schedule_tick()

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=BG_INPUT, background=BG_INPUT, foreground=FG_TEXT)
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            foreground=[("readonly", FG_TEXT)],
            selectbackground=[("readonly", BG_INPUT)],
            selectforeground=[("readonly", FG_TEXT)],
        )

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 6}

        # --- Header & Status Badge ---
        hdr = tk.Frame(self.root, bg=BG_MAIN)
        hdr.pack(fill=tk.X, padx=12, pady=(10, 4))

        tk.Label(
            hdr, text="Auto-FISCH", bg=BG_MAIN, fg=FG_TEXT, font=("Segoe UI", 13, "bold")
        ).pack(side=tk.LEFT)

        self.badge_var = tk.StringVar(value="STOPPED")
        self.badge_lbl = tk.Label(
            hdr,
            textvariable=self.badge_var,
            bg=BG_INPUT,
            fg=FG_MUTED,
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=2,
        )
        self.badge_lbl.pack(side=tk.RIGHT)

        # --- Live Mini-Bar Visualizer Card ---
        vis_card = tk.Frame(self.root, bg=BG_CARD, padx=10, pady=8)
        vis_card.pack(fill=tk.X, **pad)

        top_info = tk.Frame(vis_card, bg=BG_CARD)
        top_info.pack(fill=tk.X, pady=(0, 6))

        self.stats_var = tk.StringVar(value="FPS: 0 | Catches: 0 | Roblox: -")
        tk.Label(
            top_info, textvariable=self.stats_var, bg=BG_CARD, fg=FG_MUTED, font=("Consolas", 9)
        ).pack(side=tk.LEFT)

        self.click_var = tk.StringVar(value="LMB: UP")
        self.click_lbl = tk.Label(
            top_info, textvariable=self.click_var, bg=BG_CARD, fg=FG_MUTED, font=("Consolas", 9, "bold")
        )
        self.click_lbl.pack(side=tk.RIGHT)

        self.bar_canvas = tk.Canvas(
            vis_card, width=320, height=30, bg="#080a0f", highlightthickness=1, highlightbackground="#334155"
        )
        self.bar_canvas.pack(fill=tk.X)

        self.msg_var = tk.StringVar(value="Siap. Tekan F1 untuk Start/Stop, F3 untuk Test Deteksi.")
        tk.Label(
            vis_card, textvariable=self.msg_var, bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9), anchor="w"
        ).pack(fill=tk.X, pady=(5, 0))

        # --- Action Buttons ---
        btn_row = tk.Frame(self.root, bg=BG_MAIN)
        btn_row.pack(fill=tk.X, padx=12, pady=4)

        self.start_btn = tk.Button(
            btn_row,
            text="Start (F1)",
            command=self.toggle_auto,
            bg=ACCENT_GREEN,
            fg="#05130a",
            activebackground="#16a34a",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=12,
            pady=6,
            cursor="hand2",
        )
        self.start_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        self.preview_btn = tk.Button(
            btn_row,
            text="Test Deteksi (F3)",
            command=self.toggle_preview,
            bg=ACCENT_BLUE,
            fg="#ffffff",
            activebackground="#2563eb",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=10,
            pady=6,
            cursor="hand2",
        )
        self.preview_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

        tk.Button(
            btn_row,
            text="Kalibrasi (F2)",
            command=self.open_calibration,
            bg=BG_INPUT,
            fg=FG_TEXT,
            activebackground="#334155",
            font=("Segoe UI", 9),
            relief=tk.FLAT,
            padx=10,
            pady=6,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(4, 0))

        # --- Settings Card ---
        cfg_card = tk.Frame(self.root, bg=BG_CARD, padx=10, pady=8)
        cfg_card.pack(fill=tk.X, **pad)

        # Row 0: Speed Preset selector (auto-fills Cast Hold, Jeda Recast, Timeout & internal grace)
        tk.Label(cfg_card, text="Kecepatan:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).grid(
            row=0, column=0, sticky="w", pady=4
        )
        default_speed_lbl = SPEED_PRESETS.get(
            self.config.speed_preset, SPEED_PRESETS["medium"]
        )[0]
        if self.config.speed_preset == "custom":
            default_speed_lbl = "Custom (Manual)"
        self.speed_var = tk.StringVar(value=default_speed_lbl)
        speed_cb = ttk.Combobox(
            cfg_card,
            textvariable=self.speed_var,
            values=[v[0] for v in SPEED_PRESETS.values()] + ["Custom (Manual)"],
            state="readonly",
            width=24,
        )
        speed_cb.grid(row=0, column=1, columnspan=3, sticky="ew", pady=4, padx=(6, 0))
        speed_cb.bind("<<ComboboxSelected>>", self._on_speed_preset_selected)

        # Row 1: Cast hold & Recast delay
        self.cast_var = tk.StringVar(value=f"{self.config.cast_hold_sec:.2f}")
        self.recast_var = tk.StringVar(value=f"{self.config.recast_delay_sec:.2f}")
        self._add_pair_row(
            cfg_card,
            1,
            "Cast Hold (s):",
            self.cast_var,
            "Jeda Recast (s):",
            self.recast_var,
        )

        # Row 2: Target catches (0 = unlimited) & Wait timeout
        self.max_catches_var = tk.StringVar(value=str(int(self.config.max_catches)))
        self.wait_timeout_var = tk.StringVar(value=f"{self.config.wait_timeout_sec:.1f}")
        self._add_pair_row(
            cfg_card,
            2,
            "Target (0=∞):",
            self.max_catches_var,
            "Timeout (s):",
            self.wait_timeout_var,
        )

        # Row 3: Kp & Kd
        self.kp_var = tk.StringVar(value=f"{self.config.kp:.2f}")
        self.kd_var = tk.StringVar(value=f"{self.config.kd:.2f}")
        self._add_pair_row(cfg_card, 3, "PID Kp:", self.kp_var, "PID Kd:", self.kd_var)

        # Row 4: PID Preset
        tk.Label(cfg_card, text="Preset Kontrol:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).grid(
            row=4, column=0, sticky="w", pady=4
        )
        self.preset_var = tk.StringVar(value="Balanced (Default)")
        preset_cb = ttk.Combobox(
            cfg_card,
            textvariable=self.preset_var,
            values=list(PID_PRESETS.keys()),
            state="readonly",
            width=24,
        )
        preset_cb.grid(row=4, column=1, columnspan=3, sticky="ew", pady=4, padx=(6, 0))
        preset_cb.bind("<<ComboboxSelected>>", self._on_preset_selected)

        # Row 5: Auto-Shake mode
        tk.Label(cfg_card, text="Auto-Shake:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).grid(
            row=5, column=0, sticky="w", pady=4
        )
        self.shake_var = tk.StringVar(
            value=SHAKE_LABELS.get(self.config.auto_shake_mode, SHAKE_LABELS["off"])
        )
        shake_cb = ttk.Combobox(
            cfg_card,
            textvariable=self.shake_var,
            values=list(SHAKE_LABELS.values()),
            state="readonly",
            width=24,
        )
        shake_cb.grid(row=5, column=1, columnspan=3, sticky="ew", pady=4, padx=(6, 0))
        shake_cb.bind("<<ComboboxSelected>>", lambda _e: self.apply_settings())

        # Row 6: Detector / Rod Profile Mode
        tk.Label(cfg_card, text="Profil Rod:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).grid(
            row=6, column=0, sticky="w", pady=4
        )
        self.detector_var = tk.StringVar(
            value=DETECTOR_LABELS.get(self.config.detector_mode, DETECTOR_LABELS["normal_white"])
        )
        det_cb = ttk.Combobox(
            cfg_card,
            textvariable=self.detector_var,
            values=list(DETECTOR_LABELS.values()),
            state="readonly",
            width=24,
        )
        det_cb.grid(row=6, column=1, columnspan=3, sticky="ew", pady=4, padx=(6, 0))
        det_cb.bind("<<ComboboxSelected>>", self._on_rod_profile_selected)

        # Short profile note (shown when a rod profile has skin caveats)
        self.rod_note_var = tk.StringVar(
            value=DETECTOR_NOTES.get(self.config.detector_mode, "")
        )
        self.rod_note_lbl = tk.Label(
            cfg_card,
            textvariable=self.rod_note_var,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 7, "italic"),
            anchor="w",
        )
        self.rod_note_lbl.grid(row=7, column=0, columnspan=4, sticky="ew", pady=(0, 2))

        # Row 8: Checkboxes (Anti-Perfect Catch + Halibut Auto-CRIT)
        opts_row = tk.Frame(cfg_card, bg=BG_CARD)
        opts_row.grid(row=8, column=0, columnspan=4, sticky="ew", pady=(2, 2))

        self.avoid_perfect_var = tk.BooleanVar(value=bool(self.config.avoid_perfect_catch))
        tk.Checkbutton(
            opts_row,
            text="Anti-Perfect",
            variable=self.avoid_perfect_var,
            command=self.apply_settings,
            bg=BG_CARD,
            fg=FG_TEXT,
            selectcolor=BG_INPUT,
            activebackground=BG_CARD,
            activeforeground=FG_TEXT,
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)

        self.halibut_crit_var = tk.BooleanVar(value=bool(self.config.halibut_auto_crit))
        tk.Checkbutton(
            opts_row,
            text="Halibut Auto-CRIT (!)",
            variable=self.halibut_crit_var,
            command=self.apply_settings,
            bg=BG_CARD,
            fg="#fbbf24",
            selectcolor=BG_INPUT,
            activebackground=BG_CARD,
            activeforeground="#fbbf24",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(10, 0))

        # Row 9: Apply + Reset Hitungan + Reset Area + Always-on-top
        foot = tk.Frame(cfg_card, bg=BG_CARD)
        foot.grid(row=9, column=0, columnspan=4, sticky="ew", pady=(6, 2))

        tk.Button(
            foot,
            text="Simpan",
            command=self.apply_settings,
            bg=BG_INPUT,
            fg=FG_TEXT,
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=8,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.LEFT)

        tk.Button(
            foot,
            text="Reset Hitungan",
            command=self._reset_catches,
            bg=BG_INPUT,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
            relief=tk.FLAT,
            padx=6,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(5, 0))

        tk.Button(
            foot,
            text="Reset Area",
            command=self.reset_roi_auto,
            bg=BG_INPUT,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
            relief=tk.FLAT,
            padx=6,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=5)

        self.topmost_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            foot,
            text="Always on Top",
            variable=self.topmost_var,
            command=lambda: self.root.attributes("-topmost", self.topmost_var.get()),
            bg=BG_CARD,
            fg=FG_MUTED,
            selectcolor=BG_INPUT,
            activebackground=BG_CARD,
            activeforeground=FG_TEXT,
            font=("Segoe UI", 8),
        ).pack(side=tk.RIGHT)

        # --- Calibration Sample Recorder Card (Temporary ROI-only capture) ---
        rec_card = tk.Frame(self.root, bg=BG_CARD, padx=10, pady=7)
        rec_card.pack(fill=tk.X, padx=12, pady=(2, 6))

        rec_top = tk.Frame(rec_card, bg=BG_CARD)
        rec_top.pack(fill=tk.X)

        tk.Label(
            rec_top, text="Rekam Rod (Temp):", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8, "bold")
        ).pack(side=tk.LEFT)

        self.rec_name_var = tk.StringVar(value="halibut_harpoon")
        tk.Entry(
            rec_top,
            textvariable=self.rec_name_var,
            width=16,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief=tk.FLAT,
            font=("Consolas", 8),
        ).pack(side=tk.LEFT, padx=6)

        self.rec_btn = tk.Button(
            rec_top,
            text="Rekam (F4)",
            command=self.toggle_record,
            bg="#d97706",
            fg="#ffffff",
            activebackground="#b45309",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=8,
            pady=2,
            cursor="hand2",
        )
        self.rec_btn.pack(side=tk.LEFT, padx=(2, 4))

        tk.Button(
            rec_top,
            text="Hapus Temp",
            command=self.clear_temp_data,
            bg=BG_INPUT,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
            relief=tk.FLAT,
            padx=6,
            pady=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.rec_info_var = tk.StringVar(value=f"Temp storage: {get_temp_storage_mb():.1f} MB (ROI-only)")
        tk.Label(
            rec_card,
            textvariable=self.rec_info_var,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Consolas", 8),
            anchor="w",
        ).pack(fill=tk.X, pady=(4, 0))

        # --- Footer hotkeys hint ---
        self.roi_var = tk.StringVar(value=self._roi_summary())
        tk.Label(
            self.root,
            textvariable=self.roi_var,
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=("Consolas", 8),
        ).pack(fill=tk.X, padx=12, pady=(0, 4))

        tk.Label(
            self.root,
            text="F1 Start/Stop | F2 Area | F3 Preview | F4 Rekam Sampel | ESC Stop",
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
        ).pack(fill=tk.X, padx=12, pady=(0, 8))

    def _add_pair_row(
        self,
        parent: tk.Frame,
        row: int,
        lbl1: str,
        var1: tk.StringVar,
        lbl2: str,
        var2: tk.StringVar,
    ) -> None:
        tk.Label(parent, text=lbl1, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).grid(
            row=row, column=0, sticky="w", pady=3
        )
        e1 = tk.Entry(
            parent,
            textvariable=var1,
            width=7,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        e1.grid(row=row, column=1, sticky="w", padx=(6, 12), pady=3)
        e1.bind("<Return>", lambda _e: self.apply_settings())

        tk.Label(parent, text=lbl2, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).grid(
            row=row, column=2, sticky="w", pady=3
        )
        e2 = tk.Entry(
            parent,
            textvariable=var2,
            width=7,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        e2.grid(row=row, column=3, sticky="w", padx=(6, 0), pady=3)
        e2.bind("<Return>", lambda _e: self.apply_settings())

    def _roi_summary(self) -> str:
        roi = self.config.roi
        if roi.use_relative:
            return (
                f"Area Bar: Auto-Roblox ({roi.rel_x1:.2f}..{roi.rel_x2:.2f}, "
                f"{roi.rel_y1:.2f}..{roi.rel_y2:.2f})"
            )
        return (
            f"Area Bar: Manual ({roi.abs_left},{roi.abs_top}) "
            f"{roi.abs_width}x{roi.abs_height}px"
        )

    # ------------------------------------------------------------------
    # Actions & settings handlers
    # ------------------------------------------------------------------
    def _on_speed_preset_selected(self, _event=None) -> None:
        label = self.speed_var.get()
        key = SPEED_LABEL_TO_KEY.get(label)
        if key and key in SPEED_PRESETS:
            cast_h, recast_d, timeout_s, post_c, grace_s = SPEED_PRESETS[key][1]
            self.cast_var.set(f"{cast_h:.2f}")
            self.recast_var.set(f"{recast_d:.2f}")
            self.wait_timeout_var.set(f"{timeout_s:.1f}")
            self.config.speed_preset = key
            self.config.post_cast_delay_sec = post_c
            self.config.reel_end_grace_sec = grace_s
            self.apply_settings(from_speed_preset=True)

    def _on_rod_profile_selected(self, _event=None) -> None:
        key = DETECTOR_LABEL_TO_KEY.get(self.detector_var.get(), "normal_white")
        self.rod_note_var.set(DETECTOR_NOTES.get(key, ""))
        # Auto-enable Halibut Auto-CRIT for Halibut Harpoon, auto-disable for other rods
        self.halibut_crit_var.set(key == "halibut_harpoon")
        self.apply_settings()

    def _on_preset_selected(self, _event=None) -> None:
        name = self.preset_var.get()
        if name in PID_PRESETS:
            kp, kd, fw = PID_PRESETS[name]
            self.kp_var.set(f"{kp:.2f}")
            self.kd_var.set(f"{kd:.2f}")
            self.config.fish_vel_weight = fw
            self.apply_settings()

    def apply_settings(self, from_speed_preset: bool = False) -> None:
        try:
            cast_h = max(0.05, min(3.0, float(self.cast_var.get())))
            recast_d = max(0.0, min(10.0, float(self.recast_var.get())))
            max_c = max(0, min(99999, int(float(self.max_catches_var.get()))))
            wait_t = max(2.0, min(60.0, float(self.wait_timeout_var.get())))
            kp_val = max(0.2, min(12.0, float(self.kp_var.get())))
            kd_val = max(0.0, min(3.0, float(self.kd_var.get())))
        except ValueError:
            self.msg_var.set("Input angka tidak valid, setting tidak diubah.")
            return

        self.config.cast_hold_sec = cast_h
        self.config.recast_delay_sec = recast_d
        self.config.max_catches = max_c
        self.config.wait_timeout_sec = wait_t
        self.config.kp = kp_val
        self.config.kd = kd_val

        # Detect if manual numbers no longer match the selected speed preset
        if not from_speed_preset:
            matched_key = None
            for k, (lbl, vals) in SPEED_PRESETS.items():
                if (
                    abs(cast_h - vals[0]) < 0.015
                    and abs(recast_d - vals[1]) < 0.015
                    and abs(wait_t - vals[2]) < 0.2
                ):
                    matched_key = k
                    self.speed_var.set(lbl)
                    break
            if matched_key is None:
                self.config.speed_preset = "custom"
                self.speed_var.set("Custom (Manual)")
            else:
                self.config.speed_preset = matched_key

        self.max_catches_var.set(str(self.config.max_catches))
        self.config.auto_shake_mode = SHAKE_LABEL_TO_KEY.get(self.shake_var.get(), "off")
        prev_det = self.config.detector_mode
        self.config.detector_mode = DETECTOR_LABEL_TO_KEY.get(
            self.detector_var.get(), "normal_white"
        )
        if self.config.detector_mode != prev_det:
            self.bot.reload_detector()
        self.config.avoid_perfect_catch = bool(self.avoid_perfect_var.get())
        self.config.halibut_auto_crit = bool(self.halibut_crit_var.get())
        self.config.save()
        self.msg_var.set("Setting tersimpan ke config.json.")

    def _reset_catches(self) -> None:
        self.bot.reset_catches()
        self.msg_var.set("Hitungan mancing direset ke 0.")

    def reset_roi_auto(self) -> None:
        self.config.roi.use_relative = True
        self.config.roi.rel_x1 = 0.296
        self.config.roi.rel_y1 = 0.816
        self.config.roi.rel_x2 = 0.704
        self.config.roi.rel_y2 = 0.878
        self.config.save()
        self.roi_var.set(self._roi_summary())
        self.msg_var.set("Area bar direset ke mode Auto-Roblox.")

    def toggle_auto(self) -> None:
        if self.bot.is_running and self.bot.mode == "auto":
            self.bot.stop()
        else:
            self.apply_settings()
            self.bot.start(preview_only=False)

    def toggle_preview(self) -> None:
        if self.bot.is_running and self.bot.mode == "preview":
            self.bot.stop()
        else:
            self.apply_settings()
            self.bot.start(preview_only=True)

    def toggle_record(self) -> None:
        if self.recorder.is_recording:
            self.recorder.stop()
            _, name, frames, mb = self.recorder.get_stats()
            self.msg_var.set(f"Rekaman '{name}' disimpan ({frames} frame, {mb:.1f} MB).")
        else:
            # Stop auto-bot so user can fish manually cleanly during sample capture
            if self.bot.is_running and self.bot.mode == "auto":
                self.bot.stop()
            rod_name = self.rec_name_var.get().strip() or "custom_rod"
            out = self.recorder.start(rod_name, fps=20)
            self.msg_var.set(f"Merekam ROI '{out.name}' (20 FPS)... Mancing manual 10-20x!")

    def clear_temp_data(self) -> None:
        if self.recorder.is_recording:
            self.recorder.stop()
        clear_temp_captures()
        self.rec_info_var.set("Temp storage: 0.0 MB (bersih)")
        self.msg_var.set("Semua rekaman temp_captures/ sudah dihapus bersih.")

    def open_calibration(self) -> None:
        if self._calibrating:
            return
        self._calibrating = True
        was_running = self.bot.is_running
        if was_running:
            self.bot.stop()

        def _done(x1: int, y1: int, x2: int, y2: int) -> None:
            self._calibrating = False
            roblox = find_roblox_client_rect()
            if roblox is not None:
                rx, ry, rw, rh = roblox
                if x1 >= rx - 10 and x2 <= rx + rw + 10 and y1 >= ry - 10 and y2 <= ry + rh + 10:
                    # Save relative to Roblox client window so moving window still works!
                    self.config.roi.use_relative = True
                    self.config.roi.rel_x1 = max(0.0, min(1.0, (x1 - rx) / rw))
                    self.config.roi.rel_y1 = max(0.0, min(1.0, (y1 - ry) / rh))
                    self.config.roi.rel_x2 = max(0.0, min(1.0, (x2 - rx) / rw))
                    self.config.roi.rel_y2 = max(0.0, min(1.0, (y2 - ry) / rh))
                else:
                    self._save_abs_roi(x1, y1, x2, y2)
            else:
                self._save_abs_roi(x1, y1, x2, y2)
            self.config.save()
            self.roi_var.set(self._roi_summary())
            self.msg_var.set("Kalibrasi area bar berhasil disimpan!")

        overlay = RoiCalibrationOverlay(self.root, _done)
        overlay.win.bind("<Destroy>", lambda _e: setattr(self, "_calibrating", False))

    def _save_abs_roi(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.config.roi.use_relative = False
        self.config.roi.abs_left = x1
        self.config.roi.abs_top = y1
        self.config.roi.abs_width = x2 - x1
        self.config.roi.abs_height = y2 - y1

    # ------------------------------------------------------------------
    # Periodic UI & global hotkey refresh (30 Hz)
    # ------------------------------------------------------------------
    def _schedule_tick(self) -> None:
        self._poll_hotkeys()
        self._refresh_ui()
        self.root.after(33, self._schedule_tick)

    def _poll_hotkeys(self) -> None:
        for vk in self.hotkeys.poll():
            if vk == VK_ESCAPE:
                if self.bot.is_running:
                    self.bot.stop()
                if self.recorder.is_recording:
                    self.recorder.stop()
            elif vk == VK_F1:
                self.toggle_auto()
            elif vk == VK_F2:
                self.open_calibration()
            elif vk == VK_F3:
                self.toggle_preview()
            elif vk == VK_F4:
                self.toggle_record()

    def _refresh_ui(self) -> None:
        tel = self.bot.get_telemetry()

        # Badge color by state
        badge_colors = {
            BotState.STOPPED: (BG_INPUT, FG_MUTED),
            BotState.PREVIEW: (ACCENT_BLUE, "#ffffff"),
            BotState.CASTING: (ACCENT_AMBER, "#140d00"),
            BotState.WAITING: (ACCENT_AMBER, "#140d00"),
            BotState.REELING: (ACCENT_GREEN, "#05130a"),
            BotState.RECAST_DELAY: ("#8b5cf6", "#ffffff"),
        }
        bg, fg = badge_colors.get(tel.state, (BG_INPUT, FG_MUTED))
        self.badge_var.set(tel.state.value)
        self.badge_lbl.configure(bg=bg, fg=fg)

        if self.bot.is_running and self.bot.mode == "auto":
            self.start_btn.configure(text="Stop (F1)", bg=ACCENT_RED, fg="#ffffff")
        else:
            self.start_btn.configure(text="Start (F1)", bg=ACCENT_GREEN, fg="#05130a")

        if self.bot.is_running and self.bot.mode == "preview":
            self.preview_btn.configure(text="Stop Preview (F3)", bg="#475569")
        else:
            self.preview_btn.configure(text="Test Deteksi (F3)", bg=ACCENT_BLUE)

        rb_txt = "OK" if tel.roblox_found else "Not Found"
        limit = int(self.config.max_catches)
        catch_txt = f"{tel.catches}/{limit}" if limit > 0 else f"{tel.catches}"
        self.stats_var.set(f"FPS: {tel.fps:4.0f} | Mancing: {catch_txt} | Roblox: {rb_txt}")
        self.click_var.set("LMB: HOLD" if tel.holding_mouse else "LMB: UP")
        self.click_lbl.configure(fg=ACCENT_GREEN if tel.holding_mouse else FG_MUTED)
        self.msg_var.set(tel.message)

        # Draw live mini-bar visualizer
        c = self.bar_canvas
        c.delete("all")
        cw = max(100, c.winfo_width())
        ch = max(20, c.winfo_height())

        # Track outline
        c.create_rectangle(4, 6, cw - 4, ch - 6, outline="#475569", fill="#0f131a")

        det = tel.detection
        if tel.state != BotState.STOPPED:
            show_bar = det.bar_detected and (det.fish_detected or tel.state == BotState.REELING)
            if show_bar and det.bar_left is not None and det.bar_right is not None:
                x1 = 4 + det.bar_left * (cw - 8)
                x2 = 4 + det.bar_right * (cw - 8)
                c.create_rectangle(x1, 7, x2, ch - 7, fill="#f1f5f9", outline="#ffffff")

            if det.fish_detected and det.fish_x is not None:
                fx = 4 + det.fish_x * (cw - 8)
                c.create_rectangle(fx - 2.5, 2, fx + 2.5, ch - 2, fill="#38bdf8", outline="#0284c7")

            if det.excl_x is not None:
                ex = 4 + det.excl_x * (cw - 8)
                c.create_oval(ex - 5, 2, ex + 5, 12, fill="#fbbf24", outline="#78350f")
                c.create_line(ex, 12, ex, ch - 4, fill="#fbbf24", width=2)

        # Update recorder UI status
        is_rec, r_name, r_frames, r_mb = self.recorder.get_stats()
        if is_rec:
            self.rec_btn.configure(text="Stop Rec (F4)", bg=ACCENT_RED)
            self.rec_info_var.set(f"REC [{r_name}]: {r_frames} frames | Temp: {r_mb:.1f} MB")
        else:
            self.rec_btn.configure(text="Rekam (F4)", bg="#d97706")
            self.rec_info_var.set(f"Temp storage: {r_mb:.1f} MB (ROI-only, aman dihapus)")

    def _on_close(self) -> None:
        self.recorder.stop()
        self.bot.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
