#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Unit tests for tools/venus_camera_flash.py (#122)."""

import contextlib
import io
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

import venus_camera_flash as vcf  # noqa: E402


def _make_fake_flash_sysfs(root: str, fault: int = 0) -> str:
    led_dir = os.path.join(root, "class", "leds", "white:flash")
    os.makedirs(led_dir, exist_ok=True)
    attrs = {
        "brightness": "0",
        "max_brightness": "255",
        "flash_brightness": "1000000",
        "max_flash_brightness": "1500000",
        "flash_timeout": "1280000",
        "max_flash_timeout": "1280000",
        "flash_strobe": "0",
        "flash_fault": str(fault),
    }
    for k, v in attrs.items():
        with open(os.path.join(led_dir, k), "w", encoding="utf-8") as f:
            f.write(v + "\n")

    subdev_dir = os.path.join(root, "class", "video4linux", "v4l-subdev29")
    os.makedirs(subdev_dir, exist_ok=True)
    with open(os.path.join(subdev_dir, "name"), "w", encoding="utf-8") as f:
        f.write("white:flash\n")

    os.makedirs(os.path.join(root, "module", "leds_qcom_flash"), exist_ok=True)
    drv_dir = os.path.join(root, "bus", "platform", "drivers", "leds-qcom-flash")
    dev_dir = os.path.join(root, "devices", "platform", "c440000.spmi:pmic@2:led-controller-ml@ee00")
    os.makedirs(drv_dir, exist_ok=True)
    os.makedirs(dev_dir, exist_ok=True)
    os.symlink(dev_dir, os.path.join(drv_dir, "c440000.spmi:pmic@2:led-controller-ml@ee00"))
    os.symlink(
        os.path.join(root, "module", "leds_qcom_flash"),
        os.path.join(drv_dir, "module"),
    )
    return led_dir


