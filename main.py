"""Auto-FISCH entry point."""

from __future__ import annotations

import argparse
import time

from autofisch.config import AppConfig
from autofisch.state_machine import FishingBot
from autofisch.win32_utils import (
    VK_ESCAPE,
    VK_F1,
    HotkeyPoller,
    enable_dpi_awareness,
)


def run_cli() -> None:
    enable_dpi_awareness()
    cfg = AppConfig.load()
    bot = FishingBot(cfg)
    hotkeys = HotkeyPoller((VK_F1, VK_ESCAPE))
    print("Auto-FISCH (CLI mode) — Tekan F1 untuk Start/Stop, ESC untuk keluar.")
    try:
        while True:
            for vk in hotkeys.poll():
                if vk == VK_ESCAPE:
                    bot.stop()
                    print("\nKeluar.")
                    return
                if vk == VK_F1:
                    if bot.is_running:
                        bot.stop()
                        print("\n[STOPPED]")
                    else:
                        bot.start(preview_only=False)
                        print("\n[STARTED]")
            tel = bot.get_telemetry()
            if bot.is_running:
                print(
                    f"\r[{tel.state.value:12s}] FPS:{tel.fps:4.0f} | "
                    f"Catches:{tel.catches:3d} | Fish:{tel.detection.fish_x} | "
                    f"Bar:{tel.detection.bar_center} | LMB:{'HOLD' if tel.holding_mouse else 'UP  '}   ",
                    end="",
                    flush=True,
                )
            time.sleep(0.05)
    except KeyboardInterrupt:
        bot.stop()
        print("\nDihentikan.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Auto-FISCH lightweight automation")
    parser.add_argument("--cli", action="store_true", help="Jalankan tanpa GUI (CLI mode)")
    args = parser.parse_args()

    if args.cli:
        run_cli()
    else:
        from autofisch.gui import AutoFischApp

        app = AutoFischApp()
        app.run()


if __name__ == "__main__":
    main()
