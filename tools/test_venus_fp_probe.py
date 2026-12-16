#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression checks for venus fingerprint tooling and rootfs staging (#124)."""

import os
import pathlib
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
        host_cc = shutil.which("clang") or shutil.which("gcc")
        self.assertIsNotNone(host_cc, "host C compiler required")
        src = os.path.join(REPO_ROOT, "tools", "venus_fp_probe.c")
        with tempfile.TemporaryDirectory() as td:
            host_bin = os.path.join(td, "venus-fp-probe-host")
            subprocess.check_call(
                [host_cc, "-O2", "-Wall", "-Wextra", "-Werror", src, "-o", host_bin]
            )
            host_res = subprocess.run(
                [host_bin, "--self-test"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=True,
            )
            self.assertIn("open_session+listener verified", host_res.stdout)

            inspect_res = subprocess.run(
                [host_bin, "--inspect"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=True,
            )
            for token in ("mod goodix_fp_spi", "mod qcom_qseecom", "/lib/firmware/gfenu.mdt", "fprintd daemon"):
                self.assertIn(token, inspect_res.stdout)

            for bad_args in (["--wait-irq-ms", "abc"], ["--wait-irq-ms", "-1"]):
                bad_res = subprocess.run([host_bin, *bad_args], capture_output=True, text=True)
                self.assertEqual(bad_res.returncode, 2, bad_args)

            fp_src = _read("tools/venus_fp_probe.c")
            self.assertLess(
                fp_src.index("ioctl(fd, GF_IOC_ENABLE_POWER)"),
                fp_src.index("ioctl(fd, GF_IOC_INIT, &nl_proto)"),
            )

            cc = shutil.which("aarch64-linux-gnu-gcc")
            qemu = shutil.which("qemu-aarch64")
            if cc and qemu:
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
                self.assertIn("open_session+listener verified", res.stdout)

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
        self.assertIn("for ta in goodixfp gfenu;", sync_text)

        rootfs_sh = _read("Documentation/xiaomi-venus/build-venus-rootfs.sh")
        self.assertIn("venus_fp_probe.c", rootfs_sh)
        self.assertIn("usr/local/bin/venus-fp-probe", rootfs_sh)
        self.assertRegex(rootfs_sh, r"\bfprintd\b")
        self.assertRegex(rootfs_sh, r"\blibpam-fprintd\b")

        with tempfile.TemporaryDirectory() as td:
            td_p = pathlib.Path(td)
            src_dir = td_p / "src"
            root_dir = td_p / "root"
            src_dir.mkdir()
            root_dir.mkdir()
            (root_dir / "etc" / "ssh" / "sshd_config.d").mkdir(parents=True)
            dummy_fp = src_dir / "venus-fp-probe"
            dummy_fp.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            dummy_fp.chmod(0o755)
            shutil.copy2(
                os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-rootfs-sync"),
                src_dir / "venus-rootfs-sync",
            )
            subprocess.run(
                ["sh", str(src_dir / "venus-rootfs-sync"), "--root", str(root_dir), "--src", str(src_dir)],
                check=True,
                capture_output=True,
            )
            inst = root_dir / "usr" / "local" / "bin" / "venus-fp-probe"
            self.assertTrue(inst.is_file() and os.access(inst, os.X_OK))


if __name__ == "__main__":
    unittest.main()
