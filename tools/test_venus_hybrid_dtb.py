#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Unit and overlay-merge tests for tools/venus_hybrid_dtb.py (#62)."""

import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.dirname(os.path.realpath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import venus_hybrid_dtb as hybrid  # noqa: E402
from lemonadep_hybrid_dtb import extract_dtb0_from_vendor_boot_v3  # noqa: E402

STOCK_PARTS_DIR = os.path.expanduser(
    "~/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts"
)
STOCK_VENDOR_BOOT_B = os.path.join(STOCK_PARTS_DIR, "vendor_boot_b.img")
STOCK_DTBO_B = os.path.join(STOCK_PARTS_DIR, "dtbo_b.img")
STOCK_DTB0_SLOT_SIZE = 476052


def _extract_dtbo_entry(dtbo_path: str, index: int) -> bytes:
    with open(dtbo_path, "rb") as f:
        data = f.read()
    magic, _, _, entry_sz, entry_cnt, entries_off, _, _ = struct.unpack(">8I", data[:32])
    if magic != 0xD7B7AB1E:
        raise ValueError(f"unexpected dtbo magic: {magic:#x}")
    if index >= entry_cnt:
        raise IndexError(f"dtbo index {index} >= count {entry_cnt}")
    off = entries_off + index * entry_sz
    sz, doff = struct.unpack(">2I", data[off:off + 8])
    return data[doff:doff + sz]


def _node_text(dts: str, path: str) -> str:
    parts = [p for p in path.split("/") if p]
    pos = 0
    for idx, name in enumerate(parts):
        m = re.search(rf"^[ \t]*{re.escape(name)}\s*\{{", dts[pos:], re.M)
        if not m:
            raise KeyError(f"node not found: {path} (at {name})")
        brace = pos + m.end() - 1
        depth = 0
        end = -1
        for i in range(brace, len(dts)):
            if dts[i] == "{":
                depth += 1
            elif dts[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i + 2
                    break
        if end < 0:
            raise ValueError(f"unterminated node: {name}")
        if idx == len(parts) - 1:
            return dts[pos + m.start():end]
        pos = brace + 1
    raise KeyError(path)


class VenusHybridDtbTest(unittest.TestCase):
    @unittest.skipUnless(os.path.exists(STOCK_VENDOR_BOOT_B), "stock vendor_boot_b.img not present")
    def test_real_stock_hybrid_dtb_and_dtbo_merge(self) -> None:
        stock_dtb0 = extract_dtb0_from_vendor_boot_v3(STOCK_VENDOR_BOOT_B)
        dts = hybrid.build_hybrid_dts(stock_dtb0, hybrid.DEFAULT_BOOTARGS)

        phs = [int(m, 16) for m in re.findall(r"phandle = <(0x[0-9a-fA-F]+)>", dts)]
        self.assertEqual(len(phs), len(set(phs)), "duplicate phandle in hybrid DTS")

        # Verify thermal-zones replacement preserves phandle 0x3bf and uses THERMAL_NO_LIMIT.
        tz_blk = _node_text(dts, "/soc/thermal-zones")
        self.assertIn("phandle = <0x3bf>;", tz_blk)
        self.assertNotIn("0xfffffffe", tz_blk)
        for expected in (
            "cpu0-thermal",
            "cpu4-top-thermal",
            "cpu7-top-thermal",
            "cpu7-bottom-thermal",
            "pm8350-thermal",
            "pm8350b-thermal",
            "pm8350c-thermal",
            "pmr735a-thermal",
        ):
            self.assertIn(f"{expected} {{", tz_blk)
        self.assertNotIn("pmr735b-thermal", tz_blk)

        # Verify PMR735B and stock conflicting vadc/temp-alarm/gpio-regulator are pre-disabled.
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,spmi@c440000/qcom,pmr735b@5"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,spmi@c440000/qcom,pmk8350@0/vadc@3100"))
        adc_blk = _node_text(dts, "/soc/qcom,spmi@c440000/qcom,pmk8350@0/adc-ml@3100")
        self.assertIn("channel@403", adc_blk)
        self.assertNotIn("channel@503", adc_blk)
        self.assertNotIn("reg = <0x503>", adc_blk)

        for idx in range(4):
            self.assertIn('status = "disabled";', _node_text(dts, f"/soc/gpio-regulator@{idx}"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/display_gpio_regulator@1"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/display_panel_vddd"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,sde_rscc@af20000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,kgsl-3d0@3d00000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/kgsl-smmu@3da0000"))

        # Verify mainline MDSS, DSI0, PHY, panel, dispcc, refgen, and panel regulators.
        self.assertIn('compatible = "qcom,sm8350-dispcc";', _node_text(dts, "/soc/qcom,dispcc@af00000"))
        self.assertIn('compatible = "qcom,sm8350-refgen-regulator"', _node_text(dts, "/soc/refgen-regulator@88e7000"))
        self.assertIn('compatible = "qcom,sm8350-mmss-noc";', _node_text(dts, "/soc/interconnect@1740000"))
        self.assertIn('compatible = "qcom,sm8350-dc-noc";', _node_text(dts, "/soc/interconnect@90e0000"))
        mdss_blk = _node_text(dts, "/soc/display-subsystem-ml@ae00000")
        self.assertIn('compatible = "qcom,sm8350-mdss";', mdss_blk)
        self.assertIn("iommus = <0x28 0x820 0x402>;", mdss_blk)
        self.assertIn('compatible = "xiaomi,venus-38-08-0a";', mdss_blk)
        self.assertIn('compatible = "qcom,sm8350-dsi-phy-5nm";', mdss_blk)
        self.assertIn('gpio = <0x90 12 0>;', _node_text(dts, "/display-panel-avdd-regulator"))
        self.assertIn('gpio = <0x90 83 0>;', _node_text(dts, "/display-panel-vddd-regulator"))
        self.assertIn('gpio = <0x90 132 0>;', _node_text(dts, "/touch-avdd-regulator"))

        spi11_blk = _node_text(dts, "/soc/geniqup-ml@ac0000/spi-ml@a8c000")
        self.assertIn('compatible = "qcom,geni-spi";', spi11_blk)
        self.assertIn('compatible = "st,ftm5-spi";', spi11_blk)
        self.assertIn("touchscreen-size-x = <1440>;", spi11_blk)
        self.assertIn("touchscreen-size-y = <3200>;", spi11_blk)
        self.assertNotIn('compatible = "qcom,spi-geni";', _node_text(dts, "/soc/spi@a8c000"))

        with tempfile.TemporaryDirectory() as td:
            dts_p = os.path.join(td, "hybrid.dts")
            dtb_p = os.path.join(td, "hybrid.dtb")
            with open(dts_p, "w", encoding="utf-8") as f:
                f.write(dts)
            subprocess.check_call(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb_p, dts_p])
            self.assertLessEqual(os.path.getsize(dtb_p), STOCK_DTB0_SLOT_SIZE)

            if os.path.exists(STOCK_DTBO_B) and shutil.which("fdtoverlay"):
                dtbo_p = os.path.join(td, "dtbo31.dtbo")
                merged_p = os.path.join(td, "merged.dtb")
                with open(dtbo_p, "wb") as f:
                    f.write(_extract_dtbo_entry(STOCK_DTBO_B, 31))
                subprocess.check_call(["fdtoverlay", "-i", dtb_p, "-o", merged_p, dtbo_p])
                merged_dts = subprocess.check_output(
                    ["dtc", "-q", "-I", "dtb", "-O", "dts", merged_p]
                ).decode("utf-8")

                # Disabled status must survive dtbo_b[31] overlay merge.
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,spmi@c440000/qcom,pmr735b@5"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,spmi@c440000/qcom,pmk8350@0/vadc@3100"))
                for pmic_node in ("qcom,pm8350@1", "qcom,pm8350c@2", "qcom,pm8350b@3", "qcom,pmr735a@4"):
                    self.assertIn(
                        'status = "disabled";',
                        _node_text(merged_dts, f"/soc/qcom,spmi@c440000/{pmic_node}/qcom,temp-alarm@a00"),
                    )
                for idx in range(4):
                    self.assertIn('status = "disabled";', _node_text(merged_dts, f"/soc/gpio-regulator@{idx}"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/display_gpio_regulator@1"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/display_panel_vddd"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/touch_avddsource_vreg"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,dsi-display-primary"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,sde_rscc@af20000"))
                self.assertIn('compatible = "xiaomi,venus-38-08-0a";', _node_text(merged_dts, "/soc/display-subsystem-ml@ae00000"))
                self.assertIn('compatible = "st,ftm5-spi";', _node_text(merged_dts, "/soc/geniqup-ml@ac0000/spi-ml@a8c000"))
                self.assertNotIn('compatible = "qcom,spi-geni";', _node_text(merged_dts, "/soc/spi@a8c000"))


if __name__ == "__main__":
    unittest.main()
