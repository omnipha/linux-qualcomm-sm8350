#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for venus libssc/iio-sensor-proxy staging (#101)."""

import os
import stat
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
VENUS_DOC = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus")
ROOTFS_SYNC = os.path.join(VENUS_DOC, "venus-rootfs-sync")
BUILD_ROOTFS = os.path.join(VENUS_DOC, "build-venus-rootfs.sh")
BUILD_SSC_DEBS = os.path.join(VENUS_DOC, "build-venus-ssc-debs.sh")
BUILD_SENSORS = os.path.join(VENUS_DOC, "build-venus-sensors.sh")


class VenusSensorsStagingTest(unittest.TestCase):
    def test_shell_syntax_and_patch_present(self) -> None:
        subprocess.run(["/bin/sh", "-n", ROOTFS_SYNC], check=True)
        for bash_script in (BUILD_ROOTFS, BUILD_SSC_DEBS, BUILD_SENSORS):
            subprocess.run(["bash", "-n", bash_script], check=True)
            self.assertTrue(os.stat(bash_script).st_mode & stat.S_IXUSR, bash_script)
        with open(BUILD_SSC_DEBS, encoding="utf-8") as f:
            script_txt = f.read()
        self.assertIn("g_hash_table_size (data->clients[i]) > 0", script_txt)

    def test_rootfs_sync_stages_ssc_udev_and_systemd_dropin(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "etc", "systemd", "system"), exist_ok=True)
            os.makedirs(os.path.join(root, "usr", "lib", "systemd", "system"), exist_ok=True)
            for unit in ("hexagonrpcd.service", "iio-sensor-proxy.service"):
                with open(os.path.join(root, "usr", "lib", "systemd", "system", unit), "w", encoding="utf-8") as f:
                    f.write("[Unit]\n[Service]\n")

            subprocess.run(
                [ROOTFS_SYNC, "--root", root, "--src", VENUS_DOC],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )

            udev_rule = os.path.join(root, "etc", "udev", "rules.d", "81-venus-iio-sensor-proxy.rules")
            self.assertTrue(os.path.isfile(udev_rule))
            with open(udev_rule, encoding="utf-8") as f:
                rule_txt = f.read()
            self.assertIn('KERNEL=="fastrpc-sdsp*"', rule_txt)
            self.assertIn("ssc-accel", rule_txt)

            dropin = os.path.join(
                root, "etc", "systemd", "system", "iio-sensor-proxy.service.d", "10-venus-ssc.conf"
            )
            self.assertTrue(os.path.isfile(dropin))
            with open(dropin, encoding="utf-8") as f:
                dropin_txt = f.read()
            self.assertIn("After=hexagonrpcd.service", dropin_txt)
            self.assertIn("AF_QIPCRTR", dropin_txt)

            self.assertTrue(os.path.isfile(os.path.join(root, "usr", "local", "bin", "venus-ssc-probe")))
            self.assertTrue(os.path.isfile(os.path.join(root, "var", "lib", "venus", "sensors", "sensors", "sns_reg.conf")))

    def test_build_rootfs_contract_enforces_libssc_and_vulkan(self) -> None:
        with open(BUILD_ROOTFS, encoding="utf-8") as f:
            txt = f.read()
        for expected in (
            "build-venus-ssc-debs.sh",
            "libssc2",
            "usr/bin/ssccli",
            "libssc\\.so\\.2",
            "10-venus-ssc.conf",
            "81-venus-iio-sensor-proxy.rules",
            "freedreno_icd.json",
            "hexagonrpcd.service",
        ):
            self.assertIn(expected, txt)


if __name__ == "__main__":
    unittest.main()
