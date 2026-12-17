#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for Xiaomi Mi 11 (venus) S5K3T2 front camera (#120)."""

import os
import re
import subprocess
import tempfile
import unittest

from tools import venus_s5k3t2_audit as audit

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DEFCONFIG = os.path.join(REPO_ROOT, "arch", "arm64", "configs", "omnipha_sm8350_defconfig")
DTS_FILE = os.path.join(REPO_ROOT, "arch", "arm64", "boot", "dts", "qcom", "sm8350-xiaomi-venus.dts")
BINDING = os.path.join(REPO_ROOT, "Documentation", "devicetree", "bindings", "media", "i2c", "samsung,s5k3t2.yaml")

MOCK_MEDIA_TOPOLOGY = """\
- entity 1: msm_csiphy5 (2 pads, 0 links)
- entity 2: msm_csid0 (2 pads, 0 links)
- entity 3: msm_csid1 (2 pads, 0 links)
- entity 4: msm_vfe0_rdi0 (1 pad, 1 link)
- entity 5: msm_vfe1_rdi0 (1 pad, 1 link)
                device node name /dev/video5
- entity 6: s5k3t2 4-0010 (1 pad, 0 links)
"""


class VenusS5k3t2PrepTest(unittest.TestCase):
    def test_defconfig_dts_and_binding_wire_s5k3t2_front_camera(self) -> None:
        with open(DEFCONFIG, encoding="utf-8") as f:
            cfg = f.read()
        self.assertRegex(cfg, r"(?m)^CONFIG_VIDEO_S5K3T2=m$")

        with open(BINDING, encoding="utf-8") as f:
            binding = f.read()
        self.assertIn("const: samsung,s5k3t2", binding)

        with open(DTS_FILE, encoding="utf-8") as f:
            dts = f.read()
        self.assertRegex(
            dts,
            r'&cci0_i2c0\s*\{[^}]*camera@10\s*\{[^}]*compatible = "samsung,s5k3t2";[^}]*reg = <0x10>;',
        )
        self.assertRegex(dts, r'reset-gpios = <&tlmm 17 GPIO_ACTIVE_LOW>;')
        self.assertRegex(dts, r'vdda-supply = <&cam_vana_front>;')
        self.assertRegex(dts, r'vddd-supply = <&cam_vdig_front>;')
        self.assertRegex(dts, r'vddio-supply = <&pm8008i_l5>;')
        self.assertRegex(
            dts,
            r'port@5\s*\{[^}]*csiphy5_ep:\s*endpoint\s*\{[^}]*bus-type = <MEDIA_BUS_TYPE_CSI2_DPHY>;[^}]*'
            r'clock-lanes = <7>;[^}]*data-lanes = <0 1 2 3>;[^}]*remote-endpoint = <&s5k3t2_ep>;',
        )
        self.assertIn("ov13b10_ep:", dts)

        with open(os.path.join(REPO_ROOT, "drivers", "media", "i2c", "s5k3t2.c"), encoding="utf-8") as f:
            drv = f.read()
        self.assertIn("if (!ep)\n\t\treturn -EINVAL;", drv)

    def test_audit_sysfs_and_media_pipeline_generation(self) -> None:
        with tempfile.TemporaryDirectory() as sys_root:
            for idx, name in enumerate(("pm8008i_l5", "camera_front_vdig_ldo", "camera_front_vana_ldo")):
                rdir = os.path.join(sys_root, "class", "regulator", f"regulator.{idx}")
                os.makedirs(rdir)
                with open(os.path.join(rdir, "name"), "w", encoding="utf-8") as f:
                    f.write(f"{name}\n")
            idir = os.path.join(sys_root, "class", "i2c-adapter", "i2c-4")
            os.makedirs(idir)
            with open(os.path.join(idir, "name"), "w", encoding="utf-8") as f:
                f.write("Qualcomm-CCI\n")

            res = audit.run_audit(sys_root=sys_root, media_text=MOCK_MEDIA_TOPOLOGY)
            self.assertEqual(res.missing_regulators, [])
            self.assertEqual(res.i2c_adapters, ["i2c-4:Qualcomm-CCI"])
            self.assertEqual(res.sensor_entity, "s5k3t2 4-0010")
            self.assertEqual(res.csiphy5_entity, "msm_csiphy5")
            self.assertEqual(res.csid_entity, "msm_csid1")
            self.assertEqual(res.vfe_entity, "msm_vfe1_rdi0")
            self.assertEqual(res.vfe_video_node, "/dev/video5")

            cmds = audit.build_pipeline_commands(
                media_dev="/dev/media0",
                sensor_entity=res.sensor_entity,
                csiphy=res.csiphy5_entity,
                csid=res.csid_entity,
                vfe=res.vfe_entity,
                video_dev=res.vfe_video_node,
                mode="5184x3880",
            )
            self.assertIn("'s5k3t2 4-0010':0->'msm_csiphy5':0[1]", " ".join(cmds[0]))
            self.assertIn("SGRBG10_1X10/5184x3880", " ".join(cmds[1]))
            self.assertIn("width=5184,height=3880,pixelformat=pgAA", " ".join(cmds[5]))

            preview = audit.build_preview_command(video_dev=res.vfe_video_node, mode="2592x1940")
            self.assertIn("device=/dev/video5", " ".join(preview))
            self.assertIn("video/x-bayer,format=grbg,width=2592,height=1940", " ".join(preview))

    def test_cli_dry_run_exits_zero(self) -> None:
        proc = subprocess.run(
            ["python3", "-m", "tools.venus_s5k3t2_audit", "--sys-root", "/nonexistent", "--mode", "2592x1940", "--dry-run"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("SGRBG10_1X10/2592x1940", proc.stdout)
        self.assertIn("RAW10_MIN_FRAME_BYTES: 6285600", proc.stdout)
        self.assertIn("CMD: media-ctl -d /dev/media0 -l", proc.stdout)
        self.assertIn("PREVIEW_CMD: gst-launch-1.0 -e v4l2src device=/dev/video1", proc.stdout)

    def test_topology_skips_busy_csid_vfe_and_validates_raw10_size(self) -> None:
        busy_topo = """\
- entity 1: msm_csiphy3 (2 pads, 1 link)
            -> "msm_csid1":0 [ENABLED]
- entity 2: msm_csiphy5 (2 pads, 0 links)
- entity 3: msm_csid1 (2 pads, 2 links)
            <- "msm_csiphy3":1 [ENABLED]
            -> "msm_vfe1_rdi0":0 [ENABLED]
- entity 4: msm_csid2 (2 pads, 0 links)
- entity 5: msm_vfe1_rdi0 (1 pad, 1 link)
            device node name /dev/video1
            <- "msm_csid1":1 [ENABLED]
- entity 6: msm_vfe2_rdi0 (1 pad, 0 links)
            device node name /dev/video2
- entity 7: s5k3t2 4-0010 (1 pad, 0 links)
"""
        self.assertEqual(
            audit.parse_media_topology(busy_topo),
            ("s5k3t2 4-0010", "msm_csiphy5", "msm_csid2", "msm_vfe2_rdi0", "/dev/video2"),
        )
        self.assertEqual(audit.expected_raw10_frame_bytes(2592, 1940), 6285600)
        self.assertEqual(audit.expected_raw10_frame_bytes(5184, 3880), 25142400)
        self.assertEqual(audit.expected_raw10_frame_bytes(1280, 720), 1152000)
        with self.assertRaises(ValueError):
            audit.expected_raw10_frame_bytes(0, 720)

    def test_cli_execute_fails_cleanly_without_device(self) -> None:
        proc = subprocess.run(
            ["python3", "-m", "tools.venus_s5k3t2_audit", "--sys-root", "/nonexistent", "--media-dev", "/dev/nonexistent", "--execute"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ERROR: missing expected regulators", proc.stderr)

    def test_execute_pipeline_validates_raw10_bytes_and_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bin_dir = os.path.join(td, "bin")
            os.makedirs(bin_dir)
            for name in ("media-ctl", "v4l2-ctl"):
                p = os.path.join(bin_dir, name)
                with open(p, "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\nexit 0\n")
                os.chmod(p, 0o755)
            old_path = os.environ.get("PATH", "")
            os.environ["PATH"] = f"{bin_dir}:{old_path}"
            try:
                raw_path = os.path.join(td, "s5k3t2.raw")
                with open(os.path.join(bin_dir, "v4l2-ctl"), "w", encoding="utf-8") as f:
                    f.write(f'#!/bin/sh\ntruncate -s 1152000 "{raw_path}"\n')
                os.chmod(os.path.join(bin_dir, "v4l2-ctl"), 0o755)
                cmds = audit.build_pipeline_commands(
                    "/dev/media0", "s5k3t2 4-0010", mode="1280x720", out_raw=raw_path, frame_count=1
                )
                self.assertEqual(audit.execute_pipeline(cmds, raw_path, min_frame_bytes=1152000), 1152000)
                with self.assertRaises(RuntimeError):
                    audit.execute_pipeline(cmds, raw_path, min_frame_bytes=6285600)
            finally:
                os.environ["PATH"] = old_path


if __name__ == "__main__":
    unittest.main()
