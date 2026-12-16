#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Unit tests for tools/venus_proximity_audit.py (#123)."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.dirname(os.path.realpath(__file__))
REPO_ROOT = pathlib.Path(TOOLS_DIR).parent
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import venus_proximity_audit as vpa  # noqa: E402


class VenusProximityAuditTest(unittest.TestCase):
    def test_placeholder_sensors_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sdir = os.path.join(td, "sensors")
            os.makedirs(os.path.join(sdir, "config"))
            os.makedirs(os.path.join(sdir, "registry"))
            with open(os.path.join(sdir, "sns_reg.conf"), "w", encoding="utf-8") as f:
                f.write("# VENUS_SENSOR_PLACEHOLDER\n")
            res = vpa.audit_sensor_blobs(sdir)
            self.assertTrue(res["placeholder"])
            self.assertEqual(res["config_count"], 0)
            self.assertEqual(res["registry_count"], 0)

    def test_populated_sensor_metadata_finds_proximity_clues(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sdir = os.path.join(td, "sensors")
            os.makedirs(os.path.join(sdir, "config"))
            os.makedirs(os.path.join(sdir, "registry"))
            with open(os.path.join(sdir, "sns_reg.conf"), "w", encoding="utf-8") as f:
                f.write("tmd3719_0=/vendor/etc/sensors/config/tmd3719_0.json\n")
            with open(os.path.join(sdir, "config", "tmd3719_0.json"), "w", encoding="utf-8") as f:
                f.write("{}\n")
            with open(os.path.join(sdir, "registry", "tmd3719_0.als_prox"), "w", encoding="utf-8") as f:
                f.write("{}\n")
            with open(os.path.join(sdir, "registry", "platform_custom.json"), "w", encoding="utf-8") as f:
                f.write('{"driver": "elliptic", "mode": "ultrasonic"}\n')
            res = vpa.audit_sensor_blobs(sdir)
            self.assertFalse(res["placeholder"])
            self.assertEqual(res["config_count"], 1)
            self.assertEqual(res["registry_count"], 2)
            self.assertEqual(res["proximity_config_files"], ["tmd3719_0.json"])
            self.assertEqual(res["proximity_registry_files"], ["tmd3719_0.als_prox"])
            self.assertEqual(res["proximity_content_matches"], ["registry/platform_custom.json"])
            self.assertEqual(res["sns_reg_proximity_refs"], ["tmd3719_0.json"])

    def test_userspace_udev_and_systemd_wiring(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            udev_dir = os.path.join(td, "etc", "udev", "rules.d")
            sd_dir = os.path.join(td, "etc", "systemd", "system", "iio-sensor-proxy.service.d")
            bin_dir = os.path.join(td, "usr", "local", "bin")
            os.makedirs(udev_dir)
            os.makedirs(sd_dir)
            os.makedirs(bin_dir)
            with open(os.path.join(udev_dir, "82-venus-iio-sensor-proxy-proximity.rules"), "w", encoding="utf-8") as f:
                f.write('ACTION!="remove", SUBSYSTEM=="misc", KERNEL=="fastrpc-sdsp*", ENV{IIO_SENSOR_PROXY_TYPE}+="ssc-proximity"\n')
            with open(os.path.join(sd_dir, "10-venus-ssc.conf"), "w", encoding="utf-8") as f:
                f.write("[Service]\nRestrictAddressFamilies=AF_UNIX AF_LOCAL AF_NETLINK AF_QIPCRTR\n")
            probe_bin = os.path.join(bin_dir, "venus-ssc-probe")
            with open(probe_bin, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n")
            os.chmod(probe_bin, 0o755)

            res = vpa.audit_userspace_wiring(td)
            self.assertTrue(res["has_ssc_proximity_udev"])
            self.assertTrue(res["systemd_allows_af_qipcrtr"])
            self.assertTrue(res["binaries"]["/usr/local/bin/venus-ssc-probe"])
            self.assertFalse(res["binaries"]["/usr/bin/ssccli"])

    def test_kernel_paths_detect_input_sw_and_ultrasonic(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sysfs = os.path.join(td, "sys")
            dev = os.path.join(td, "dev")
            caps_dir = os.path.join(sysfs, "class", "input", "event5", "device", "capabilities")
            iio_dir = os.path.join(sysfs, "bus", "iio", "devices", "iio:device1")
            os.makedirs(caps_dir)
            os.makedirs(iio_dir)
            os.makedirs(dev)
            with open(os.path.join(sysfs, "class", "input", "event5", "device", "name"), "w", encoding="utf-8") as f:
                f.write("venus_prox\n")
            with open(os.path.join(caps_dir, "sw"), "w", encoding="utf-8") as f:
                f.write("800\n")
            with open(os.path.join(iio_dir, "in_proximity_raw"), "w", encoding="utf-8") as f:
                f.write("0\n")
            for n in ("fastrpc-sdsp", "fastrpc-adsp", "elliptic0"):
                with open(os.path.join(dev, n), "w", encoding="utf-8") as f:
                    f.write("")

            res = vpa.audit_kernel_paths(sysfs, dev)
            self.assertEqual(res["iio_proximity_devices"], ["iio:device1"])
            self.assertEqual(res["input_proximity_devices"], ["event5:venus_prox"])
            self.assertTrue(res["fastrpc_sdsp_present"])
            self.assertTrue(res["fastrpc_adsp_present"])
            self.assertEqual(res["ultrasonic_chardevs"], ["elliptic0"])

    def test_ssc_probe_self_test_native_and_arm64(self) -> None:
        src = REPO_ROOT / "tools" / "venus_ssc_probe.c"
        cc = shutil.which("clang") or shutil.which("gcc")
        self.assertIsNotNone(cc, "host C compiler required")
        with tempfile.TemporaryDirectory() as td:
            host_bin = os.path.join(td, "venus-ssc-probe")
            subprocess.run(
                [cc, "-O2", "-Wall", "-Wextra", "-Werror", str(src), "-o", host_bin],
                check=True,
            )
            res = subprocess.run([host_bin, "--self-test"], capture_output=True, text=True, check=True)
            self.assertIn("venus-ssc-probe self-test OK", res.stdout)

            for bad_args in (["--count", "0"], ["--timeout", "abc"], ["--node", "-1"]):
                bad_res = subprocess.run([host_bin, *bad_args], capture_output=True, text=True)
                self.assertEqual(bad_res.returncode, 2, bad_args)

            if shutil.which("aarch64-linux-gnu-gcc") and shutil.which("qemu-aarch64"):
                arm_bin = os.path.join(td, "venus-ssc-probe-arm64")
                subprocess.run(
                    ["aarch64-linux-gnu-gcc", "-static", "-O2", "-Wall", "-Wextra", "-Werror", str(src), "-o", arm_bin],
                    check=True,
                )
                arm_res = subprocess.run(
                    ["qemu-aarch64", arm_bin, "--self-test"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertIn("venus-ssc-probe self-test OK", arm_res.stdout)

    def test_cli_json_and_rootfs_sync_staging(self) -> None:
        rootfs_build = (REPO_ROOT / "Documentation" / "xiaomi-venus" / "build-venus-rootfs.sh").read_text(encoding="utf-8")
        self.assertIn("usr/local/bin/venus-proximity-audit", rootfs_build)
        self.assertIn("82-venus-iio-sensor-proxy-proximity.rules", rootfs_build)

        with tempfile.TemporaryDirectory() as td:
            root_dir = pathlib.Path(td) / "root"
            root_dir.mkdir()
            (root_dir / "etc" / "ssh" / "sshd_config.d").mkdir(parents=True)
            subprocess.run(
                [
                    "sh",
                    str(REPO_ROOT / "Documentation" / "xiaomi-venus" / "venus-rootfs-sync"),
                    "--root",
                    str(root_dir),
                    "--src",
                    str(REPO_ROOT / "Documentation" / "xiaomi-venus"),
                ],
                check=True,
                capture_output=True,
            )
            audit_bin = root_dir / "usr" / "local" / "bin" / "venus-proximity-audit"
            self.assertTrue(audit_bin.is_file() and os.access(audit_bin, os.X_OK))
            rule_file = root_dir / "etc" / "udev" / "rules.d" / "82-venus-iio-sensor-proxy-proximity.rules"
            self.assertIn('ENV{IIO_SENSOR_PROXY_TYPE}+="ssc-proximity"', rule_file.read_text(encoding="utf-8"))

            sysfs = os.path.join(td, "sys")
            dev = os.path.join(td, "dev")
            os.makedirs(sysfs)
            os.makedirs(dev)
            out = subprocess.check_output(
                [
                    "python3",
                    str(REPO_ROOT / "tools" / "venus_proximity_audit.py"),
                    "--sensors-dir",
                    str(root_dir / "var" / "lib" / "venus" / "sensors" / "sensors"),
                    "--root",
                    str(root_dir),
                    "--sysfs-root",
                    sysfs,
                    "--dev-root",
                    dev,
                    "--json",
                ],
                text=True,
            )
            parsed = json.loads(out)
            self.assertTrue(parsed["blobs"]["placeholder"])
            self.assertTrue(parsed["userspace"]["has_ssc_proximity_udev"])
            self.assertTrue(parsed["userspace"]["binaries"]["/usr/local/bin/venus-proximity-audit"])

            # Standalone --src staging without repo_root must also install venus-proximity-audit.
            standalone_src = pathlib.Path(td) / "standalone_src"
            standalone_root = pathlib.Path(td) / "standalone_root"
            standalone_src.mkdir()
            standalone_root.mkdir()
            shutil.copy2(REPO_ROOT / "tools" / "venus_proximity_audit.py", standalone_src / "venus-proximity-audit")
            shutil.copy2(REPO_ROOT / "Documentation" / "xiaomi-venus" / "venus-rootfs-sync", standalone_src / "venus-rootfs-sync")
            (standalone_src / "venus-proximity-audit").chmod(0o755)
            subprocess.run(
                [
                    "sh",
                    str(standalone_src / "venus-rootfs-sync"),
                    "--root",
                    str(standalone_root),
                    "--src",
                    str(standalone_src),
                ],
                check=True,
                capture_output=True,
            )
            standalone_audit = standalone_root / "usr" / "local" / "bin" / "venus-proximity-audit"
            self.assertTrue(standalone_audit.is_file() and os.access(standalone_audit, os.X_OK))


if __name__ == "__main__":
    unittest.main()
