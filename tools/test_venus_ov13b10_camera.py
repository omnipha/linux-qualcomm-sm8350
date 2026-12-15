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
                ("setup", ["--mode", "photo"]),
                ("photo", ["--out", str(png_path)]),
                ("preview", ["--frames", "5"]),
            ):
                out = subprocess.check_output(
                    ["python3", str(CLI_SCRIPT), "--media-ctl-dump", str(dump_path), "--dry-run", subcmd, *extra],
                    text=True,
                )
                self.assertIn("ov13b10 7-0036", out)
                if subcmd == "setup":
                    self.assertIn("pixelformat=pgAA", out)
                    self.assertIn('"/dev/video0"', out)


if __name__ == "__main__":
    unittest.main()
