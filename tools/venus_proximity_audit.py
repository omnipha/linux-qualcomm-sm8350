#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Proximity sensor capability audit for Xiaomi Mi 11 (venus, M2011K2G).

Audits all candidate proximity layers on the host (rootfs/sensor staging) or
live device without modifying partitions or inventing sensor measurements:
  1. SLPI registry/config JSONs under /var/lib/venus/sensors/sensors/
  2. libssc + iio-sensor-proxy udev/systemd/binary proximity readiness
  3. Kernel/sysfs/devfs IIO, input SW_FRONT_PROXIMITY, FastRPC, and ADSP ultrasonic nodes
  4. Optional --live on-device probe via venus-ssc-probe, ssccli, and D-Bus SensorProxy
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional

PROX_KEYWORDS = ("prox", "tmd3719", "elus", "elliptic", "ultra", "hall", "sar", "thermopile")


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _run_cmd(cmd: List[str], timeout: int = 8) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        return {
            "cmd": cmd,
            "rc": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"cmd": cmd, "rc": -1, "stdout": "", "stderr": str(exc)}


def audit_sensor_blobs(sensors_dir: str) -> Dict[str, Any]:
    """Inspect SLPI sns_reg.conf, config/, and registry/ metadata for proximity clues."""
    sns_reg = os.path.join(sensors_dir, "sns_reg.conf")
    cfg_dir = os.path.join(sensors_dir, "config")
    reg_dir = os.path.join(sensors_dir, "registry")

    sns_reg_text = _read_text(sns_reg)
    is_placeholder = bool(
        sns_reg_text is None or sns_reg_text.lstrip().startswith("# VENUS_SENSOR_PLACEHOLDER")
    )

    cfg_files = sorted(
        os.path.relpath(p, cfg_dir)
        for p in glob.glob(os.path.join(cfg_dir, "**", "*"), recursive=True)
        if os.path.isfile(p) and os.path.basename(p) != "PLACEHOLDER.txt"
    )
    reg_files = sorted(
        os.path.relpath(p, reg_dir)
        for p in glob.glob(os.path.join(reg_dir, "**", "*"), recursive=True)
        if os.path.isfile(p) and os.path.basename(p) != "PLACEHOLDER.txt"
    )

    prox_cfg_matches = [f for f in cfg_files if any(k in f.lower() for k in PROX_KEYWORDS)]
    prox_reg_matches = [f for f in reg_files if any(k in f.lower() for k in PROX_KEYWORDS)]

    prox_content_matches: List[str] = []
    for base, rels, prefix in (
        (cfg_dir, cfg_files, "config/"),
        (reg_dir, reg_files, "registry/"),
    ):
        for rel in rels:
            try:
                with open(os.path.join(base, rel), "r", encoding="utf-8", errors="replace") as f:
                    snippet = f.read(65536).lower()
            except OSError:
                continue
            if any(k in snippet for k in PROX_KEYWORDS):
                prox_content_matches.append(prefix + rel)

    sns_reg_prox_lines: List[str] = []
    if sns_reg_text and not is_placeholder:
        for line in sns_reg_text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if any(k in stripped.lower() for k in PROX_KEYWORDS):
                sns_reg_prox_lines.append(os.path.basename(stripped.split("=")[-1].strip()))

    return {
        "sensors_dir": sensors_dir,
        "exists": os.path.isdir(sensors_dir),
        "sns_reg_present": os.path.isfile(sns_reg),
        "placeholder": is_placeholder,
        "config_count": len(cfg_files),
        "registry_count": len(reg_files),
        "proximity_config_files": prox_cfg_matches,
        "proximity_registry_files": prox_reg_matches,
        "proximity_content_matches": sorted(prox_content_matches),
        "sns_reg_proximity_refs": sorted(set(sns_reg_prox_lines)),
    }