class VenusCameraFlashTest(unittest.TestCase):
    def test_inspect_discovers_flash_led_and_v4l2_subdev(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            led_dir = _make_fake_flash_sysfs(td)
            self.assertEqual(vcf.discover_flash_leds(td), [led_dir])
            info = vcf.read_led_info(led_dir, td)
            self.assertEqual(info["led"], "white:flash")
            self.assertEqual(info["max_brightness"], 255)
            self.assertEqual(info["max_flash_brightness"], 1500000)
            self.assertEqual(info["max_flash_timeout"], 1280000)
            self.assertEqual(info["flash_fault_names"], [])
            self.assertEqual(
                info["v4l2_flash_subdevs"],
                [{"subdev": "v4l-subdev29", "name": "white:flash"}],
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = vcf.main(["--sysfs-root", td, "--json", "inspect"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["driver"]["module_loaded"])
            self.assertTrue(payload["driver"]["driver_registered"])
            self.assertEqual(
                payload["driver"]["bound_devices"],
                ["c440000.spmi:pmic@2:led-controller-ml@ee00"],
            )

    def test_torch_pulse_scales_and_turns_off(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            led_dir = _make_fake_flash_sysfs(td)
            res = vcf.run_torch(led_dir, microamp=100_000, duration_ms=10, dry_run=False)
            self.assertEqual(res["target_brightness"], 51)
            self.assertEqual(res["flash_fault"], 0)
            with open(os.path.join(led_dir, "brightness"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "0")
            with open(os.path.join(led_dir, "flash_strobe"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "0")

    def test_flash_strobe_aligns_and_turns_off(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            led_dir = _make_fake_flash_sysfs(td)
            with open(os.path.join(led_dir, "brightness"), "w", encoding="utf-8") as f:
                f.write("51\n")
            res = vcf.run_flash(led_dir, microamp=305_000, timeout_us=55_000, dry_run=False)
            self.assertEqual(res["flash_brightness_ua"], 300_000)
            self.assertEqual(res["flash_timeout_us"], 50_000)
            with open(os.path.join(led_dir, "brightness"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "0")
            with open(os.path.join(led_dir, "flash_brightness"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "300000")
            with open(os.path.join(led_dir, "flash_timeout"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "50000")
            with open(os.path.join(led_dir, "flash_strobe"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "0")

    def test_limits_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            led_dir = _make_fake_flash_sysfs(td)
            with self.assertRaises(ValueError):
                vcf.run_torch(led_dir, microamp=500_001, duration_ms=10, dry_run=True)
            with self.assertRaises(ValueError):
                vcf.run_torch(led_dir, microamp=100_000, duration_ms=5_001, dry_run=True)
            with self.assertRaises(ValueError):
                vcf.run_flash(led_dir, microamp=1_500_001, timeout_us=50_000, dry_run=True)
            with self.assertRaises(ValueError):
                vcf.run_flash(led_dir, microamp=300_000, timeout_us=1_280_001, dry_run=True)

    def test_fault_bit_decoding_and_cli_exit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _make_fake_flash_sysfs(td, fault=(1 << 2) | (1 << 3))
            self.assertEqual(
                vcf.decode_flash_fault((1 << 2) | (1 << 3)),
                ["over-temperature", "short-circuit"],
            )
            with contextlib.redirect_stdout(io.StringIO()):
                rc = vcf.main(["--sysfs-root", td, "--json", "inspect"])
            self.assertEqual(rc, 2)

    def test_missing_sysfs_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = vcf.main(["--sysfs-root", td, "inspect"])
            self.assertEqual(rc, 1)

    def test_dry_run_and_off_commands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            led_dir = _make_fake_flash_sysfs(td)
            with open(os.path.join(led_dir, "brightness"), "w", encoding="utf-8") as f:
                f.write("42\n")
            with open(os.path.join(led_dir, "flash_strobe"), "w", encoding="utf-8") as f:
                f.write("1\n")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc_torch = vcf.main(
                    ["--sysfs-root", td, "--dry-run", "torch", "--microamp", "100000", "--duration-ms", "250"]
                )
                rc_flash = vcf.main(
                    ["--sysfs-root", td, "--dry-run", "flash", "--microamp", "300000", "--timeout-us", "100000"]
                )
            self.assertEqual(rc_torch, 0)
            self.assertEqual(rc_flash, 0)
            # Dry-run must leave sysfs attributes untouched.
            self.assertEqual(vcf._read_int(os.path.join(led_dir, "brightness")), 42)
            self.assertEqual(vcf._read_int(os.path.join(led_dir, "flash_strobe")), 1)

            with contextlib.redirect_stdout(io.StringIO()):
                rc_off = vcf.main(["--sysfs-root", td, "off"])
            self.assertEqual(rc_off, 0)
            self.assertEqual(vcf._read_int(os.path.join(led_dir, "brightness")), 0)
            self.assertEqual(vcf._read_int(os.path.join(led_dir, "flash_strobe")), 0)

    def test_defconfig_dts_and_rootfs_sync_wiring(self) -> None:
        defconfig = (REPO_ROOT / "arch" / "arm64" / "configs" / "omnipha_sm8350_defconfig").read_text(encoding="utf-8")
        dts = (REPO_ROOT / "arch" / "arm64" / "boot" / "dts" / "qcom" / "sm8350-xiaomi-venus.dts").read_text(encoding="utf-8")
        remoteproc_init = (REPO_ROOT / "Documentation" / "xiaomi-venus" / "venus-remoteproc-init").read_text(encoding="utf-8")
        rootfs_build = (REPO_ROOT / "Documentation" / "xiaomi-venus" / "build-venus-rootfs.sh").read_text(encoding="utf-8")

        for cfg in (
            "CONFIG_NEW_LEDS=y",
            "CONFIG_LEDS_CLASS=y",
            "CONFIG_LEDS_CLASS_FLASH=m",
            "CONFIG_LEDS_QCOM_FLASH=m",
            "CONFIG_V4L2_FLASH_LED_CLASS=m",
        ):
            self.assertIn(cfg, defconfig)
        for dt_tok in (
            "&pm8350c_flash {",
            "led-sources = <1>;",
            "led-max-microamp = <500000>;",
            "flash-max-microamp = <1500000>;",
            "flash-max-timeout-us = <1280000>;",
        ):
            self.assertIn(dt_tok, dts)
        self.assertIn("modprobe leds_qcom_flash", remoteproc_init)
        self.assertIn("usr/local/bin/venus-camera-flash", rootfs_build)

        with tempfile.TemporaryDirectory() as td:
            root_dir = pathlib.Path(td) / "root"
            root_dir.mkdir()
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
            inst = root_dir / "usr" / "local" / "bin" / "venus-camera-flash"
            self.assertTrue(inst.is_file())
            self.assertTrue(os.access(inst, os.X_OK))

            # Standalone --src staging without repo_root must also install venus-camera-flash.
            standalone_src = pathlib.Path(td) / "standalone_src"
            standalone_root = pathlib.Path(td) / "standalone_root"
            standalone_src.mkdir()
            standalone_root.mkdir()
            shutil.copy2(REPO_ROOT / "tools" / "venus_camera_flash.py", standalone_src / "venus-camera-flash")
            shutil.copy2(REPO_ROOT / "Documentation" / "xiaomi-venus" / "venus-rootfs-sync", standalone_src / "venus-rootfs-sync")
            (standalone_src / "venus-camera-flash").chmod(0o755)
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
            standalone_inst = standalone_root / "usr" / "local" / "bin" / "venus-camera-flash"
            self.assertTrue(standalone_inst.is_file())
            self.assertTrue(os.access(standalone_inst, os.X_OK))

    def test_v4l2_verify_dry_run_and_mocked_exec(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _make_fake_flash_sysfs(td)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = vcf.main(["--sysfs-root", td, "--dry-run", "v4l2-verify", "--microamp", "100000", "--duration-ms", "10"])
            self.assertEqual(rc, 0)
            res = json.loads(buf.getvalue())
            self.assertEqual(res["subdev"], "v4l-subdev29")
            self.assertIn("intensity_torch_mode=100000,led_mode=2", " ".join(res["commands"][1]))
            self.assertIn("led_mode=0", " ".join(res["commands"][2]))

            bin_dir = pathlib.Path(td) / "bin"
            bin_dir.mkdir()
            log_path = pathlib.Path(td) / "v4l2.log"
            shim = bin_dir / "v4l2-ctl"
            shim.write_text(
                f"""#!/usr/bin/env python3
import os, sys
with open({str(log_path)!r}, "a", encoding="utf-8") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if "--list-ctrls" in sys.argv:
    sys.stdout.write(
        "led_mode 0x009c0901 (menu): min=0 max=2 value=0\\n"
        "intensity_torch_mode 0x009c0908 (int): min=10000 max=500000 step=10000 value=100000\\n"
    )
elif os.environ.get("FAIL_SET") == "1" and "--set-ctrl" in sys.argv:
    sys.exit(3)
""",
                encoding="utf-8",
            )
            shim.chmod(0o755)
            old_path = os.environ.get("PATH", "")
            os.environ["PATH"] = f"{bin_dir}:{old_path}"
            try:
                exec_res = vcf.run_v4l2_verify(td, microamp=100_000, duration_ms=5, dry_run=False)
                self.assertTrue(exec_res["has_led_mode_ctrl"])
                self.assertTrue(exec_res["has_torch_intensity_ctrl"])
                self.assertEqual(exec_res["flash_fault"], 0)
                lines = log_path.read_text(encoding="utf-8").splitlines()
                self.assertIn("intensity_torch_mode=100000,led_mode=2", lines[1])
                self.assertIn("led_mode=0", lines[2])

                os.environ["FAIL_SET"] = "1"
                try:
                    with contextlib.redirect_stderr(io.StringIO()):
                        rc_fail = vcf.main(["--sysfs-root", td, "v4l2-verify", "--microamp", "100000", "--duration-ms", "5"])
                    self.assertEqual(rc_fail, 1)
                finally:
                    os.environ.pop("FAIL_SET", None)
            finally:
                os.environ["PATH"] = old_path


if __name__ == "__main__":
    unittest.main()
