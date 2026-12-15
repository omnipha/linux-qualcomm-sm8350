#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Unit tests for tools/venus_proximity_audit.py (#123)."""

import os
import tempfile
import unittest
import sys

TOOLS_DIR = os.path.dirname(os.path.realpath(__file__))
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
            res = vpa.audit_sensor_blobs(sdir)
            self.assertFalse(res["placeholder"])
            self.assertEqual(res["config_count"], 1)
            self.assertEqual(res["registry_count"], 1)
            self.assertEqual(res["proximity_config_files"], ["tmd3719_0.json"])
            self.assertEqual(res["proximity_registry_files"], ["tmd3719_0.als_prox"])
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


if __name__ == "__main__":
    unittest.main()
