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
    "turbo": ("Turbo (Ultra Cepat)", (0.28, 0.68, 3.6, 0.08, 0.35)),
    "fast": ("Fast (Ngebut / Lure 100%)", (0.32, 0.75, 4.2, 0.08, 0.38)),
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
    "lullaby": "Lullaby (Metronome / Compositions)",
    "universal_skin": "Universal / Auto",
}
DETECTOR_LABEL_TO_KEY = {v: k for k, v in DETECTOR_LABELS.items()}

DETECTOR_NOTES = {
    "astraeus_serenade": "Note: Default, mastery/non-mastery skin (skin lain mungkin beda bar).",
    "halibut_harpoon": "Note: Support Default (Biru), Pufferfish (Emas), Krakenling & Mastery (Hijau).",
    "olympian_godbreaker": "Note: Support Default (Bar Putih) & Angel's Minigame (Silver-Putih).",
    "masterline": "Note: Support Default (Pastel Cream-Cyan) & Sanctuarium Lucis Seraphim (Emas).",
    "blade_of_glorp": "Note: Support Default & Mastery (bar lime-hijau, kebal efek slash laser).",
    "lullaby": "Note: Auto-klik jarum jam saat masuk zona target (Resistant, Quickening Symphony, & Composition lain).",
}


class TutorialDialog:
    """Polished 4-slide dark-theme onboarding guide with interactive spotlight."""

    SLIDES = [
        {
            "accent": ACCENT_BLUE,
            "badge": "LANGKAH 1",
            "title": "Persiapan Roblox Fisch",
            "bullets": [
                ("Buka Roblox Fisch", "Gunakan mode Windowed / Borderless dan jangan di-minimize."),
                ("Siapkan Karakter", "Pegang rod yang ingin dipakai lalu arahkan menghadap air."),
                ("Rod Lure < 100%", "Aktifkan 'UI Navigation Toggle' di Esc → Settings Roblox jika pakai Auto-Shake."),
            ],
            "tip": "Taruh panel Auto-FISCH di pojok layar agar tidak menutupi track bar.",
            "spot": "Sorotan aktif: status koneksi Roblox di panel atas",
        },
        {
            "accent": ACCENT_AMBER,
            "badge": "LANGKAH 2",
            "title": "Pilih Profil Rod & Kecepatan",
            "bullets": [
                ("Profil Rod", "Pilih sesuai rod kamu (Normal Bar Putih, Halibut, Masterline, Olympian, Astraeus, Blade Of Glorp, atau Universal)."),
                ("Kecepatan & Shake", "Pakai Fast / Turbo + Shake Off untuk Lure 100%, atau UI Navigation (\\ + Enter) untuk Lure < 100%."),
                ("Fitur Tambahan", "Centang Anti-Perfect atau Halibut Auto-CRIT (!) sesuai kebutuhan."),
            ],
            "tip": "Semua perubahan setting otomatis tersimpan ke config.json.",
            "spot": "Sorotan aktif: kartu Settings di panel utama",
        },
        {
            "accent": ACCENT_GREEN,
            "badge": "LANGKAH 3",
            "title": "Tes Deteksi (F3) & Kalibrasi (F2)",
            "bullets": [
                ("Area Bar Otomatis", "Auto-Roblox langsung mengenali posisi track bar tanpa perlu atur manual."),
                ("Tes Deteksi (F3)", "Tekan F3 lalu mancing manual 1x — pastikan mini-bar di atas GUI ikut bergerak akurat."),
                ("Kalibrasi Manual (F2)", "Jika meleset (beda resolusi/scaling), tekan F2 lalu drag kotak menutupi track bar."),
            ],
            "tip": "Klik 'Reset Area' kapan saja untuk kembali ke deteksi otomatis.",
            "spot": "Sorotan aktif: Mini-Bar, Test Deteksi (F3) & Kalibrasi (F2)",
        },
        {
            "accent": ACCENT_GREEN,
            "badge": "LANGKAH 4",
            "title": "Mulai Auto-Fishing (F1) & Stop (ESC)",
            "bullets": [
                ("Start / Stop (F1)", "Tekan F1 untuk mulai otomatis. Jangan letakkan kursor menimpa jendela Auto-FISCH."),
                ("Emergency Stop (ESC)", "Tekan ESC kapan saja untuk langsung berhenti & melepas klik mouse."),
                ("Rekam Rod Baru (F4)", "Opsional untuk kalibrasi rod baru; klik 'Hapus Temp' agar storage tetap ringan."),
            ],
            "tip": "Buka panduan ini lagi kapan saja lewat tombol '?' di pojok kanan atas.",
            "spot": "Sorotan aktif: Start (F1), Rekam (F4) & tombol '?'",
        },
    ]

    def __init__(self, parent: tk.Tk, on_done, on_slide_change=None) -> None:
        self._parent = parent
        self._on_done = on_done
        self._on_slide_change = on_slide_change
        self._idx = 0
        self._closed = False

        self.win = tk.Toplevel(parent)
        self.win.title("Panduan Cepat — Auto-FISCH")
        self.win.configure(bg=BG_MAIN)
        self.win.resizable(False, False)
        self.win.attributes("-topmost", True)
        self.win.transient(parent)
        self.win.protocol("WM_DELETE_WINDOW", self._finish)

        self._build_ui()
        self._render_slide()

        # Dock cleanly side-by-side level with Auto-FISCH's top edge
        self.win.update_idletasks()
        parent.update_idletasks()
        pw = parent.winfo_width() or parent.winfo_reqwidth() or 360
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        ww = self.win.winfo_reqwidth()
        wh = self.win.winfo_reqheight()
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()

        gap = 14
        if px + pw + gap + ww <= sw - 16:
            x = px + pw + gap
        elif px - gap - ww >= 16:
            x = px - gap - ww
        else:
            x = max(16, min(sw - ww - 16, px + (pw - ww) // 2))
        y = max(20, min(sh - wh - 40, py))
        self.win.geometry(f"+{x}+{y}")

        self.win.bind("<Escape>", lambda _e: self._finish())
        self.win.bind("<Right>", lambda _e: self._next())
        self.win.bind("<Return>", lambda _e: self._next())
        self.win.bind("<Left>", lambda _e: self._prev())
        self.win.grab_set()
        self.win.focus_force()

    def _build_ui(self) -> None:
        # Top Header
        hdr = tk.Frame(self.win, bg=BG_MAIN)
        hdr.pack(fill=tk.X, padx=18, pady=(14, 10))

        title_col = tk.Frame(hdr, bg=BG_MAIN)
        title_col.pack(side=tk.LEFT)
        tk.Label(
            title_col,
            text="Panduan Cepat Auto-FISCH",
            bg=BG_MAIN,
            fg=FG_TEXT,
            font=("Segoe UI", 12, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text="Ikuti 4 langkah singkat untuk mulai memancing otomatis",
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(anchor="w")

        self.step_var = tk.StringVar(value="1 / 4")
        self.step_lbl = tk.Label(
            hdr,
            textvariable=self.step_var,
            bg=BG_INPUT,
            fg=ACCENT_BLUE,
            font=("Consolas", 9, "bold"),
            padx=9,
            pady=3,
        )
        self.step_lbl.pack(side=tk.RIGHT, anchor="n", pady=2)

        # Hairline divider
        tk.Frame(self.win, bg="#263042", height=1).pack(fill=tk.X, padx=18)

        # Main Card
        card = tk.Frame(
            self.win,
            bg=BG_CARD,
            padx=16,
            pady=14,
            highlightthickness=1,
            highlightbackground="#283244",
        )
        card.pack(fill=tk.X, padx=18, pady=(12, 8))

        # Vector Mini-Illustration Canvas
        self.canvas = tk.Canvas(
            card,
            width=372,
            height=94,
            bg="#0b0f17",
            highlightthickness=1,
            highlightbackground="#2b3548",
        )
        self.canvas.pack(fill=tk.X, pady=(0, 12))

        # Slide badge + title row
        t_row = tk.Frame(card, bg=BG_CARD)
        t_row.pack(fill=tk.X, pady=(0, 10))

        self.badge_var = tk.StringVar()
        self.badge_pill = tk.Label(
            t_row,
            textvariable=self.badge_var,
            bg=ACCENT_BLUE,
            fg="#05130a",
            font=("Segoe UI", 7, "bold"),
            padx=6,
            pady=1,
        )
        self.badge_pill.pack(side=tk.LEFT, padx=(0, 8))

        self.title_var = tk.StringVar()
        tk.Label(
            t_row,
            textvariable=self.title_var,
            bg=BG_CARD,
            fg=FG_TEXT,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X)

        # Fixed-height structured bullet list (zero layout jump between slides!)
        self.bullets_box = tk.Frame(card, bg=BG_CARD, width=372, height=196)
        self.bullets_box.pack(fill=tk.X)
        self.bullets_box.pack_propagate(False)

        # Modern Callout Tip Box (colored 3px left accent strip)
        tip_outer = tk.Frame(
            card, bg=BG_INPUT, highlightthickness=1, highlightbackground="#2e3a4e"
        )
        tip_outer.pack(fill=tk.X, pady=(8, 0))

        self.tip_accent = tk.Frame(tip_outer, bg=ACCENT_BLUE, width=4)
        self.tip_accent.pack(side=tk.LEFT, fill=tk.Y)

        tip_inner = tk.Frame(tip_outer, bg=BG_INPUT, padx=10, pady=7, height=44)
        tip_inner.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tip_inner.pack_propagate(False)

        self.tip_var = tk.StringVar()
        tk.Label(
            tip_inner,
            textvariable=self.tip_var,
            bg=BG_INPUT,
            fg="#cbd5e1",
            font=("Segoe UI", 8),
            justify=tk.LEFT,
            anchor="w",
            wraplength=336,
        ).pack(fill=tk.BOTH, expand=True)

        # Spotlight indicator + segmented progress bar
        meta_row = tk.Frame(self.win, bg=BG_MAIN)
        meta_row.pack(fill=tk.X, padx=18, pady=(2, 8))

        self.spot_var = tk.StringVar()
        self.spot_lbl = tk.Label(
            meta_row,
            textvariable=self.spot_var,
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=("Segoe UI", 8, "italic"),
            anchor="w",
        )
        self.spot_lbl.pack(side=tk.LEFT)

        self.dots_frame = tk.Frame(meta_row, bg=BG_MAIN)
        self.dots_frame.pack(side=tk.RIGHT)
        self._dot_bars: list[tk.Frame] = []
        for _ in self.SLIDES:
            bar = tk.Frame(self.dots_frame, bg="#334155", width=16, height=4)
            bar.pack(side=tk.LEFT, padx=2)
            self._dot_bars.append(bar)

        # Hairline divider above footer
        tk.Frame(self.win, bg="#263042", height=1).pack(fill=tk.X, padx=18)

        # Footer buttons
        foot = tk.Frame(self.win, bg=BG_MAIN)
        foot.pack(fill=tk.X, padx=18, pady=(10, 14))

        tk.Button(
            foot,
            text="Lewati (Skip)",
            command=self._finish,
            bg=BG_MAIN,
            fg=FG_MUTED,
            activebackground=BG_INPUT,
            activeforeground=FG_TEXT,
            font=("Segoe UI", 9),
            relief=tk.FLAT,
            padx=8,
            pady=5,
            cursor="hand2",
        ).pack(side=tk.LEFT)

        self.next_btn = tk.Button(
            foot,
            text="Lanjut →",
            command=self._next,
            bg=ACCENT_BLUE,
            fg="#ffffff",
            activebackground="#2563eb",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=16,
            pady=5,
            cursor="hand2",
        )
        self.next_btn.pack(side=tk.RIGHT)

        self.prev_btn = tk.Button(
            foot,
            text="← Kembali",
            command=self._prev,
            bg=BG_INPUT,
            fg=FG_TEXT,
            activebackground="#334155",
            font=("Segoe UI", 9),
            relief=tk.FLAT,
            padx=12,
            pady=5,
            cursor="hand2",
        )
        self.prev_btn.pack(side=tk.RIGHT, padx=(0, 8))

    def _draw_illustration(self, idx: int) -> None:
        c = self.canvas
        c.delete("all")
        if idx == 0:
            # Slide 1: Clean Roblox viewport + water + docked Auto-FISCH panel
            c.create_rectangle(16, 12, 238, 82, fill="#0f172a", outline="#3b82f6", width=2)
            c.create_rectangle(16, 12, 238, 28, fill="#1e293b", outline="")
            c.create_oval(24, 17, 30, 23, fill="#ef4444", outline="")
            c.create_oval(34, 17, 40, 23, fill="#f59e0b", outline="")
            c.create_oval(44, 17, 50, 23, fill="#22c55e", outline="")
            c.create_text(60, 20, text="Roblox — Fisch", fill=FG_TEXT, font=("Segoe UI", 7, "bold"), anchor="w")
            c.create_rectangle(24, 56, 230, 76, fill="#0c2d48", outline="")
            c.create_line(98, 36, 152, 62, fill="#e2e8f0", width=2)
            c.create_oval(148, 59, 156, 67, fill="#ef4444", outline="#ffffff", width=1)
            c.create_line(136, 70, 168, 70, fill="#38bdf8", width=1)
            # Side Auto-FISCH card
            c.create_rectangle(254, 14, 356, 80, fill=BG_CARD, outline=ACCENT_GREEN, width=2)
            c.create_text(305, 34, text="Auto-FISCH", fill=FG_TEXT, font=("Segoe UI", 8, "bold"))
            c.create_rectangle(272, 48, 338, 68, fill="#14532d", outline=ACCENT_GREEN, width=1)
            c.create_text(305, 58, text="✓ Roblox OK", fill="#86efac", font=("Segoe UI", 7, "bold"))
        elif idx == 1:
            # Slide 2: Clean 2x2 setting chips
            pills = [
                (16, 14, 182, 44, "Profil Rod", "Normal / Halibut / Glorp", ACCENT_BLUE),
                (192, 14, 356, 44, "Kecepatan", "Fast / Turbo / Medium", ACCENT_GREEN),
                (16, 52, 198, 82, "Auto-Shake", "Off / UI Nav (\\ + Enter)", ACCENT_AMBER),
                (208, 52, 356, 82, "Opsi Ekstra", "Anti-Perfect / CRIT (!)", "#a855f7"),
            ]
            for x1, y1, x2, y2, head, sub, col in pills:
                c.create_rectangle(x1, y1, x2, y2, fill=BG_INPUT, outline=col, width=1)
                c.create_rectangle(x1, y1, x1 + 4, y2, fill=col, outline="")
                c.create_text(x1 + 12, y1 + 10, text=head, fill=col, font=("Segoe UI", 7, "bold"), anchor="w")
                c.create_text(x1 + 12, y1 + 22, text=sub, fill=FG_TEXT, font=("Segoe UI", 7), anchor="w")
        elif idx == 2:
            # Slide 3: Track bar ROI + dashed F2 drag-box + red fish indicator
            c.create_text(24, 15, text="F2: Drag Area Track Bar", fill=ACCENT_GREEN, font=("Segoe UI", 8, "bold"), anchor="w")
            c.create_text(348, 15, text="F3: Preview Live", fill=ACCENT_BLUE, font=("Segoe UI", 8, "bold"), anchor="e")
            c.create_rectangle(24, 28, 348, 68, fill="#090c12", outline=ACCENT_GREEN, width=2, dash=(6, 3))
            c.create_rectangle(34, 38, 338, 58, fill="#111622", outline="#334155", width=1)
            c.create_rectangle(124, 40, 238, 56, fill="#e2e8f0", outline="#ffffff", width=1)
            c.create_line(194, 32, 194, 64, fill=ACCENT_RED, width=3)
            c.create_text(186, 81, text="Pastikan bar putih & garis merah ikan bergerak sinkron", fill=FG_MUTED, font=("Segoe UI", 7))
        else:
            # Slide 4: Crisp balanced 4 hotkey keycaps
            keys = [
                (18, "F1", "Start / Stop", ACCENT_GREEN),
                (106, "F2", "Kalibrasi", ACCENT_BLUE),
                (194, "F3", "Test Deteksi", ACCENT_BLUE),
                (282, "ESC", "Stop Darurat", ACCENT_RED),
            ]
            for x, key, lbl, col in keys:
                c.create_rectangle(x + 2, 18, x + 74, 56, fill="#06080d", outline="")
                c.create_rectangle(x, 15, x + 72, 53, fill=BG_INPUT, outline=col, width=2)
                c.create_text(x + 36, 34, text=key, fill=col, font=("Consolas", 11, "bold"))
                c.create_text(x + 36, 72, text=lbl, fill=FG_TEXT, font=("Segoe UI", 8))

    def _render_slide(self) -> None:
        slide = self.SLIDES[self._idx]
        total = len(self.SLIDES)
        accent = slide["accent"]

        self.step_var.set(f"{self._idx + 1} / {total}")
        self.step_lbl.configure(fg=accent)
        self.badge_var.set(slide["badge"])
        self.badge_pill.configure(bg=accent)
        self.title_var.set(slide["title"])
        self.tip_var.set(f"Tips: {slide['tip']}")
        self.tip_accent.configure(bg=accent)
        self.spot_var.set(slide["spot"])
        self._draw_illustration(self._idx)

        # Rebuild structured 2-column hanging-indent bullet rows
        for child in self.bullets_box.winfo_children():
            child.destroy()

        for num, (lead, desc) in enumerate(slide["bullets"], start=1):
            row = tk.Frame(self.bullets_box, bg=BG_CARD)
            row.pack(fill=tk.X, pady=(0, 8))

            tk.Label(
                row,
                text=str(num),
                bg=BG_INPUT,
                fg=accent,
                font=("Consolas", 8, "bold"),
                width=2,
                pady=1,
            ).pack(side=tk.LEFT, anchor="n", padx=(0, 10), pady=2)

            txt_col = tk.Frame(row, bg=BG_CARD)
            txt_col.pack(side=tk.LEFT, fill=tk.X, expand=True)

            tk.Label(
                txt_col,
                text=lead,
                bg=BG_CARD,
                fg=FG_TEXT,
                font=("Segoe UI", 9, "bold"),
                anchor="w",
            ).pack(fill=tk.X)

            tk.Label(
                txt_col,
                text=desc,
                bg=BG_CARD,
                fg="#b6c2d6",
                font=("Segoe UI", 8),
                justify=tk.LEFT,
                anchor="w",
                wraplength=332,
            ).pack(fill=tk.X, pady=(1, 0))

        for i, bar in enumerate(self._dot_bars):
            if i == self._idx:
                bar.configure(bg=accent, width=26)
            else:
                bar.configure(bg="#334155", width=12)

        if self._idx == 0:
            self.prev_btn.configure(state=tk.DISABLED, fg="#475569")
        else:
            self.prev_btn.configure(state=tk.NORMAL, fg=FG_TEXT)

        if self._idx == total - 1:
            self.next_btn.configure(
                text="Mulai Pakai! ✓",
                bg=ACCENT_GREEN,
                fg="#05130a",
                activebackground="#16a34a",
            )
        else:
            self.next_btn.configure(
                text="Lanjut →",
                bg=ACCENT_BLUE,
                fg="#ffffff",
                activebackground="#2563eb",
            )

        if self._on_slide_change is not None:
            self._on_slide_change(self._idx)

    def _prev(self) -> None:
        if self._idx > 0:
            self._idx -= 1
            self._render_slide()

    def _next(self) -> None:
        if self._idx < len(self.SLIDES) - 1:
            self._idx += 1
            self._render_slide()
        else:
            self._finish()

    def _finish(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass
        self._on_done()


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
        self._tutorial_dialog: Optional[TutorialDialog] = None
        self._hl_targets: list[tuple[tk.Frame, str, str, str]] = []
        self._hl_pulse_on: bool = False
        self._hl_after_id: Optional[str] = None

        self.root = tk.Tk()
        self.root.title("Auto-FISCH")
        self.root.configure(bg=BG_MAIN)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._setup_styles()
        self._build_ui()
        self._schedule_tick()

        if not self.config.tutorial_seen:
            self.root.after(220, self.open_tutorial)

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

        self.help_wrap = tk.Frame(hdr, bg=BG_MAIN, padx=2, pady=2)
        self.help_wrap.pack(side=tk.RIGHT, padx=(4, 0))
        tk.Button(
            self.help_wrap,
            text="?",
            command=self.open_tutorial,
            bg=BG_INPUT,
            fg=FG_TEXT,
            activebackground="#334155",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=7,
            pady=1,
            cursor="hand2",
        ).pack()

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
        vis_card = tk.Frame(
            self.root, bg=BG_CARD, padx=10, pady=8, highlightthickness=2, highlightbackground=BG_MAIN
        )
        vis_card.pack(fill=tk.X, **pad)
        self.vis_card = vis_card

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

        self.start_wrap = tk.Frame(btn_row, bg=BG_MAIN, padx=2, pady=2)
        self.start_wrap.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        self.start_btn = tk.Button(
            self.start_wrap,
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
        self.start_btn.pack(fill=tk.X, expand=True)

        self.preview_wrap = tk.Frame(btn_row, bg=BG_MAIN, padx=2, pady=2)
        self.preview_wrap.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        self.preview_btn = tk.Button(
            self.preview_wrap,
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
        self.preview_btn.pack(fill=tk.X, expand=True)

        self.cal_wrap = tk.Frame(btn_row, bg=BG_MAIN, padx=2, pady=2)
        self.cal_wrap.pack(side=tk.LEFT, padx=(2, 0))
        tk.Button(
            self.cal_wrap,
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
        ).pack()

        # --- Settings Card ---
        cfg_card = tk.Frame(
            self.root, bg=BG_CARD, padx=10, pady=8, highlightthickness=2, highlightbackground=BG_MAIN
        )
        cfg_card.pack(fill=tk.X, **pad)
        self.cfg_card = cfg_card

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
        rec_card = tk.Frame(
            self.root, bg=BG_CARD, padx=10, pady=7, highlightthickness=2, highlightbackground=BG_MAIN
        )
        rec_card.pack(fill=tk.X, padx=12, pady=(2, 6))
        self.rec_card = rec_card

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
                    self.config.post_cast_delay_sec = vals[3]
                    self.config.reel_end_grace_sec = vals[4]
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

    def _clear_tutorial_highlight(self) -> None:
        if self._hl_after_id is not None:
            try:
                self.root.after_cancel(self._hl_after_id)
            except Exception:
                pass
            self._hl_after_id = None
        for widget, kind, _, _ in self._hl_targets:
            try:
                if kind == "border":
                    widget.configure(highlightbackground=BG_MAIN)
                else:
                    widget.configure(bg=BG_MAIN)
            except Exception:
                pass
        self._hl_targets = []

    def _apply_tutorial_highlight(self, slide_idx: int) -> None:
        self._clear_tutorial_highlight()
        # (widget, kind: "border"|"wrap", color_primary, color_pulse)
        if slide_idx == 0:
            # Slide 1: Roblox connection status inside Visualizer Card
            self._hl_targets = [
                (self.vis_card, "border", ACCENT_BLUE, "#93c5fd"),
            ]
        elif slide_idx == 1:
            # Slide 2: Settings Card (Profil Rod, Kecepatan, Auto-Shake, Anti-Perfect)
            self._hl_targets = [
                (self.cfg_card, "border", ACCENT_AMBER, "#fde68a"),
            ]
        elif slide_idx == 2:
            # Slide 3: Live Mini-Bar + Test Deteksi (F3) + Kalibrasi (F2)
            self._hl_targets = [
                (self.vis_card, "border", ACCENT_BLUE, "#93c5fd"),
                (self.preview_wrap, "wrap", ACCENT_BLUE, "#93c5fd"),
                (self.cal_wrap, "wrap", ACCENT_GREEN, "#86efac"),
            ]
        else:
            # Slide 4: Start (F1) + Rekam Sampel (F4) + '?' Panduan button
            self._hl_targets = [
                (self.start_wrap, "wrap", ACCENT_GREEN, "#86efac"),
                (self.rec_card, "border", ACCENT_AMBER, "#fde68a"),
                (self.help_wrap, "wrap", ACCENT_BLUE, "#93c5fd"),
            ]
        self._hl_pulse_on = False
        self._pulse_tutorial_highlight()

    def _pulse_tutorial_highlight(self) -> None:
        if not self._hl_targets:
            return
        self._hl_pulse_on = not self._hl_pulse_on
        for widget, kind, c1, c2 in self._hl_targets:
            col = c2 if self._hl_pulse_on else c1
            try:
                if kind == "border":
                    widget.configure(highlightbackground=col)
                else:
                    widget.configure(bg=col)
            except Exception:
                pass
        self._hl_after_id = self.root.after(420, self._pulse_tutorial_highlight)

    def open_tutorial(self) -> None:
        if self._tutorial_dialog is not None:
            try:
                self._tutorial_dialog.win.lift()
                self._tutorial_dialog.win.focus_force()
                return
            except Exception:
                self._tutorial_dialog = None

        def _on_done() -> None:
            self._clear_tutorial_highlight()
            self._tutorial_dialog = None
            if not self.config.tutorial_seen:
                self.config.tutorial_seen = True
                self.config.save()

        self._tutorial_dialog = TutorialDialog(
            self.root, _on_done, on_slide_change=self._apply_tutorial_highlight
        )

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
            excl_in_bar = (
                det.excl_x is not None
                and show_bar
                and det.bar_left is not None
                and det.bar_right is not None
                and (det.bar_left <= det.excl_x <= det.bar_right)
            )
            if show_bar and det.bar_left is not None and det.bar_right is not None:
                x1 = 4 + det.bar_left * (cw - 8)
                x2 = 4 + det.bar_right * (cw - 8)
                bar_outline = "#4ade80" if excl_in_bar else "#ffffff"
                c.create_rectangle(x1, 7, x2, ch - 7, fill="#f1f5f9", outline=bar_outline, width=2 if excl_in_bar else 1)

            if det.fish_detected and det.fish_x is not None:
                fx = 4 + det.fish_x * (cw - 8)
                c.create_rectangle(fx - 2.5, 2, fx + 2.5, ch - 2, fill="#38bdf8", outline="#0284c7")

            if det.excl_x is not None:
                ex = 4 + det.excl_x * (cw - 8)
                badge_fill = "#22c55e" if excl_in_bar else "#fbbf24"
                badge_out = "#052e16" if excl_in_bar else "#78350f"
                c.create_line(ex, 13, ex, ch - 4, fill=badge_fill, width=2)
                c.create_oval(ex - 6, 1, ex + 6, 13, fill=badge_fill, outline=badge_out, width=1.5)
                c.create_text(ex, 7, text="!", fill="#05080f", font=("Segoe UI", 8, "bold"))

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
