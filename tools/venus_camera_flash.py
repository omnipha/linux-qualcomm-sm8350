#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Safe camera flash/torch inspection and bounded verification for Xiaomi Mi 11 (venus).

Talks to the mainline PM8350C SPMI flash LED sysfs interface exposed by
``leds-qcom-flash`` (e.g. ``/sys/class/leds/white:flash``), enforcing the
hardware current and strobe timeout ceilings from ``sm8350-xiaomi-venus.dts``
and stock ``qcom,flash_led@ee00`` (500 mA torch, 1500 mA flash, 1280 ms timeout).
"""

import argparse
import glob
import json
import os
import signal
import sys
import time
from typing import Any, Dict, List, Optional

# Hardware limits from sm8350-xiaomi-venus.dts / stock pm8350c flash_0/torch_0.
MAX_TORCH_UA = 500_000
MAX_FLASH_UA = 1_500_000
MAX_FLASH_TIMEOUT_US = 1_280_000

FLASH_CURRENT_STEP_UA = 12_500
FLASH_TIMEOUT_STEP_US = 10_000

# Conservative defaults and software pulse limit for automated tests.
DEFAULT_TORCH_UA = 100_000
DEFAULT_TORCH_DURATION_MS = 500
MAX_TORCH_DURATION_MS = 5_000
DEFAULT_FLASH_UA = 300_000
DEFAULT_FLASH_TIMEOUT_US = 100_000

FAULT_BITS = (
    (1 << 0, "over-voltage"),
    (1 << 1, "timeout"),
    (1 << 2, "over-temperature"),
    (1 << 3, "short-circuit"),
    (1 << 4, "over-current"),
    (1 << 5, "indicator"),
    (1 << 6, "under-voltage"),
    (1 << 7, "input-voltage"),
    (1 << 8, "led-over-temperature"),
)


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def _read_int(path: str) -> Optional[int]:
    raw = _read_text(path)
    if raw is None:
        return None
    try:
        return int(raw, 0)
    except ValueError:
        return None


def _write_value(path: str, value: str, dry_run: bool = False) -> None:
    if dry_run:
        return
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"{value}\n")


def decode_flash_fault(fault_val: Optional[int]) -> List[str]:
    """Decode Linux LED_FAULT_* bitmask into human-readable fault names."""
    if not fault_val:
        return []
    names = [label for bit, label in FAULT_BITS if fault_val & bit]
    known_mask = sum(bit for bit, _ in FAULT_BITS)
    unknown = fault_val & ~known_mask
    if unknown:
        names.append(f"unknown({unknown:#x})")
    return names


def discover_flash_leds(sysfs_root: str = "/sys") -> List[str]:
    """Return sorted sysfs directories for flash/torch LED class devices."""
    leds_dir = os.path.join(sysfs_root, "class", "leds")
    if not os.path.isdir(leds_dir):
        return []
    flash_dirs: List[str] = []
    for entry in sorted(os.listdir(leds_dir)):
        path = os.path.join(leds_dir, entry)
        if os.path.exists(os.path.join(path, "flash_strobe")) or ":flash" in entry or ":torch" in entry:
            flash_dirs.append(path)
    return flash_dirs


def select_flash_led(sysfs_root: str = "/sys", led_name: Optional[str] = None) -> str:
    """Resolve the target flash LED sysfs directory or raise RuntimeError."""
    if led_name:
        if os.path.isabs(led_name) and os.path.isdir(led_name):
            return led_name
        candidate = os.path.join(sysfs_root, "class", "leds", led_name)
        if os.path.isdir(candidate):
            return candidate
        raise RuntimeError(f"LED device not found: {led_name}")

    candidates = discover_flash_leds(sysfs_root)
    if not candidates:
        raise RuntimeError(
            f"no flash/torch LED devices found under {os.path.join(sysfs_root, 'class', 'leds')}"
        )
    return candidates[0]


def discover_v4l2_flash_subdevs(sysfs_root: str = "/sys") -> List[Dict[str, str]]:
    """Return V4L2 subdev entries whose name references a flash LED."""
    pattern = os.path.join(sysfs_root, "class", "video4linux", "v4l-subdev*", "name")
    found: List[Dict[str, str]] = []
    for name_path in sorted(glob.glob(pattern)):
        name = _read_text(name_path)
        if name and "flash" in name.lower():
            subdev = os.path.basename(os.path.dirname(name_path))
            found.append({"subdev": subdev, "name": name})
    return found


def read_led_info(led_dir: str, sysfs_root: str = "/sys") -> Dict[str, Any]:
    """Collect sysfs attributes and fault status for one flash/torch LED."""
    fault = _read_int(os.path.join(led_dir, "flash_fault"))
    return {
        "led": os.path.basename(led_dir),
        "path": led_dir,
        "brightness": _read_int(os.path.join(led_dir, "brightness")),
        "max_brightness": _read_int(os.path.join(led_dir, "max_brightness")),
        "flash_brightness": _read_int(os.path.join(led_dir, "flash_brightness")),
        "max_flash_brightness": _read_int(os.path.join(led_dir, "max_flash_brightness")),
        "flash_timeout": _read_int(os.path.join(led_dir, "flash_timeout")),
        "max_flash_timeout": _read_int(os.path.join(led_dir, "max_flash_timeout")),
        "flash_strobe": _read_int(os.path.join(led_dir, "flash_strobe")),
        "flash_fault": fault,
        "flash_fault_names": decode_flash_fault(fault),
        "v4l2_flash_subdevs": discover_v4l2_flash_subdevs(sysfs_root),
    }


def torch_brightness_for_ua(
    microamp: int,
    max_brightness: int,
    max_torch_ua: int = MAX_TORCH_UA,
) -> int:
    """Validate requested torch current (uA) and map it to 1..max_brightness."""
    if microamp <= 0 or microamp > max_torch_ua:
        raise ValueError(f"torch current {microamp} uA out of range [1, {max_torch_ua}]")
    if max_brightness <= 0:
        raise ValueError(f"invalid max_brightness={max_brightness}")
    scaled = round(microamp * max_brightness / max_torch_ua)
    return max(1, min(max_brightness, scaled))


def clamp_flash_params(
    microamp: int,
    timeout_us: int,
    sysfs_max_ua: Optional[int],
    sysfs_max_timeout_us: Optional[int],
) -> tuple[int, int]:
    """Validate and align flash strobe current (uA) and timeout (us) to HW limits."""
    cap_ua = min(MAX_FLASH_UA, sysfs_max_ua) if sysfs_max_ua else MAX_FLASH_UA
    cap_us = min(MAX_FLASH_TIMEOUT_US, sysfs_max_timeout_us) if sysfs_max_timeout_us else MAX_FLASH_TIMEOUT_US

    if microamp < FLASH_CURRENT_STEP_UA or microamp > cap_ua:
        raise ValueError(
            f"flash current {microamp} uA out of range [{FLASH_CURRENT_STEP_UA}, {cap_ua}]"
        )
    if timeout_us < FLASH_TIMEOUT_STEP_US or timeout_us > cap_us:
        raise ValueError(
            f"flash timeout {timeout_us} us out of range [{FLASH_TIMEOUT_STEP_US}, {cap_us}]"
        )

    aligned_ua = (microamp // FLASH_CURRENT_STEP_UA) * FLASH_CURRENT_STEP_UA
    aligned_us = (timeout_us // FLASH_TIMEOUT_STEP_US) * FLASH_TIMEOUT_STEP_US
    return aligned_ua, aligned_us


def turn_off(led_dir: str, dry_run: bool = False) -> None:
    """Best-effort turn off both flash strobe and torch brightness."""
    strobe_path = os.path.join(led_dir, "flash_strobe")
    bright_path = os.path.join(led_dir, "brightness")
    if os.path.exists(strobe_path):
        _write_value(strobe_path, "0", dry_run=dry_run)
    if os.path.exists(bright_path):
        _write_value(bright_path, "0", dry_run=dry_run)


def _with_emergency_off(led_dir: str, dry_run: bool, fn: Any) -> Any:
    """Run ``fn()`` with SIGINT/SIGTERM protection and guaranteed LED turn-off."""
    prev_int = signal.getsignal(signal.SIGINT)
    prev_term = signal.getsignal(signal.SIGTERM)

    def _abort(signum: int, _frame: Any) -> None:
        turn_off(led_dir, dry_run=dry_run)
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGINT, _abort)
    signal.signal(signal.SIGTERM, _abort)
    try:
        return fn()
    finally:
        try:
            turn_off(led_dir, dry_run=dry_run)
        finally:
            signal.signal(signal.SIGINT, prev_int)
            signal.signal(signal.SIGTERM, prev_term)


def run_torch(
    led_dir: str,
    microamp: int = DEFAULT_TORCH_UA,
    duration_ms: int = DEFAULT_TORCH_DURATION_MS,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Enable torch LED at a safe bounded current for ``duration_ms`` then turn off."""
    if duration_ms < 1 or duration_ms > MAX_TORCH_DURATION_MS:
        raise ValueError(
            f"torch duration {duration_ms} ms out of range [1, {MAX_TORCH_DURATION_MS}]"
        )
    max_b = _read_int(os.path.join(led_dir, "max_brightness"))
    if max_b is None:
        raise RuntimeError(f"missing readable max_brightness in {led_dir}")
    target_brightness = torch_brightness_for_ua(microamp, max_b)

    def _execute() -> None:
        _write_value(os.path.join(led_dir, "brightness"), str(target_brightness), dry_run=dry_run)
        if not dry_run:
            time.sleep(duration_ms / 1000.0)

    _with_emergency_off(led_dir, dry_run, _execute)
    fault = _read_int(os.path.join(led_dir, "flash_fault"))
    return {
        "mode": "torch",
        "led": os.path.basename(led_dir),
        "requested_ua": microamp,
        "target_brightness": target_brightness,
        "max_brightness": max_b,
        "duration_ms": duration_ms,
        "dry_run": dry_run,
        "flash_fault": fault,
        "flash_fault_names": decode_flash_fault(fault),
    }


