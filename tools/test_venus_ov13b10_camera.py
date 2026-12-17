# SPDX-License-Identifier: BSD-3-Clause
"""Host-side unit tests for the OV13B10 camera pipeline artifacts (#121)."""

import os
import pathlib
import shutil
import struct
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DECODER_SRC = REPO_ROOT / "tools" / "venus_raw10_decode.c"
CLI_SCRIPT = REPO_ROOT / "tools" / "venus-ov13b10-camera"

SAMPLE_MEDIA_CTL = """Media controller API version 7.3.8

- entity 1: ov13b10 7-0036 (1 pad, 1 link, 0 routes)
            type V4L2 subdev subtype Sensor flags 0
            device node name /dev/v4l-subdev28
\tpad0: Source
\t\t[stream:0 fmt:SGRBG10_1X10/4208x3120]
\t\t-> "msm_csiphy3":0 []

- entity 2: msm_csiphy3 (2 pads, 6 links, 0 routes)
            type V4L2 subdev subtype Unknown flags 0
            device node name /dev/v4l-subdev3
\tpad0: Sink
\t\t<- "ov13b10 7-0036":0 []
\tpad1: Source
\t\t-> "msm_csid0":0 []

- entity 3: msm_csid0 (2 pads, 8 links, 0 routes)
            type V4L2 subdev subtype Unknown flags 0
            device node name /dev/v4l-subdev4
\tpad0: Sink
\t\t<- "msm_csiphy3":1 []
\tpad1: Source
\t\t-> "msm_vfe0_rdi0":0 []

- entity 4: msm_vfe0_rdi0 (2 pads, 4 links, 0 routes)
            type V4L2 subdev subtype Unknown flags 0
            device node name /dev/v4l-subdev9
\tpad0: Sink
\t\t<- "msm_csid0":1 []
\tpad1: Source
\t\t-> "msm_vfe0_video0":0 []

- entity 5: msm_vfe0_video0 (1 pad, 1 link, 0 routes)
            type Node subtype V4L flags 0
            device node name /dev/video0
\tpad0: Sink
\t\t<- "msm_vfe0_rdi0":1 []
"""


def pack_grbg10p(width: int, height: int, stride: int) -> bytes:
    """Create a synthetic SGRBG10P frame (upper=red, middle=green, lower=blue)."""
    buf = bytearray(stride * height)
    for y in range(height):
        row = []
        for x in range(width):
            val = 64
            if y < height // 3 and (y & 1) == 0 and (x & 1) == 1:
                val = 900
            elif height // 3 <= y < (2 * height) // 3 and ((y ^ x) & 1) == 0:
                val = 900
            elif y >= (2 * height) // 3 and (y & 1) == 1 and (x & 1) == 0:
                val = 900
            row.append(val)
        off = y * stride
        for x in range(0, width, 4):
            p0, p1, p2, p3 = row[x : x + 4]
            buf[off + 0] = p0 >> 2
            buf[off + 1] = p1 >> 2
            buf[off + 2] = p2 >> 2
            buf[off + 3] = p3 >> 2
            buf[off + 4] = ((p0 & 3) << 0) | ((p1 & 3) << 2) | ((p2 & 3) << 4) | ((p3 & 3) << 6)
            off += 5
    return bytes(buf)