def audit_userspace_wiring(root: str = "/") -> Dict[str, Any]:
    """Check udev rules, systemd AF_QIPCRTR drop-in, and binaries under root."""
    root = os.path.abspath(root)

    def rpath(rel: str) -> str:
        return os.path.join(root, rel.lstrip("/"))

    udev_files = [
        "/usr/lib/udev/rules.d/80-iio-sensor-proxy.rules",
        "/etc/udev/rules.d/81-venus-iio-sensor-proxy.rules",
        "/etc/udev/rules.d/82-venus-iio-sensor-proxy-proximity.rules",
    ]
    udev_tokens: List[str] = []
    found_udev_files: List[str] = []
    for rel in udev_files:
        text = _read_text(rpath(rel))
        if text is None:
            continue
        found_udev_files.append(rel)
        for token in re.findall(r"ssc-[a-z0-9-]+|iio-[a-z0-9-]+|input-[a-z0-9-]+", text):
            if token not in udev_tokens:
                udev_tokens.append(token)

    systemd_dropin = "/etc/systemd/system/iio-sensor-proxy.service.d/10-venus-ssc.conf"
    dropin_text = _read_text(rpath(systemd_dropin)) or ""

    bins = {
        rel: os.access(rpath(rel), os.X_OK)
        for rel in (
            "/usr/libexec/iio-sensor-proxy",
            "/usr/bin/monitor-sensor",
            "/usr/bin/ssccli",
            "/usr/local/bin/venus-ssc-probe",
            "/usr/local/bin/venus-proximity-audit",
        )
    }

    return {
        "root": root,
        "udev_files_present": found_udev_files,
        "udev_sensor_tokens": udev_tokens,
        "has_ssc_proximity_udev": "ssc-proximity" in udev_tokens,
        "systemd_dropin_present": bool(dropin_text),
        "systemd_allows_af_qipcrtr": "AF_QIPCRTR" in dropin_text,
        "binaries": bins,
    }


def audit_kernel_paths(sysfs_root: str = "/sys", dev_root: str = "/dev") -> Dict[str, Any]:
    """Inspect IIO, input, FastRPC, and Elliptic/MIUS ultrasonic kernel interfaces."""
    iio_prox: List[str] = []
    for dev in sorted(glob.glob(os.path.join(sysfs_root, "bus", "iio", "devices", "iio:device*"))):
        matches = glob.glob(os.path.join(dev, "*proximity*"))
        if matches:
            iio_prox.append(os.path.basename(dev))

    input_prox: List[str] = []
    for ev in sorted(glob.glob(os.path.join(sysfs_root, "class", "input", "event*"))):
        sw = _read_text(os.path.join(ev, "device", "capabilities", "sw"))
        name = (_read_text(os.path.join(ev, "device", "name")) or "").strip()
        if "prox" in name.lower():
            input_prox.append(f"{os.path.basename(ev)}:{name}")
        elif sw:
            # SW_FRONT_PROXIMITY is bit 11 (0x800).
            try:
                if int(sw.strip().split()[-1], 16) & (1 << 11):
                    input_prox.append(f"{os.path.basename(ev)}:{name or 'unknown'}")
            except ValueError:
                pass

    ultrasonic_devs = sorted(
        os.path.basename(p)
        for pat in ("elliptic*", "mius*", "ultrasound*")
        for p in glob.glob(os.path.join(dev_root, pat))
    )

    return {
        "iio_proximity_devices": iio_prox,
        "input_proximity_devices": input_prox,
        "fastrpc_sdsp_present": os.path.exists(os.path.join(dev_root, "fastrpc-sdsp")),
        "fastrpc_adsp_present": os.path.exists(os.path.join(dev_root, "fastrpc-adsp")),
        "ultrasonic_chardevs": ultrasonic_devs,
    }


