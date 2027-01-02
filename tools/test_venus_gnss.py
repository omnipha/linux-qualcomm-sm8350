#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Regression tests for Xiaomi Mi 11 (venus) GNSS / QMI_LOC / gnss-share prep (#73)."""

import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
DOC_DIR = REPO_ROOT / "Documentation" / "xiaomi-venus"
DEFCONFIG = REPO_ROOT / "arch" / "arm64" / "configs" / "omnipha_sm8350_defconfig"
DTS_FILE = REPO_ROOT / "arch" / "arm64" / "boot" / "dts" / "qcom" / "sm8350-xiaomi-venus.dts"
PROBE_SRC = REPO_ROOT / "tools" / "venus_gnss_probe.c"
ROOTFS_SYNC = DOC_DIR / "venus-rootfs-sync"
REMOTEPROC_INIT = DOC_DIR / "venus-remoteproc-init"


class VenusGnssPrepTests(unittest.TestCase):
    def test_compile_and_self_test_probe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            native_bin = td_path / "venus-gnss-probe-native"
            cc = shutil.which("gcc") or shutil.which("clang")
            self.assertIsNotNone(cc, "host C compiler missing")
            subprocess.run(
                [cc, "-O2", "-Wall", "-Wextra", "-Werror", str(PROBE_SRC), "-o", str(native_bin)],
                check=True,
            )
            res = subprocess.run([str(native_bin), "--self-test"], capture_output=True, text=True, check=True)
            self.assertIn("venus-gnss-probe: self-test PASS", res.stdout)

            aarch64_cc = shutil.which("aarch64-linux-gnu-gcc")
            if aarch64_cc:
                arm64_bin = td_path / "venus-gnss-probe-arm64"
                subprocess.run(
                    [aarch64_cc, "-static", "-O2", "-Wall", "-Wextra", "-Werror", str(PROBE_SRC), "-o", str(arm64_bin)],
                    check=True,
                )
                qemu = shutil.which("qemu-aarch64")
                if qemu:
                    qres = subprocess.run([qemu, str(arm64_bin), "--self-test"], capture_output=True, text=True, check=True)
                    self.assertIn("venus-gnss-probe: self-test PASS", qres.stdout)

    def test_rootfs_sync_gnss_wiring_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "etc" / "systemd" / "system").mkdir(parents=True)
            (root / "usr" / "lib" / "systemd" / "system").mkdir(parents=True)
            (root / "etc" / "group").write_text("root:x:0:\nnogroup:x:65534:\n", encoding="utf-8")
            for svc in ("gnss-share.service", "ModemManager.service", "deck.service", "seatd.service", "ssh.service"):
                (root / "usr" / "lib" / "systemd" / "system" / svc).write_text("[Unit]\n", encoding="utf-8")

            cmd = [str(ROOTFS_SYNC), "--root", str(root), "--src", str(DOC_DIR)]
            subprocess.run(cmd, check=True)
            subprocess.run(cmd, check=True)

            groups = [ln for ln in (root / "etc" / "group").read_text(encoding="utf-8").splitlines() if ln.startswith("geoclue:")]
            self.assertEqual(len(groups), 1)
            conf = (root / "etc" / "gnss-share.conf").read_text(encoding="utf-8")
            self.assertIn('device_driver="mm"', conf)
            self.assertIn('group="geoclue"', conf)
            self.assertIn('socket="/var/run/gnss-share.sock"', conf)
            self.assertIn('agps_directory="/var/cache/gnss-share"', conf)
            self.assertTrue((root / "var" / "cache" / "gnss-share").is_dir())
            self.assertTrue((root / "etc" / "systemd" / "system" / "ModemManager.service.d" / "10-venus-remoteproc.conf").is_file())
            self.assertTrue((root / "etc" / "systemd" / "system" / "gnss-share.service.d" / "10-venus-deps.conf").is_file())
            self.assertTrue((root / "etc" / "systemd" / "system" / "multi-user.target.wants" / "gnss-share.service").is_symlink())
            if shutil.which("aarch64-linux-gnu-gcc"):
                self.assertTrue((root / "usr" / "local" / "bin" / "venus-gnss-probe").is_file())

    def test_remoteproc_init_unlocks_qmi_loc(self) -> None:
        txt = REMOTEPROC_INIT.read_text(encoding="utf-8")
        self.assertIn("venus-gnss-probe --init", txt)
        self.assertIn("--loc-set-engine-lock=none", txt)
        self.assertIn("--loc-set-operation-mode=standalone", txt)
        self.assertIn("--loc-set-nmea-types=all", txt)

    def test_measure_doc_and_probe_scrub_options(self) -> None:
        measure = (DOC_DIR / "MEASURE.md").read_text(encoding="utf-8")
        self.assertIn("/usr/local/bin/venus-gnss-probe --duration 90 --inject-utc", measure)
        self.assertIn("/var/run/gnss-share.sock", measure)
        self.assertIn("mmcli -m 0 --location-get", measure)
        src = PROBE_SRC.read_text(encoding="utf-8")
        self.assertIn("redact_nmea_coords", src)
        self.assertIn("--raw-nmea", src)

    def test_dts_and_defconfig_wire_qmi_loc_without_external_lna(self) -> None:
        cfg = DEFCONFIG.read_text(encoding="utf-8")
        for sym in ("CONFIG_GNSS=m", "CONFIG_QRTR=y", "CONFIG_QRTR_SMD=m", "CONFIG_QRTR_TUN=m"):
            self.assertRegex(cfg, rf"(?m)^{re.escape(sym)}$")
        dts = DTS_FILE.read_text(encoding="utf-8")
        self.assertRegex(dts, r'&mpss\s*\{[^}]*firmware-name = "qcom/sm8350/modem\.mdt";[^}]*status = "okay";')


if __name__ == "__main__":
    unittest.main()
