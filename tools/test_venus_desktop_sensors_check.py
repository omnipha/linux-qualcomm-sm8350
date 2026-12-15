#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side verification for #128 dconf defaults and desktop sensor/backlight checks."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOTFS_SYNC = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-rootfs-sync")
CHECK_SCRIPT = os.path.join(
    REPO_ROOT, "Documentation", "xiaomi-venus", "venus-desktop-sensors-check"
)


class VenusDesktopSensorsCheckTest(unittest.TestCase):
    def test_rootfs_sync_populates_ambient_and_orientation_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            # Stage stub systemctl/dconf-free tree and run venus-rootfs-sync --root.
            subprocess.run(
                [ROOTFS_SYNC, "--root", root],
                check=True,
                capture_output=True,
                text=True,
            )
            dconf_file = os.path.join(root, "etc", "dconf", "db", "local.d", "00-venus-unlocked")
            self.assertTrue(os.path.isfile(dconf_file))

            sysroot = os.path.join(root, "sys")
            bl_dir = os.path.join(sysroot, "class", "backlight", "ae94000.dsi.0")
            os.makedirs(bl_dir, exist_ok=True)
            for name, val in (
                ("type", "raw\n"),
                ("brightness", "276\n"),
                ("actual_brightness", "276\n"),
                ("max_brightness", "2047\n"),
            ):
                with open(os.path.join(bl_dir, name), "w", encoding="utf-8") as f:
                    f.write(val)

            proc = subprocess.run(
                [
                    sys.executable,
                    CHECK_SCRIPT,
                    "--sysroot",
                    sysroot,
                    "--dconf-file",
                    dconf_file,
                    "--skip-cmds",
                    "--json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["status"], "READY")
            self.assertEqual(rep["dconf"]["ambient_enabled"], "true")
            self.assertEqual(rep["dconf"]["orientation_lock"], "false")
            self.assertEqual(rep["backlight"]["ae94000.dsi.0"]["max_brightness"], "2047")

    def test_check_detects_missing_ambient_or_backlight(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_dconf = os.path.join(tmp, "00-bad")
            with open(bad_dconf, "w", encoding="utf-8") as f:
                f.write("[org/gnome/settings-daemon/plugins/power]\nambient-enabled=false\n")
            proc = subprocess.run(
                [
                    sys.executable,
                    CHECK_SCRIPT,
                    "--sysroot",
                    os.path.join(tmp, "empty_sys"),
                    "--dconf-file",
                    bad_dconf,
                    "--skip-cmds",
                    "--json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["status"], "GAPS_FOUND")
            self.assertEqual(len(rep["gaps"]), 3)


if __name__ == "__main__":
    unittest.main()
