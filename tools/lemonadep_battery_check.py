#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read-only bq28z610 fuel-gauge vs PMK8350 VADC tracking check (lemonadep).

Monitors ``/sys/class/power_supply/bq28z610-0`` alongside
``pm8350b_vbat_sns`` (single-cell half of the 2S pack) and
``qcom-battmgr-usb`` without writing any sysfs, I2C, or gauge register.
Detects:
  - Voltage agreement between ``bq28z610-0/voltage_now`` and
    ``2 * in_voltage_pm8350b_vbat_sns_input``.
  - ``charge_full`` (FCC) step jumps (TI Impedance Track re-simulation).
  - ``charge_now`` (RC) tracking against integrated ``current_now * dt``.
  - ``health=Dead`` / ``capacity_level=Critical`` (``BQ27Z561_FLAG_FDC``).
"""

from __future__ import annotations

import argparse
import datetime
import sys
import time
from pathlib import Path

BQ_PATH = Path("/sys/class/power_supply/bq28z610-0")
USB_PATH = Path("/sys/class/power_supply/qcom-battmgr-usb")
IIO_BASE = Path("/sys/bus/iio/devices")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="ascii").strip()


def _find_pmic_adc() -> Path | None:
    if not IIO_BASE.is_dir():
        return None
    for dev in sorted(IIO_BASE.glob("iio:device*")):
        if (dev / "in_voltage_pm8350b_vbat_sns_input").is_file():
            return dev
    return None


def sample(bq_path: Path, adc_path: Path | None, usb_path: Path) -> dict[str, object]:
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data: dict[str, object] = {
        "utc": now_utc,
        "mono": time.monotonic(),
        "status": _read_text(bq_path / "status"),
        "health": _read_text(bq_path / "health"),
        "capacity_level": _read_text(bq_path / "capacity_level"),
        "capacity": int(_read_text(bq_path / "capacity")),
        "charge_now": int(_read_text(bq_path / "charge_now")),
        "charge_full": int(_read_text(bq_path / "charge_full")),
        "charge_full_design": int(_read_text(bq_path / "charge_full_design")),
        "voltage_now": int(_read_text(bq_path / "voltage_now")),
        "current_now": int(_read_text(bq_path / "current_now")),
        "temp": int(_read_text(bq_path / "temp")),
        "cycle_count": int(_read_text(bq_path / "cycle_count")),
        "time_to_full_now": (
            int(_read_text(bq_path / "time_to_full_now"))
            if (bq_path / "time_to_full_now").is_file()
            else None
        ),
        "vbat_sns": (
            int(_read_text(adc_path / "in_voltage_pm8350b_vbat_sns_input"))
            if adc_path is not None
            else None
        ),
        "usb_online": (
            int(_read_text(usb_path / "online"))
            if (usb_path / "online").is_file()
            else None
        ),
    }
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=7, help="Number of samples (default: 7)")
    parser.add_argument("--interval", type=float, default=10.0, help="Seconds between samples (default: 10)")
    parser.add_argument("--max-vdiff-mv", type=float, default=200.0, help="Max |V_bq - 2*V_pmic| in mV")
    parser.add_argument("--fcc-jump-uah", type=int, default=20000, help="Report FCC step jumps >= N uAh")
    parser.add_argument("--bq-path", type=Path, default=BQ_PATH)
    parser.add_argument("--usb-path", type=Path, default=USB_PATH)
    args = parser.parse_args()

    if not args.bq_path.is_dir():
        print(f"ERROR: {args.bq_path} not found", file=sys.stderr)
        return 2
    if args.samples < 1:
        print("ERROR: --samples must be >= 1", file=sys.stderr)
        return 2

    adc_path = _find_pmic_adc()
    rows: list[dict[str, object]] = []
    fcc_jumps: list[str] = []
    expected_dq_uah = 0.0
    max_vdiff_mv = 0.0

    print(
        f"{'UTC':20} {'STATUS':11} {'HLTH':5} {'LVL':8} {'CAP':>4} "
        f"{'Q_uAh':>7} {'QFULL':>7} {'V_uV':>8} {'I_uA':>8} {'T_dC':>4} "
        f"{'TTF_s':>6} {'2*VBAT_mV':>9} {'dV_mV':>6}"
    )

    for idx in range(args.samples):
        row = sample(args.bq_path, adc_path, args.usb_path)
        rows.append(row)

        v_mv = int(row["voltage_now"]) / 1000.0
        vbat = row["vbat_sns"]
        if vbat is not None:
            v2_mv = 2.0 * int(vbat) / 1000.0
            dv_mv = v_mv - v2_mv
            max_vdiff_mv = max(max_vdiff_mv, abs(dv_mv))
            v2_s = f"{v2_mv:9.1f}"
            dv_s = f"{dv_mv:+6.1f}"
        else:
            v2_s = f"{'-':>9}"
            dv_s = f"{'-':>6}"

        if idx > 0:
            prev = rows[idx - 1]
            dt = float(row["mono"]) - float(prev["mono"])
            avg_i = (int(prev["current_now"]) + int(row["current_now"])) / 2.0
            expected_dq_uah += avg_i * dt / 3600.0
            dfcc = int(row["charge_full"]) - int(prev["charge_full"])
            if abs(dfcc) >= args.fcc_jump_uah:
                dq = int(row["charge_now"]) - int(prev["charge_now"])
                msg = (
                    f"{row['utc']}: FCC {prev['charge_full']}->{row['charge_full']} "
                    f"({dfcc:+d} uAh), RC {prev['charge_now']}->{row['charge_now']} "
                    f"({dq:+d} uAh), SOC {prev['capacity']}->{row['capacity']}%, "
                    f"health {prev['health']}->{row['health']}, "
                    f"T {prev['temp']}->{row['temp']} dC"
                )
                fcc_jumps.append(msg)

        ttf = row["time_to_full_now"]
        ttf_s = f"{ttf:6d}" if ttf is not None else f"{'-':>6}"
        print(
            f"{row['utc']:20} {row['status']:11} {row['health']:5} {row['capacity_level']:8} "
            f"{int(row['capacity']):3d}% {int(row['charge_now']):7d} {int(row['charge_full']):7d} "
            f"{int(row['voltage_now']):8d} {int(row['current_now']):+8d} {int(row['temp']):4d} "
            f"{ttf_s} {v2_s} {dv_s}",
            flush=True,
        )
        if idx + 1 < args.samples:
            time.sleep(args.interval)

    first, last = rows[0], rows[-1]
    dt_total = float(last["mono"]) - float(first["mono"])
    dq_total = int(last["charge_now"]) - int(first["charge_now"])
    dv_total = int(last["voltage_now"]) - int(first["voltage_now"])
    print(
        f"SUMMARY: samples={len(rows)} dt={dt_total:.1f}s "
        f"cap={first['capacity']}->{last['capacity']}% "
        f"health={first['health']}->{last['health']} "
        f"dq={dq_total:+d}uAh expected_dq={expected_dq_uah:+.1f}uAh "
        f"dv={dv_total:+d}uV max_vdiff={max_vdiff_mv:.1f}mV "
        f"fcc_jumps={len(fcc_jumps)}"
    )
    for msg in fcc_jumps:
        print(f"FCC_JUMP: {msg}")

    rc = 0
    if adc_path is not None and max_vdiff_mv > args.max_vdiff_mv:
        print(f"FAIL: max |V_bq - 2*V_pmic| = {max_vdiff_mv:.1f} mV > {args.max_vdiff_mv:.1f} mV", file=sys.stderr)
        rc = 1
    if last["health"] == "Dead":
        print("WARN: bq28z610-0 health=Dead (BQ27Z561_FLAG_FDC asserted)", file=sys.stderr)
        rc = 1
    if fcc_jumps:
        print(f"WARN: {len(fcc_jumps)} FCC step jump(s) >= {args.fcc_jump_uah} uAh detected", file=sys.stderr)
        rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
