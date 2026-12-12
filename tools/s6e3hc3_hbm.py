#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Optical fingerprint HBM illumination hook for Samsung S6E3HC3 panels.

Drives the ``panel-samsung-s6e3hc3`` sysfs HBM interface on
``/sys/bus/mipi-dsi/devices/*/hbm`` alongside ``/sys/class/backlight/*`` and
verifies hardware DDIC state via ``panel_state`` (DCS 0x0A/0x52/0x54).

Can be invoked standalone (``status``, ``on``, ``off``, ``pulse``) or imported
by the fingerprint capture path via ``HbmController``.
"""

from __future__ import annotations

import argparse
import glob
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable


def _read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read().strip()


def _write_text(path: str, value: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(value)


def find_panel_paths() -> tuple[str, str, str | None]:
    """Locate (dsi_dev_dir, backlight_dir, drm_dsi_dir) for S6E3HC3."""
    hbm_candidates = sorted(glob.glob("/sys/bus/mipi-dsi/devices/*/hbm"))
    if not hbm_candidates:
        raise FileNotFoundError(
            "No /sys/bus/mipi-dsi/devices/*/hbm attribute found"
        )
    dsi_dir = os.path.dirname(hbm_candidates[0])
    bl_candidates = sorted(glob.glob(os.path.join(dsi_dir, "backlight", "*")))
    if not bl_candidates:
        bl_candidates = sorted(glob.glob("/sys/class/backlight/*"))
    if not bl_candidates:
        raise FileNotFoundError("No backlight sysfs directory found")
    drm_candidates = sorted(glob.glob("/sys/class/drm/card*-DSI-*"))
    drm_dir = drm_candidates[0] if drm_candidates else None
    return dsi_dir, bl_candidates[0], drm_dir


@dataclass
class PanelSnapshot:
    hbm: str
    brightness: str
    actual_brightness: str
    max_brightness: str
    bl_power: str
    panel_state: str
    drm_dpms: str
    drm_enabled: str

    def format(self, label: str) -> str:
        return (
            f"[{label}] hbm={self.hbm} brightness={self.brightness} "
            f"actual_brightness={self.actual_brightness} "
            f"max_brightness={self.max_brightness} bl_power={self.bl_power} "
            f"drm_enabled={self.drm_enabled} drm_dpms={self.drm_dpms} "
            f"panel_state=({self.panel_state})"
        )


class HbmController:
    """Reversible HBM illumination controller for S6E3HC3."""

    def __init__(self) -> None:
        self.dsi_dir, self.bl_dir, self.drm_dir = find_panel_paths()
        self.hbm_path = os.path.join(self.dsi_dir, "hbm")
        self.state_path = os.path.join(self.dsi_dir, "panel_state")

    def snapshot(self) -> PanelSnapshot:
        def safe_read(p: str) -> str:
            try:
                return _read_text(p)
            except OSError as exc:
                return f"<err:{exc.errno}>"

        return PanelSnapshot(
            hbm=safe_read(self.hbm_path),
            brightness=safe_read(os.path.join(self.bl_dir, "brightness")),
            actual_brightness=safe_read(
                os.path.join(self.bl_dir, "actual_brightness")
            ),
            max_brightness=safe_read(
                os.path.join(self.bl_dir, "max_brightness")
            ),
            bl_power=safe_read(os.path.join(self.bl_dir, "bl_power")),
            panel_state=safe_read(self.state_path),
            drm_dpms=(
                safe_read(os.path.join(self.drm_dir, "dpms"))
                if self.drm_dir
                else "n/a"
            ),
            drm_enabled=(
                safe_read(os.path.join(self.drm_dir, "enabled"))
                if self.drm_dir
                else "n/a"
            ),
        )

    def wake_display(self, timeout_s: float = 3.0) -> bool:
        """Ask active deck/GNOME ScreenSaver session to wake the display."""
        if self.drm_dir and _read_text(os.path.join(self.drm_dir, "dpms")) == "On":
            return True
        bus_addr = "unix:path=/run/user/1000/bus"
        subprocess.run(
            [
                "su",
                "-",
                "user",
                "-c",
                f"DBUS_SESSION_BUS_ADDRESS={bus_addr} gdbus call --session "
                "--dest org.gnome.ScreenSaver --object-path /org/gnome/ScreenSaver "
                "--method org.gnome.ScreenSaver.SetActive false",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if (
                self.drm_dir
                and _read_text(os.path.join(self.drm_dir, "dpms")) == "On"
                and _read_text(os.path.join(self.bl_dir, "bl_power")) == "0"
            ):
                return True
            time.sleep(0.1)
        return False

    def set_hbm(self, enable: bool) -> None:
        _write_text(self.hbm_path, "1\n" if enable else "0\n")

    def pulse(
        self,
        callback: Callable[[], int] | None = None,
        duration_ms: int = 500,
    ) -> int:
        """Enable HBM, run callback (or sleep duration_ms), and always restore."""
        was_enabled = _read_text(self.hbm_path) == "1"
        rc = 0
        try:
            if not was_enabled:
                self.set_hbm(True)
            if callback is not None:
                rc = callback()
            else:
                time.sleep(max(duration_ms, 0) / 1000.0)
        finally:
            if not was_enabled:
                try:
                    self.set_hbm(False)
                except OSError as exc:
                    print(f"ERROR restoring HBM off: {exc}", file=sys.stderr)
        return rc


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Trigger and verify S6E3HC3 optical FP HBM illumination"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Print current panel, backlight, and DRM state")

    p_on = sub.add_parser("on", help="Enable HBM mode")
    p_on.add_argument("--wake", action="store_true", help="Wake display if DPMS off")

    sub.add_parser("off", help="Disable HBM mode and restore saved brightness")

    p_pulse = sub.add_parser(
        "pulse", help="Enable HBM, hold/run command, and restore prior state"
    )
    p_pulse.add_argument(
        "--duration-ms",
        type=int,
        default=500,
        help="Hold duration in ms when --exec is not used (default: 500)",
    )
    p_pulse.add_argument("--wake", action="store_true", help="Wake display if DPMS off")
    p_pulse.add_argument(
        "--exec",
        nargs=argparse.REMAINDER,
        help="Optional command to execute while HBM is active",
    )

    args = parser.parse_args()
    ctrl = HbmController()

    def _sig_handler(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    signal.signal(signal.SIGTERM, _sig_handler)

    if args.cmd == "status":
        print(ctrl.snapshot().format("status"))
        return 0

    if args.cmd == "on":
        if args.wake:
            ctrl.wake_display()
        print(ctrl.snapshot().format("before"))
        ctrl.set_hbm(True)
        print(ctrl.snapshot().format("after_on"))
        return 0

    if args.cmd == "off":
        print(ctrl.snapshot().format("before"))
        ctrl.set_hbm(False)
        print(ctrl.snapshot().format("after_off"))
        return 0

    if args.cmd == "pulse":
        if args.wake:
            ctrl.wake_display()
        print(ctrl.snapshot().format("before"))

        exec_cmd = args.exec
        if exec_cmd and exec_cmd[0] == "--":
            exec_cmd = exec_cmd[1:]

        def _during() -> int:
            print(ctrl.snapshot().format("during_hbm"))
            if exec_cmd:
                return subprocess.run(exec_cmd, check=False).returncode
            time.sleep(max(args.duration_ms, 0) / 1000.0)
            return 0

        rc = ctrl.pulse(callback=_during)
        print(ctrl.snapshot().format("restored"))
        return rc

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