def run_flash(
    led_dir: str,
    microamp: int = DEFAULT_FLASH_UA,
    timeout_us: int = DEFAULT_FLASH_TIMEOUT_US,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Trigger one bounded hardware-timed flash strobe pulse and verify fault status."""
    strobe_path = os.path.join(led_dir, "flash_strobe")
    if not os.path.exists(strobe_path):
        raise RuntimeError(f"LED {led_dir} does not expose flash_strobe (LEDS_CLASS_FLASH missing?)")

    sysfs_max_ua = _read_int(os.path.join(led_dir, "max_flash_brightness"))
    sysfs_max_us = _read_int(os.path.join(led_dir, "max_flash_timeout"))
    aligned_ua, aligned_us = clamp_flash_params(microamp, timeout_us, sysfs_max_ua, sysfs_max_us)

    def _execute() -> None:
        _write_value(os.path.join(led_dir, "flash_brightness"), str(aligned_ua), dry_run=dry_run)
        _write_value(os.path.join(led_dir, "flash_timeout"), str(aligned_us), dry_run=dry_run)
        _write_value(strobe_path, "1", dry_run=dry_run)
        if not dry_run:
            time.sleep(min(aligned_us / 1_000_000.0 + 0.05, 1.5))

    _with_emergency_off(led_dir, dry_run, _execute)
    fault = _read_int(os.path.join(led_dir, "flash_fault"))
    return {
        "mode": "flash",
        "led": os.path.basename(led_dir),
        "flash_brightness_ua": aligned_ua,
        "flash_timeout_us": aligned_us,
        "dry_run": dry_run,
        "flash_fault": fault,
        "flash_fault_names": decode_flash_fault(fault),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Safe PM8350C camera flash/torch inspection and verification helper."
    )
    parser.add_argument("--sysfs-root", default="/sys", help="Sysfs root (default: /sys)")
    parser.add_argument("--led", default=None, help="Explicit LED name or directory")
    parser.add_argument("--dry-run", action="store_true", help="Validate without writing sysfs")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")

    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("inspect", help="Inspect flash LED sysfs and V4L2 subdev state")

    p_torch = sub.add_parser("torch", help="Pulse torch mode within bounded current/time")
    p_torch.add_argument("--microamp", type=int, default=DEFAULT_TORCH_UA)
    p_torch.add_argument("--duration-ms", type=int, default=DEFAULT_TORCH_DURATION_MS)

    p_flash = sub.add_parser("flash", help="Trigger bounded flash strobe pulse")
    p_flash.add_argument("--microamp", type=int, default=DEFAULT_FLASH_UA)
    p_flash.add_argument("--timeout-us", type=int, default=DEFAULT_FLASH_TIMEOUT_US)

    sub.add_parser("off", help="Ensure flash strobe and torch brightness are turned off")

    args = parser.parse_args(argv)

    try:
        if args.cmd == "inspect":
            leds = (
                [select_flash_led(args.sysfs_root, args.led)]
                if args.led
                else discover_flash_leds(args.sysfs_root)
            )
            result: Dict[str, Any] = {
                "sysfs_leds_dir_present": os.path.isdir(os.path.join(args.sysfs_root, "class", "leds")),
                "leds": [read_led_info(d, args.sysfs_root) for d in leds],
                "v4l2_flash_subdevs": discover_v4l2_flash_subdevs(args.sysfs_root),
            }
        else:
            led_dir = select_flash_led(args.sysfs_root, args.led)
            if args.cmd == "torch":
                result = run_torch(led_dir, args.microamp, args.duration_ms, dry_run=args.dry_run)
            elif args.cmd == "flash":
                result = run_flash(led_dir, args.microamp, args.timeout_us, dry_run=args.dry_run)
            elif args.cmd == "off":
                turn_off(led_dir, dry_run=args.dry_run)
                result = {"mode": "off", "led": os.path.basename(led_dir), "dry_run": args.dry_run}
            else:
                raise RuntimeError(f"unsupported command: {args.cmd}")
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(json.dumps(result, sort_keys=True))

    if result.get("flash_fault"):
        return 2
    if args.cmd == "inspect":
        if not result["leds"]:
            return 1
        if any(led.get("flash_fault") for led in result["leds"]):
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
