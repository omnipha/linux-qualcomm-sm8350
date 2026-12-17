#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression checks for #118 Samsung S5KHMX main-camera staging."""

import os
import re
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DEFCONFIG = os.path.join(REPO_ROOT, "arch", "arm64", "configs", "omnipha_sm8350_defconfig")
DTS = os.path.join(REPO_ROOT, "arch", "arm64", "boot", "dts", "qcom", "sm8350-xiaomi-venus.dts")
BINDING = os.path.join(REPO_ROOT, "Documentation", "devicetree", "bindings", "media", "i2c", "samsung,s5khmx.yaml")
DRIVER = os.path.join(REPO_ROOT, "drivers", "media", "i2c", "s5khmx.c")
CSID = os.path.join(REPO_ROOT, "drivers", "media", "platform", "qcom", "camss", "camss-csid-680.c")


class VenusS5khmxTest(unittest.TestCase):
    def test_defconfig_and_binding_wire_s5khmx_cphy(self) -> None:
        with open(DEFCONFIG, encoding="utf-8") as f:
            defcfg = f.read()
        self.assertIn("CONFIG_VIDEO_S5KHMX=m", defcfg)
        self.assertIn("CONFIG_VIDEO_QCOM_CAMSS=m", defcfg)

        with open(BINDING, encoding="utf-8") as f:
            yaml_txt = f.read()
        self.assertIn("const: samsung,s5khmx", yaml_txt)
        self.assertIn("const: 1 # MEDIA_BUS_TYPE_CSI2_CPHY", yaml_txt)

    def test_dts_wires_s5khmx_csiphy2_cphy_preserving_ov13b10(self) -> None:
        with open(DTS, encoding="utf-8") as f:
            dts = f.read()
        self.assertRegex(
            dts,
            r"&cci0_i2c1\s*\{[^}]*camera@3d\s*\{[^}]*compatible = \"samsung,s5khmx\";"
            r"[^}]*reg = <0x3d>;[^}]*assigned-clock-rates = <19200000>;"
            r"[^}]*reset-gpios = <&tlmm 16 GPIO_ACTIVE_LOW>;",
        )
        self.assertIn("bus-type = <MEDIA_BUS_TYPE_CSI2_CPHY>;", dts)
        self.assertIn("link-frequencies = /bits/ 64 <300800000 899200000>;", dts)
        self.assertIn("remote-endpoint = <&csiphy2_ep>;", dts)
        self.assertIn("remote-endpoint = <&s5khmx_ep>;", dts)
        self.assertIn('compatible = "ovti,ov13b10";', dts)

    def test_driver_modes_cphy_locking_and_csid_flag(self) -> None:
        with open(DRIVER, encoding="utf-8") as f:
            drv = f.read()
        self.assertIn("#define S5KHMX_CHIP_ID\t\t\t0x1ad0", drv)
        self.assertIn(".width = 3008,", drv)
        self.assertIn(".width = 6016,", drv)
        self.assertIn("__v4l2_ctrl_grab(s5khmx->hflip, true);", drv)
        self.assertIn("__v4l2_ctrl_grab(s5khmx->vflip, false);", drv)
        self.assertIn("ret = regulator_set_voltage(s5khmx->vddd, S5KHMX_DVDD_MIN_UV,", drv)

        with open(CSID, encoding="utf-8") as f:
            csid = f.read()
        self.assertIn("if (phy->is_cphy)", csid)
        self.assertIn("CSI2_RX_CFG0_PHY_TYPE_SEL", csid)


if __name__ == "__main__":
    unittest.main()
