#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression checks for venus fingerprint tooling and rootfs staging (#124)."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _read(rel: str) -> str:
    with open(os.path.join(REPO_ROOT, rel), "r", encoding="utf-8") as f:
        return f.read()


class VenusFpProbeTest(unittest.TestCase):
    def test_compile_and_qemu_self_test(self) -> None:
        cc = shutil.which("aarch64-linux-gnu-gcc")
        qemu = shutil.which("qemu-aarch64")
        if not cc or not qemu:
            self.skipTest("aarch64-linux-gnu-gcc or qemu-aarch64 not installed")

        src = os.path.join(REPO_ROOT, "tools", "venus_fp_probe.c")
        with tempfile.TemporaryDirectory() as td:
            out_bin = os.path.join(td, "venus-fp-probe")
            subprocess.check_call(
                [cc, "-static", "-O2", "-Wall", "-Wextra", "-Werror", src, "-o", out_bin]
            )
            res = subprocess.run(
                [qemu, out_bin, "--self-test"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=True,
            )
            self.assertIn("venus-fp-probe self-test OK", res.stdout)

    def test_kernel_defconfig_and_dts_contract(self) -> None:
        defconfig = _read("arch/arm64/configs/omnipha_sm8350_defconfig")
        for sym in (
            "CONFIG_INPUT_GOODIX_FP_SPI=m",
            "CONFIG_QCOM_QSEECOM=y",
            "CONFIG_TEE=y",
            "CONFIG_TEE_QSEECOM=y",
        ):
            self.assertIn(sym, defconfig)

        dts = _read("arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts")
        self.assertIn('compatible = "goodix,gf3626";', dts)
        self.assertIn('firmware-name = "goodixfp";', dts)

    def test_rootfs_sync_stages_fp_probe_and_ta_firmware_pat(self) -> None:
        sync_text = _read("Documentation/xiaomi-venus/venus-rootfs-sync")
        self.assertIn("venus_fp_probe.c", sync_text)
        self.assertIn("/usr/local/bin/venus-fp-probe", sync_text)
        self.assertIn("goodixfp.*", sync_text)

        rootfs_sh = _read("Documentation/xiaomi-venus/build-venus-rootfs.sh")
        self.assertIn("venus_fp_probe.c", rootfs_sh)
        self.assertIn("usr/local/bin/venus-fp-probe", rootfs_sh)
        self.assertRegex(rootfs_sh, r"\bfprintd\b")
        self.assertRegex(rootfs_sh, r"\blibpam-fprintd\b")


if __name__ == "__main__":
    unittest.main()