def run_live_checks() -> Dict[str, Any]:
    """Execute read-only live checks against QRTR svc=400, udev, ssccli, and SensorProxy."""
    out: Dict[str, Any] = {}
    if os.path.exists("/dev/fastrpc-sdsp") and os.path.exists("/usr/bin/udevadm"):
        out["udev_fastrpc_sdsp"] = _run_cmd(
            ["/usr/bin/udevadm", "info", "-q", "property", "-n", "/dev/fastrpc-sdsp"], timeout=5
        )
    if os.path.exists("/usr/bin/systemctl"):
        out["iio_sensor_proxy_service"] = _run_cmd(
            ["/usr/bin/systemctl", "is-active", "iio-sensor-proxy"], timeout=5
        )
    if os.path.exists("/usr/local/bin/venus-ssc-probe"):
        out["venus_ssc_probe_proximity"] = _run_cmd(
            ["/usr/local/bin/venus-ssc-probe", "--probe-proximity", "--all"], timeout=15
        )
        out["venus_ssc_probe_wildcard"] = _run_cmd(
            ["/usr/local/bin/venus-ssc-probe", "--type", "", "--all"], timeout=15
        )
    if os.path.exists("/usr/bin/ssccli"):
        out["ssccli_proximity"] = _run_cmd(["/usr/bin/ssccli", "-s", "proximity"], timeout=8)
    if os.path.exists("/usr/bin/gdbus"):
        out["dbus_has_proximity"] = _run_cmd(
            [
                "/usr/bin/gdbus",
                "call",
                "--system",
                "--dest",
                "net.hadess.SensorProxy",
                "--object-path",
                "/net/hadess/SensorProxy",
                "--method",
                "org.freedesktop.DBus.Properties.Get",
                "net.hadess.SensorProxy",
                "HasProximity",
            ],
            timeout=5,
        )
        out["dbus_proximity_near"] = _run_cmd(
            [
                "/usr/bin/gdbus",
                "call",
                "--system",
                "--dest",
                "net.hadess.SensorProxy",
                "--object-path",
                "/net/hadess/SensorProxy",
                "--method",
                "org.freedesktop.DBus.Properties.Get",
                "net.hadess.SensorProxy",
                "ProximityNear",
            ],
            timeout=5,
        )
    return out


def build_report(
    sensors_dir: str,
    root: str,
    sysfs_root: str,
    dev_root: str,
    live: bool,
) -> Dict[str, Any]:
    blobs = audit_sensor_blobs(sensors_dir)
    userspace = audit_userspace_wiring(root)
    kernel = audit_kernel_paths(sysfs_root, dev_root)
    report: Dict[str, Any] = {
        "blobs": blobs,
        "userspace": userspace,
        "kernel": kernel,
        "stock_architecture_note": (
            "Stock venus_QGKI.config enables CONFIG_ELUS_PROXIMITY (ADSP Elliptic Labs "
            "ultrasonic virtual proximity); stock live.dts exposes no AP I2C IR proximity "
            "node, and SLPI TMD3719ALSPRX exposed only ambient_light on 7.3.8-ga4092b5a759b."
        ),
    }
    if live:
        report["live"] = run_live_checks()
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit SLPI/udev/libssc/IIO/ultrasonic proximity capabilities on venus."
    )
    parser.add_argument(
        "--sensors-dir",
        default="/var/lib/venus/sensors/sensors",
        help="Path to staged SLPI sensors dir (default: /var/lib/venus/sensors/sensors)",
    )
    parser.add_argument("--root", default="/", help="Rootfs prefix for udev/systemd checks")
    parser.add_argument("--sysfs-root", default="/sys", help="Sysfs root (default: /sys)")
    parser.add_argument("--dev-root", default="/dev", help="Devtmpfs root (default: /dev)")
    parser.add_argument("--live", action="store_true", help="Run live QRTR/D-Bus checks")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    report = build_report(
        sensors_dir=args.sensors_dir,
        root=args.root,
        sysfs_root=args.sysfs_root,
        dev_root=args.dev_root,
        live=args.live,
    )

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(json.dumps(report, sort_keys=True))

    if args.live:
        live = report.get("live", {})
        hp = live.get("dbus_has_proximity", {}).get("stdout", "")
        if "true" not in hp.lower():
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
