# Auto-FISCH `[BETA]`

Lightweight, real-time Python fishing automation for **Roblox Fisch** on Windows.  
Built with pure **NumPy + MSS + Win32 API + Tkinter** — no OpenCV, no PyTorch, no heavy `.exe` packers, and **zero background disk recording**.

## Features

- **Ultra-Lightweight (~20 MB dependencies):** Only `mss` and `numpy`; GUI (`tkinter`) and input/hotkeys (`ctypes` Win32 `SendInput`) use Python's standard library.
- **High-FPS Real-Time Tracking (~1 ms/frame):** Physics-aware **PD Controller** with adaptive deadband & edge-snap keeps the player bar smoothly locked onto the fish indicator.
- **Dedicated Calibrated Rod Profiles:**
  - `Normal (Bar Putih)` — all standard white-bar rods (auto-adapts to any bar length)
  - `Astraeus Serenade (Default / Mastery)` — yellow-violet border tracking + glowing fish orb
  - `Halibut Harpoon (All Skins + CRIT !)` — Default (Blue), Pufferfish (Gold), Flak Krakenling & Mastery (Green) + **Auto-CRIT `(!)`** with falling-arrow hold memory
  - `Olympian Godbreaker (Default / Angel's)` — Default & Angel's Minigame
  - `Masterline (Default / Lucis Seraphim)` — Default (Pastel Cream-Cyan) & Sanctuarium Lucis Seraphim
  - `Blade Of Glorp (Default / Mastery)` — lime-chartreuse bar + dark-olive pill tracking (immune to neon laser slashes)
  - `Lullaby (Metronome / Compositions)` — polar 180° clock-dial target-box & sweeping needle auto-clicker (supports all Compositions)
  - `Universal / Auto` — general fallback for other skinned rods
- **Flexible Automation Controls:**
  - Speed presets (`Turbo`, `Fast`, `Medium`, `Slow`, `Custom`)
  - Target catch counter (`0 = unlimited` or auto-stop after `N` catches)
  - Optional **Anti-Perfect Catch** toggle (geometry-aware gentle slip outside the bar once per catch)
  - Optional **Auto-Shake** (`Off` for 100% lure rods, `UI Navigation (\ + Enter)`, or `Auto-Click (Beta / Testing)`)
  - Built-in **Auto-Roblox** relative ROI + interactive **`F2` Calibration Overlay** (works across 720p/1080p/1440p/4K, windowed & fullscreen, DPI-aware)
  - Temporary ROI-only sample recorder (`F4`) + 1-click **Hapus Temp** for calibrating new rod profiles

## Requirements

- **OS:** Windows 10 / 11
- **Python:** 3.10 or newer *(automatically installed via `winget` by `setup.bat` if not found)*

## Quick Start

1. Download ZIP (`Code -> Download ZIP`) or clone this repository:
   ```bash
   git clone https://github.com/Hafizhvito/Auto-Fishing-Beta.git
   cd Auto-Fishing-Beta
   ```
2. Double-click **`setup.bat`** once — automatically installs Python 3.12 (if missing), creates `.venv`, and installs `mss` + `numpy`.
3. Open Roblox Fisch, equip your rod, and double-click **`run.bat`**.
4. Select your **Profil Rod** and **Kecepatan**, then press **`F1`** to Start/Stop!

*(Optional CLI mode: `.venv\Scripts\python.exe main.py --cli`)*

## Hotkeys

| Key | Action |
|---|---|
| `F1` | Start / Stop full fishing automation |
| `F2` | Interactive drag-box calibration over the track bar |
| `F3` | Live detection preview (monitor only, no mouse clicks) |
| `F4` | Start / Stop temporary ROI sample recording (for new rod calibration) |
| `ESC` | Emergency Stop (immediately stops bot/recorder and releases LMB) |

## Disclaimer

This project is shared as open-source for educational and personal automation experimentation. Use responsibly and at your own risk in accordance with platform and game terms of service.