class VenusOv13b10CameraTest(unittest.TestCase):
    def test_raw10_decode_and_cli_dry_run(self) -> None:
        cc = shutil.which("clang") or shutil.which("gcc")
        self.assertIsNotNone(cc, "host C compiler required")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            dec_bin = tmp_p / "venus-raw10-decode"
            subprocess.run(
                [cc, "-O2", "-Wall", "-Wextra", "-Werror", str(DECODER_SRC), "-lm", "-o", str(dec_bin)],
                check=True,
            )
            res = subprocess.run([str(dec_bin), "--self-test"], capture_output=True, text=True, check=True)
            self.assertIn("self-test PASS", res.stdout)

            if shutil.which("aarch64-linux-gnu-gcc") and shutil.which("qemu-aarch64"):
                arm_bin = tmp_p / "venus-raw10-decode-arm64"
                subprocess.run(
                    [
                        "aarch64-linux-gnu-gcc",
                        "-static",
                        "-O2",
                        "-Wall",
                        "-Wextra",
                        "-Werror",
                        str(DECODER_SRC),
                        "-lm",
                        "-o",
                        str(arm_bin),
                    ],
                    check=True,
                )
                arm_res = subprocess.run(
                    ["qemu-aarch64", str(arm_bin), "--self-test"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertIn("self-test PASS", arm_res.stdout)

            # Decode synthetic 64x48 stride-96 pgAA frame -> PPM and PNG.
            raw_path = tmp_p / "sample.raw"
            ppm_path = tmp_p / "sample.ppm"
            png_path = tmp_p / "sample.png"
            raw_path.write_bytes(pack_grbg10p(64, 48, 96))
            subprocess.run(
                [
                    str(dec_bin),
                    "--input",
                    str(raw_path),
                    "--output",
                    str(ppm_path),
                    "--width",
                    "64",
                    "--height",
                    "48",
                    "--stride",
                    "96",
                ],
                check=True,
            )
            ppm_data = ppm_path.read_bytes()
            self.assertTrue(ppm_data.startswith(b"P6\n64 48\n255\n"))
            # Default --black-level 64 removes pedestal so G/B channels inside the red bar are 0.
            ppm_body = ppm_data.split(b"\n255\n", 1)[1]
            r_px = (4 * 64 + 16) * 3
            self.assertEqual(ppm_body[r_px + 1], 0)
            self.assertEqual(ppm_body[r_px + 2], 0)

            ppm_no_bl = tmp_p / "sample-bl0.ppm"
            subprocess.run(
                [
                    str(dec_bin),
                    "--input",
                    str(raw_path),
                    "--output",
                    str(ppm_no_bl),
                    "--width",
                    "64",
                    "--height",
                    "48",
                    "--stride",
                    "96",
                    "--black-level",
                    "0",
                ],
                check=True,
            )
            bl0_body = ppm_no_bl.read_bytes().split(b"\n255\n", 1)[1]
            self.assertGreater(bl0_body[r_px + 2], 40)

            import importlib.machinery
            import importlib.util
            import sys
            loader = importlib.machinery.SourceFileLoader("venus_cam_cli", str(CLI_SCRIPT))
            spec = importlib.util.spec_from_loader("venus_cam_cli", loader)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["venus_cam_cli"] = mod
            loader.exec_module(mod)
            mod.write_png_from_ppm(str(ppm_path), str(png_path))
            png_data = png_path.read_bytes()
            self.assertTrue(png_data.startswith(b"\x89PNG\r\n\x1a\n"))
            w, h = struct.unpack(">II", png_data[16:24])
            self.assertEqual((w, h), (64, 48))

            dump_path = tmp_p / "media-ctl.txt"
            dump_path.write_text(SAMPLE_MEDIA_CTL, encoding="utf-8")
            for subcmd, extra in (
                ("setup", ["--mode", "photo", "--test-pattern", "1"]),
                ("photo", ["--out", str(png_path), "--rotate", "90", "--auto-exposure"]),
                ("preview", ["--frames", "5", "--fps", "30", "--rotate", "90"]),
            ):
                out = subprocess.check_output(
                    ["python3", str(CLI_SCRIPT), "--media-ctl-dump", str(dump_path), "--dry-run", subcmd, *extra],
                    text=True,
                )
                self.assertIn("ov13b10 7-0036", out)
                if subcmd == "setup":
                    self.assertIn("pixelformat=pgAA", out)
                    self.assertIn("field:none", out)
                    self.assertIn("test_pattern=1", out)
                    self.assertIn('"/dev/video0"', out)
                elif subcmd == "photo":
                    self.assertIn("auto-exposure meter", out)
                elif subcmd == "preview":
                    self.assertIn("2104x1560@30fps", out)

            bounds = mod.parse_ctrl_bounds(
                "exposure 0x00980911 (int)    : min=4 max=3280 step=1 default=1600 value=400\n"
                "analogue_gain 0x009e0903 (int)    : min=16 max=248 step=1 default=16 value=16\n"
            )
            self.assertEqual(bounds["exposure"], (4, 3280, 400))
            self.assertEqual(bounds["analogue_gain"], (16, 248, 16))
            self.assertAlmostEqual(mod.parse_decode_mean_luma("frame=0 width=64 height=48 mean_luma=128.5 min=64 max=900\n"), 128.5)
            nx_e, nx_g, done = mod.compute_ae_step(400, 4, 3280, 16, 16, 248, 128.5, target_luma=320.0)
            self.assertFalse(done)
            self.assertGreater(nx_e, 400)
            self.assertEqual(nx_g, 16)
            _, _, done_ok = mod.compute_ae_step(1600, 4, 3280, 16, 16, 248, 315.0, target_luma=320.0)
            self.assertTrue(done_ok)

            # Rotate 64x48 PPM by 90 deg -> 48x64 PNG
            rot_png = tmp_p / "sample-rot90.png"
            mod.write_png_from_ppm(str(ppm_path), str(rot_png), rotate_deg=90)
            rot_data = rot_png.read_bytes()
            self.assertTrue(rot_data.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", rot_data[16:24]), (48, 64))

            # Reject non-numeric or out-of-range CLI parameters cleanly.
            for bad_dec_args in (
                ["--input", str(raw_path), "--output", str(ppm_path), "--width", "64", "--height", "48", "--black-level", "abc"],
                ["--input", str(raw_path), "--output", str(ppm_path), "--width", "64", "--height", "48", "--black-level", "600"],
                ["--input", str(raw_path), "--output", str(ppm_path), "--width", "-1", "--height", "48"],
            ):
                bad_res = subprocess.run([str(dec_bin), *bad_dec_args], capture_output=True, text=True)
                self.assertNotEqual(bad_res.returncode, 0, bad_dec_args)

            for bad_cli_args in (
                ["photo", "--out", str(png_path), "--settle-frames", "0"],
                ["photo", "--out", str(png_path), "--black-level", "600"],
                ["photo", "--out", str(png_path), "--target-luma", "0"],
                ["preview", "--frames", "-1"],
                ["preview", "--fps", "0"],
            ):
                bad_cli = subprocess.run(
                    ["python3", str(CLI_SCRIPT), "--media-ctl-dump", str(dump_path), "--dry-run", *bad_cli_args],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(bad_cli.returncode, 2, bad_cli_args)

            # Multi-frame --raw-rgb --stats streaming + invalid stride check
            raw_two = tmp_p / "two.raw"
            raw_one = pack_grbg10p(64, 48, 96)
            raw_two.write_bytes(raw_one + raw_one)
            stream_res = subprocess.run(
                [
                    str(dec_bin),
                    "--input",
                    str(raw_two),
                    "--output",
                    "-",
                    "--width",
                    "64",
                    "--height",
                    "48",
                    "--stride",
                    "96",
                    "--raw-rgb",
                    "--stats",
                ],
                capture_output=True,
                check=True,
            )
            self.assertEqual(len(stream_res.stdout), 2 * 64 * 48 * 3)
            self.assertIn(b"frame=0 width=64 height=48", stream_res.stderr)
            self.assertIn(b"frame=1 width=64 height=48", stream_res.stderr)
            bad_stride = subprocess.run(
                [
                    str(dec_bin),
                    "--input",
                    str(raw_one),
                    "--output",
                    str(ppm_path),
                    "--width",
                    "64",
                    "--height",
                    "48",
                    "--stride",
                    "40",
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(bad_stride.returncode, 0)
            self.assertIn("too small", bad_stride.stderr)

    def test_mocked_pipeline_execution_and_failure_propagation(self) -> None:
        cc = shutil.which("clang") or shutil.which("gcc")
        self.assertIsNotNone(cc, "host C compiler required")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            dec_bin = tmp_p / "venus-raw10-decode"
            subprocess.run(
                [cc, "-O2", "-Wall", "-Wextra", "-Werror", str(DECODER_SRC), "-lm", "-o", str(dec_bin)],
                check=True,
            )

            bin_dir = tmp_p / "bin"
            bin_dir.mkdir()
            dump_path = tmp_p / "media-ctl.txt"
            dump_path.write_text(SAMPLE_MEDIA_CTL, encoding="utf-8")
            log_path = tmp_p / "cmds.log"

            media_shim = bin_dir / "media-ctl"
            media_shim.write_text(
                f"""#!/usr/bin/env python3
import pathlib, sys
with open({str(log_path)!r}, "a", encoding="utf-8") as f:
    f.write("media-ctl " + " ".join(sys.argv[1:]) + "\\n")
if "-p" in sys.argv:
    sys.stdout.write(pathlib.Path({str(dump_path)!r}).read_text(encoding="utf-8"))
""",
                encoding="utf-8",
            )
            media_shim.chmod(0o755)

            v4l_shim = bin_dir / "v4l2-ctl"
            v4l_shim.write_text(
                f"""#!/usr/bin/env python3
import os, sys
with open({str(log_path)!r}, "a", encoding="utf-8") as f:
    f.write("v4l2-ctl " + " ".join(sys.argv[1:]) + "\\n")
if os.environ.get("FAIL_STREAM") == "1" and any(a.startswith("--stream-mmap") for a in sys.argv):
    sys.stderr.write("VIDIOC_STREAMON returned -1 (Broken pipe)\\n")
    sys.exit(1)
fmt = next((a for a in sys.argv if a.startswith("width=")), "")
if "--list-ctrls" in sys.argv:
    sys.stdout.write(
        "exposure 0x00980911 (int)    : min=4 max=3280 step=1 default=1600 value=200\\n"
        "analogue_gain 0x009e0903 (int)    : min=16 max=248 step=1 default=16 value=16\\n"
    )
elif "--get-fmt-video" in sys.argv:
    sys.stdout.write("\\tWidth/Height      : 4208/3120\\n\\tPixel Format      : 'pgAA'\\n\\tBytes per Line    : 5264\\n")
elif any(a.startswith("--stream-to=") for a in sys.argv):
    out_arg = next(a for a in sys.argv if a.startswith("--stream-to=")).split("=", 1)[1]
    cnt_arg = next((a for a in sys.argv if a.startswith("--stream-count=")), "--stream-count=1")
    count = int(cnt_arg.split("=", 1)[1])
    w, h = (4208, 3120) if os.environ.get("FAKE_MODE") == "photo" else (2104, 1560)
    stride = ((w * 5) // 4 + 15) & ~15
    frame = b"\\x40" * (stride * h)
    if out_arg == "-":
        for _ in range(count):
            sys.stdout.buffer.write(frame)
        sys.stdout.buffer.flush()
    else:
        with open(out_arg, "wb") as f:
            for _ in range(count):
                f.write(frame)
""",
                encoding="utf-8",
            )
            v4l_shim.chmod(0o755)

            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}:{env['PATH']}"

            photo_png = tmp_p / "photo.png"
            raw_keep = tmp_p / "kept.raw"
            photo_env = {**env, "FAKE_MODE": "photo"}
            res_photo = subprocess.run(
                [
                    "python3",
                    str(CLI_SCRIPT),
                    "--decoder",
                    str(dec_bin),
                    "photo",
                    "--settle-frames",
                    "2",
                    "--raw",
                    str(raw_keep),
                    "--out",
                    str(photo_png),
                ],
                env=photo_env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Saved 4208x3120 (rotate=0) photo", res_photo.stdout)
            self.assertEqual(raw_keep.stat().st_size, 5264 * 3120)
            png_bytes = photo_png.read_bytes()
            self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", png_bytes[16:24]), (4208, 3120))

            ae_png = tmp_p / "ae-photo.png"
            res_ae = subprocess.run(
                [
                    "python3",
                    str(CLI_SCRIPT),
                    "--decoder",
                    str(dec_bin),
                    "photo",
                    "--auto-exposure",
                    "--target-luma",
                    "420",
                    "--settle-frames",
                    "1",
                    "--out",
                    str(ae_png),
                ],
                env=photo_env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Auto-exposure settled exposure=", res_ae.stdout)
            self.assertIn("exposure=", log_path.read_text(encoding="utf-8"))

            prev_env = {**env, "FAKE_MODE": "preview"}
            # Replace v4l2-ctl --get-fmt-video response width/stride for preview (2640) via wrapper behavior
            v4l_shim.write_text(
                v4l_shim.read_text(encoding="utf-8").replace(
                    "\\tWidth/Height      : 4208/3120\\n\\tPixel Format      : 'pgAA'\\n\\tBytes per Line    : 5264\\n",
                    "\\tWidth/Height      : 2104/1560\\n\\tPixel Format      : 'pgAA'\\n\\tBytes per Line    : 2640\\n",
                ),
                encoding="utf-8",
            )
            res_prev = subprocess.run(
                ["python3", str(CLI_SCRIPT), "--decoder", str(dec_bin), "preview", "--frames", "2"],
                env=prev_env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Preview streamed 2 decoded 2104x1560 RGB frames", res_prev.stdout)

            fail_env = {**prev_env, "FAIL_STREAM": "1"}
            res_fail = subprocess.run(
                ["python3", str(CLI_SCRIPT), "--decoder", str(dec_bin), "preview", "--frames", "2"],
                env=fail_env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res_fail.returncode, 0)

    def test_dts_defconfig_and_rootfs_contract(self) -> None:
        defconfig = (REPO_ROOT / "arch" / "arm64" / "configs" / "omnipha_sm8350_defconfig").read_text(encoding="utf-8")
        dts = (REPO_ROOT / "arch" / "arm64" / "boot" / "dts" / "qcom" / "sm8350-xiaomi-venus.dts").read_text(encoding="utf-8")
        rootfs_build = (REPO_ROOT / "Documentation" / "xiaomi-venus" / "build-venus-rootfs.sh").read_text(encoding="utf-8")
        rootfs_sync = (REPO_ROOT / "Documentation" / "xiaomi-venus" / "venus-rootfs-sync").read_text(encoding="utf-8")

        self.assertIn("CONFIG_VIDEO_QCOM_CAMSS=m", defconfig)
        self.assertIn("CONFIG_VIDEO_OV13B10=m", defconfig)
        for token in (
            'compatible = "ovti,ov13b10";',
            "rotation = <90>;",
            "link-frequencies = /bits/ 64 <560000000>;",
            "remote-endpoint = <&csiphy3_ep>;",
        ):
            self.assertIn(token, dts)

        for token in (
            "v4l-utils",
            "gstreamer1.0-tools",
            "gstreamer1.0-plugins-good",
            "gstreamer1.0-plugins-bad",
            "usr/bin/media-ctl",
            "usr/bin/v4l2-ctl",
            "usr/bin/gst-launch-1.0",
            "usr/local/bin/venus-raw10-decode",
            "usr/local/bin/venus-ov13b10-camera",
        ):
            self.assertIn(token, rootfs_build)
        self.assertIn("venus-raw10-decode", rootfs_sync)
        self.assertIn("venus-ov13b10-camera", rootfs_sync)

        # Verify venus-rootfs-sync installs both camera binaries cleanly into a staged root.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            src_dir = tmp_p / "src"
            root_dir = tmp_p / "root"
            src_dir.mkdir()
            root_dir.mkdir()
            dummy_dec = src_dir / "venus-raw10-decode"
            dummy_dec.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            dummy_dec.chmod(0o755)
            shutil.copy2(CLI_SCRIPT, src_dir / "venus-ov13b10-camera")
            shutil.copy2(REPO_ROOT / "Documentation" / "xiaomi-venus" / "venus-rootfs-sync", src_dir / "venus-rootfs-sync")
            subprocess.run(
                ["sh", str(src_dir / "venus-rootfs-sync"), "--root", str(root_dir), "--src", str(src_dir)],
                check=True,
                capture_output=True,
            )
            for rel in ("usr/local/bin/venus-raw10-decode", "usr/local/bin/venus-ov13b10-camera"):
                inst = root_dir / rel
                self.assertTrue(inst.is_file(), f"missing {rel}")
                self.assertTrue(os.access(inst, os.X_OK), f"not executable: {rel}")

    def test_cli_argument_validation_errors(self) -> None:
        bad_invocations = (
            ["photo", "--black-level", "512"],
            ["photo", "--target-luma", "0"],
            ["photo", "--settle-frames", "0"],
            ["preview", "--fps", "0"],
        )
        for sub_args in bad_invocations:
            res = subprocess.run(
                ["python3", str(CLI_SCRIPT), *sub_args],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res.returncode, 0, f"expected failure for {sub_args}")


if __name__ == "__main__":
    unittest.main()
