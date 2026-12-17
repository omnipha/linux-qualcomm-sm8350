#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for Xiaomi Mi 11 (venus) S5K5E9 macro camera prep (#119)."""

import os
import re
import subprocess
import tempfile
import unittest

from tools import venus_s5k5e9_audit as audit

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BINDING = os.path.join(REPO_ROOT, "Documentation", "devicetree", "bindings", "media", "i2c", "samsung,s5k5e9.yaml")
DTS_FILE = os.path.join(REPO_ROOT, "arch", "arm64", "boot", "dts", "qcom", "sm8350-xiaomi-venus.dts")
DRIVER_FILE = os.path.join(REPO_ROOT, "drivers", "media", "i2c", "s5k5e9.c")
KCONFIG_FILE = os.path.join(REPO_ROOT, "drivers", "media", "i2c", "Kconfig")
MAKEFILE_FILE = os.path.join(REPO_ROOT, "drivers", "media", "i2c", "Makefile")
DEFCONFIG_FILE = os.path.join(REPO_ROOT, "arch", "arm64", "configs", "omnipha_sm8350_defconfig")

MOCK_MEDIA_TOPOLOGY = """\
- entity 1: msm_csiphy4 (2 pads, 0 links)
- entity 2: msm_csid0 (2 pads, 0 links)
- entity 3: msm_csid1 (2 pads, 0 links)
- entity 4: msm_vfe0_rdi0 (1 pad, 1 link)
- entity 5: msm_vfe1_rdi0 (1 pad, 1 link)
                device node name /dev/video4
- entity 6: s5k5e9 6-002d (1 pad, 0 links)
"""


