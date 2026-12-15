#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for Xiaomi Mi 11 (venus) modem/WWAN & QMAP wiring (#72)."""

import os
import re
import stat
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DEFCONFIG = os.path.join(REPO_ROOT, "arch", "arm64", "configs", "omnipha_sm8350_defconfig")
DTS_FILE = os.path.join(REPO_ROOT, "arch", "arm64", "boot", "dts", "qcom", "sm8350-xiaomi-venus.dts")
REMOTEPROC_INIT = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-remoteproc-init")
ROOTFS_SYNC = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-rootfs-sync")
ROOTFS_BUILD = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "build-venus-rootfs.sh")


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _write_exe(path: str, body: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


class VenusModemPrepTest(unittest.TestCase):
    def test_defconfig_enables_qmap_ipa_mpss_and_qrtr(self) -> None:
        cfg = _read(DEFCONFIG)
        for expected in (
            "CONFIG_QRTR=y",
            "CONFIG_QRTR_SMD=m",
            "CONFIG_QRTR_TUN=m",
            "CONFIG_ETHERNET=y",
            "CONFIG_NET_VENDOR_QUALCOMM=y",
            "CONFIG_RMNET=m",
            "CONFIG_QCOM_IPA=m",
            "CONFIG_WWAN=m",
            "CONFIG_QCOM_Q6V5_MSS=m",
            "CONFIG_QCOM_SYSMON=m",
        ):
            self.assertRegex(cfg, rf"(?m)^{re.escape(expected)}$")

    def test_dts_wires_mpss_ipa_and_rmtfs_mem(self) -> None:
        dts = _read(DTS_FILE)
        self.assertRegex(
            dts,
            r'rmtfs_mem:\s*memory@9f000000\s*\{[^}]*compatible = "qcom,rmtfs-mem";[^}]*'
            r"reg = <0x0 0x9f000000 0x0 0x300000>;[^}]*qcom,client-id = <1>;",
        )
        self.assertRegex(dts, r'&ipa\s*\{[^}]*firmware-name = "qcom/sm8350/ipa_fws\.mdt";[^}]*status = "okay";')
        self.assertRegex(dts, r'&mpss\s*\{[^}]*firmware-name = "qcom/sm8350/modem\.mdt";[^}]*status = "okay";')

    def test_shell_syntax_and_rootfs_rmtfs_modem_contract(self) -> None:
        subprocess.run(["sh", "-n", REMOTEPROC_INIT], check=True)
        subprocess.run(["bash", "-n", ROOTFS_SYNC, ROOTFS_BUILD], check=True)

        sync = _read(ROOTFS_SYNC)
        self.assertIn("blacklist qcom_q6v5_mss", sync)
        self.assertIn("/run/rmtfs/", sync)
        self.assertIn("ExecStart=/usr/bin/rmtfs -r -o /run/rmtfs", sync)
        self.assertIn("After=venus-early-setup.service ssh.service tqftpserv.service rmtfs.service", sync)
        self.assertIn("Wants=tqftpserv.service rmtfs.service", sync)

        build = _read(ROOTFS_BUILD)
        for pkg in ("rmtfs", "tqftpserv", "qrtr-tools", "libqmi-utils", "modemmanager"):
            self.assertIn(pkg, build)

    def test_remoteproc_init_loads_rmnet_before_mpss_and_brings_up_ipa(self) -> None:
        txt = _read(REMOTEPROC_INIT)
        self.assertIn("modprobe rmnet", txt)
        self.assertIn("ip link set dev rmnet_ipa0 up", txt)
        self.assertLess(txt.index("modprobe ipa"), txt.index("modprobe qcom_q6v5_mss"))
        self.assertLess(txt.index("modprobe rmnet"), txt.index("modprobe qcom_q6v5_mss"))

        with tempfile.TemporaryDirectory() as tmpdir:
            bin_dir = os.path.join(tmpdir, "bin")
            os.makedirs(bin_dir)
            log_file = os.path.join(tmpdir, "calls.log")
            _write_exe(
                os.path.join(bin_dir, "modprobe"),
                f'#!/bin/sh\nprintf "modprobe %s\\n" "$*" >> "{log_file}"\n',
            )
            preamble = txt.split("w=0\nwhile", 1)[0]
            preamble = re.sub(
                r"(?m)^export PATH=.*$",
                f"export PATH={bin_dir}:/usr/sbin:/usr/bin:/sbin:/bin",
                preamble,
            )
            script = os.path.join(tmpdir, "preamble.sh")
            with open(script, "w", encoding="utf-8") as f:
                f.write(preamble)
            subprocess.run(["/bin/sh", script], check=True)
            calls = _read(log_file).splitlines()
            for mod in ("qcom_rmtfs_mem", "qrtr_smd", "qrtr_tun", "ipa", "rmnet", "qcom_q6v5_mss"):
                self.assertIn(f"modprobe {mod}", calls)
            self.assertLess(calls.index("modprobe rmnet"), calls.index("modprobe qcom_q6v5_mss"))


if __name__ == "__main__":
    unittest.main()