class VenusS5k5e9PrepTest(unittest.TestCase):
    def test_binding_dts_and_driver_wiring_preserve_ov13b10(self) -> None:
        with open(BINDING, encoding="utf-8") as f:
            binding = f.read()
        self.assertIn("const: samsung,s5k5e9", binding)
        self.assertIn("const: 4 # MEDIA_BUS_TYPE_CSI2_DPHY", binding)
        self.assertIn("436800000", binding)
        for req in ("dovdd-supply", "avdd-supply", "dvdd-supply"):
            self.assertIn(req, binding)

        with open(DTS_FILE, encoding="utf-8") as f:
            dts = f.read()
        self.assertRegex(
            dts,
            r'cam_mclk4_default:\s*cam-mclk4-default-state\s*\{[^}]*pins = "gpio104";[^}]*function = "cam_mclk";',
        )
        self.assertRegex(
            dts,
            r'cam_vana_macro:\s*camera-macro-vana-regulator\s*\{[^}]*regulator-name = "camera_macro_vana_ldo";[^}]*gpio = <&tlmm 34 GPIO_ACTIVE_HIGH>;',
        )
        self.assertIn('compatible = "samsung,s5k5e9";', dts)
        self.assertIn("reg = <0x2d>;", dts)
        self.assertIn("CAM_CC_MCLK4_CLK", dts)
        self.assertIn("reset-gpios = <&tlmm 106 GPIO_ACTIVE_LOW>;", dts)
        self.assertIn("s5k5e9_ep: endpoint", dts)
        self.assertIn("csiphy4_ep: endpoint", dts)
        self.assertIn("ov13b10_ep:", dts)
        self.assertIn("csiphy3_ep:", dts)

        with open(DRIVER_FILE, encoding="utf-8") as f:
            drv = f.read()
        for token in ("0x559b", "19200000UL", "436800000ULL", "2592", "1944", "1296", "972", "640", "480"):
            self.assertIn(token, drv)

        with open(KCONFIG_FILE, encoding="utf-8") as f:
            self.assertIn("config VIDEO_S5K5E9", f.read())
        with open(MAKEFILE_FILE, encoding="utf-8") as f:
            self.assertIn("obj-$(CONFIG_VIDEO_S5K5E9) += s5k5e9.o", f.read())
        with open(DEFCONFIG_FILE, encoding="utf-8") as f:
            self.assertIn("CONFIG_VIDEO_S5K5E9=m", f.read())

    def test_audit_sysfs_and_media_pipeline_generation(self) -> None:
        with tempfile.TemporaryDirectory() as sys_root:
            for idx, name in enumerate(("pm8008i_l5", "pm8008i_l2", "camera_macro_vana_ldo")):
                rdir = os.path.join(sys_root, "class", "regulator", f"regulator.{idx}")
                os.makedirs(rdir)
                with open(os.path.join(rdir, "name"), "w", encoding="utf-8") as f:
                    f.write(f"{name}\n")
            idir = os.path.join(sys_root, "class", "i2c-adapter", "i2c-6")
            os.makedirs(idir)
            with open(os.path.join(idir, "name"), "w", encoding="utf-8") as f:
                f.write("Qualcomm-CCI\n")

            res = audit.run_audit(sys_root=sys_root, media_text=MOCK_MEDIA_TOPOLOGY)
            self.assertEqual(res.missing_regulators, [])
            self.assertEqual(res.i2c_adapters, ["i2c-6:Qualcomm-CCI"])
            self.assertEqual(res.sensor_entity, "s5k5e9 6-002d")
            self.assertEqual(res.csiphy4_entity, "msm_csiphy4")
            self.assertEqual(res.csid_entity, "msm_csid1")
            self.assertEqual(res.vfe_entity, "msm_vfe1_rdi0")
            self.assertEqual(res.vfe_video_node, "/dev/video4")

            cmds = audit.build_pipeline_commands(
                media_dev="/dev/media0",
                sensor_entity=res.sensor_entity,
                csiphy=res.csiphy4_entity,
                csid=res.csid_entity,
                vfe=res.vfe_entity,
                video_dev=res.vfe_video_node,
            )
            self.assertEqual(len(cmds), 6)
            self.assertIn("'s5k5e9 6-002d':0->'msm_csiphy4':0[1]", " ".join(cmds[0]))
            self.assertIn("'msm_csiphy4':1->'msm_csid1':0[1]", " ".join(cmds[0]))
            self.assertIn("'msm_csid1':1->'msm_vfe1_rdi0':0[1]", " ".join(cmds[0]))
            self.assertIn("width=2592,height=1944,pixelformat=pgAA", " ".join(cmds[5]))

    def test_cli_dry_run_exits_zero(self) -> None:
        proc = subprocess.run(
            ["python3", "-m", "tools.venus_s5k5e9_audit", "--sys-root", "/nonexistent", "--dry-run"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("SGRBG10_1X10/2592x1944", proc.stdout)
        self.assertIn("CMD: media-ctl -d /dev/media0 -l", proc.stdout)
        self.assertIn("PREVIEW_CMD: gst-launch-1.0", proc.stdout)

        proc_preview = subprocess.run(
            ["python3", "-m", "tools.venus_s5k5e9_audit", "--sys-root", "/nonexistent", "--mode", "1296x972", "--dry-run"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("SGRBG10_1X10/1296x972", proc_preview.stdout)
        self.assertIn("width=1296,height=972,pixelformat=pgAA", proc_preview.stdout)
        self.assertIn("RAW10_MIN_FRAME_BYTES: 1574640", proc_preview.stdout)

    def test_topology_skips_busy_csid_vfe_and_validates_raw10_size(self) -> None:
        busy_topo = """\
- entity 1: msm_csiphy3 (2 pads, 1 link)
            -> "msm_csid1":0 [ENABLED]
- entity 2: msm_csiphy4 (2 pads, 0 links)
- entity 3: msm_csid1 (2 pads, 2 links)
            <- "msm_csiphy3":1 [ENABLED]
            -> "msm_vfe1_rdi0":0 [ENABLED]
- entity 4: msm_csid2 (2 pads, 0 links)
- entity 5: msm_vfe1_rdi0 (1 pad, 1 link)
            device node name /dev/video1
            <- "msm_csid1":1 [ENABLED]
- entity 6: msm_vfe2_rdi0 (1 pad, 0 links)
            device node name /dev/video2
- entity 7: s5k5e9 6-002d (1 pad, 0 links)
"""
        sensor, csiphy4, csid, vfe, vdev = audit.parse_media_topology(busy_topo)
        self.assertEqual((sensor, csiphy4, csid, vfe, vdev), ("s5k5e9 6-002d", "msm_csiphy4", "msm_csid2", "msm_vfe2_rdi0", "/dev/video2"))
        self.assertEqual(audit.expected_raw10_frame_bytes(2592, 1944), 6298560)
        self.assertEqual(audit.expected_raw10_frame_bytes(640, 480), 384000)
        with self.assertRaises(ValueError):
            audit.expected_raw10_frame_bytes(0, 480)

    def test_cli_execute_validates_raw10_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bin_dir = os.path.join(td, "bin")
            os.makedirs(bin_dir)
            raw_ok = os.path.join(td, "ok.raw")
            with open(os.path.join(bin_dir, "media-ctl"), "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(bin_dir, "media-ctl"), 0o755)
            with open(os.path.join(bin_dir, "v4l2-ctl"), "w", encoding="utf-8") as f:
                f.write(
                    "#!/bin/sh\n"
                    "out=''\n"
                    "for a in \"$@\"; do case \"$a\" in --stream-to=*) out=\"${a#--stream-to=}\" ;; esac; done\n"
                    "truncate -s 384000 \"$out\"\n"
                )
            os.chmod(os.path.join(bin_dir, "v4l2-ctl"), 0o755)
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")
            proc = subprocess.run(
                [
                    "python3", "-m", "tools.venus_s5k5e9_audit",
                    "--sys-root", "/nonexistent", "--mode", "640x480",
                    "--out-raw", raw_ok, "--frame-count", "1", "--execute",
                ],
                cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=True,
            )
            self.assertIn("CAPTURED:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
