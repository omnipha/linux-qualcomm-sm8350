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
        for expected_adc in (
            "channel@146",
            "channel@147",
            "channel@347",
            "channel@34a",
            "channel@34b",
            "channel@403",
            "channel@44b",
        ):
            self.assertIn(expected_adc, adc_blk)
        self.assertNotIn("channel@503", adc_blk)
        self.assertNotIn("reg = <0x503>", adc_blk)

        for idx in range(4):
            self.assertIn('status = "disabled";', _node_text(dts, f"/soc/gpio-regulator@{idx}"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/display_gpio_regulator@1"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/display_panel_vddd"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,sde_rscc@af20000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,kgsl-iommu@3da0000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,gmu@3d69000"))

        # Verify mainline GPUCC, Adreno SMMU, GMU, and Adreno 660 GPU + zap-shader.
        self.assertIn('compatible = "qcom,sm8350-gpucc";', _node_text(dts, "/soc/qcom,gpucc@3d90000"))
        smmu_blk = _node_text(dts, "/soc/iommu@3da0000")
        self.assertIn('compatible = "qcom,sm8350-smmu-500"', smmu_blk)
        self.assertIn("phandle = <0xea>;", smmu_blk)
        gmu_blk = _node_text(dts, "/soc/gmu@3d6a000")
        self.assertIn('compatible = "qcom,adreno-gmu-660.1"', gmu_blk)
        self.assertIn("iommus = <0xea 5 0x400>;", gmu_blk)
        gpu_blk = _node_text(dts, "/soc/gpu@3d00000")
        self.assertIn('compatible = "qcom,adreno-660.1"', gpu_blk)
        self.assertIn("phandle = <0x71>;", gpu_blk)
        self.assertIn("memory-region = <0x296>;", gpu_blk)
        self.assertIn('firmware-name = "qcom/sm8350/a660_zap.mbn";', gpu_blk)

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

        # Verify mainline QMP USB3 PHY, DWC3 DRD/OTG + SuperSpeed, GPI DMA, i2c13 + fsa4480, pmic-glink, AOSS QMP, and ADSP.
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,lpass@17300000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,gpi-dma@800000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,qupv3_2_geni_se@8c0000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,gpi-dma@a00000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,qupv3_1_geni_se@ac0000"))
        self.assertIn('compatible = "qcom,sm8350-aoss-qmp", "qcom,aoss-qmp";', _node_text(dts, "/soc/qcom,qmp-aop@c300000"))
        pg_blk = _node_text(dts, "/soc/qcom,pmic_glink")
        self.assertIn('compatible = "qcom,sm8350-pmic-glink", "qcom,pmic-glink";', pg_blk)
        self.assertIn('io-channels = <0x757 0x38f 0x757 0x311>;', pg_blk)
        self.assertIn('io-channel-names = "vbat", "usbin_v";', pg_blk)
        self.assertIn('compatible = "usb-c-connector";', pg_blk)
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,pmic_glink_legacy_stubs"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,pmic_glink_legacy_stubs/qcom,battery_charger"))
        qmp_blk = _node_text(dts, "/soc/phy-ml@88e8000")
        self.assertIn('compatible = "qcom,sm8350-qmp-usb3-dp-phy";', qmp_blk)
        self.assertIn("#phy-cells = <0x01>;", qmp_blk)
        usb_blk = _node_text(dts, "/soc/usb-ml@a6f8800")
        self.assertIn('compatible = "qcom,sm8350-dwc3", "qcom,dwc3";', usb_blk)
        self.assertIn('dr_mode = "otg";', usb_blk)
        self.assertIn("usb-role-switch;", usb_blk)
        self.assertIn('maximum-speed = "super-speed";', usb_blk)
        self.assertIn('compatible = "qcom,sm8350-gpi-dma", "qcom,sm6350-gpi-dma";', _node_text(dts, "/soc/dma-controller-ml@a00000"))
        i2c8_blk = _node_text(dts, "/soc/geniqup-ml@ac0000/i2c-ml@a80000")
        self.assertIn('compatible = "qcom,geni-i2c";', i2c8_blk)
        self.assertIn('compatible = "cirrus,cs35l41";', i2c8_blk)
        self.assertIn('sound-name-prefix = "Top Speaker";', i2c8_blk)
        self.assertIn('sound-name-prefix = "Bottom Speaker";', i2c8_blk)
        i2c13_blk = _node_text(dts, "/soc/geniqup-ml@ac0000/i2c-ml@a94000")
        self.assertIn('compatible = "qcom,geni-i2c";', i2c13_blk)
        self.assertIn('compatible = "fcs,fsa4480";', i2c13_blk)
        adsp_mem_blk = _node_text(dts, "/reserved-memory/pil_adsp_region@86100000")
        self.assertIn("no-map;", adsp_mem_blk)
        self.assertIn("reg = <0x00 0x86100000 0x00 0x3900000>;", adsp_mem_blk)
        self.assertIn("phandle = <0xbc>;", adsp_mem_blk)
        self.assertIn('compatible = "qcom,sm8350-gpi-dma", "qcom,sm6350-gpi-dma";', _node_text(dts, "/soc/dma-controller-ml@800000"))
        i2c15_blk = _node_text(dts, "/soc/geniqup-ml@8c0000/i2c-ml@884000")
        self.assertIn('compatible = "qcom,geni-i2c";', i2c15_blk)
        self.assertIn("clock-frequency = <1000000>;", i2c15_blk)
        self.assertIn('compatible = "nxp,nxp-nci-i2c";', i2c15_blk)
        self.assertIn("interrupts = <87 1>;", i2c15_blk)
        self.assertIn("enable-gpios = <0x90 62 0>;", i2c15_blk)
        self.assertIn("firmware-gpios = <0x90 86 0>;", i2c15_blk)
        adsp_blk = _node_text(dts, "/soc/remoteproc-ml@3000000")
        self.assertIn('compatible = "qcom,sm8350-adsp-pas";', adsp_blk)
        self.assertIn('firmware-name = "qcom/sm8350/adsp.mdt";', adsp_blk)
        self.assertIn("memory-region = <0xbc>;", adsp_blk)
        self.assertIn("qcom,qmp = <0x2d>;", adsp_blk)
        self.assertIn("qcom,smem-states = <0xbe 0>;", adsp_blk)
        self.assertIn('label = "lpass";', adsp_blk)
        self.assertIn("qcom,remote-pid = <2>;", adsp_blk)
        self.assertNotIn("iommus =", adsp_blk.split("glink-edge")[0])
        self.assertNotIn("qcom,pil-reloc-info", dts)
        self.assertIn('compatible = "qcom,apr-v2";', adsp_blk)
        self.assertIn('compatible = "qcom,q6afe-dais";', adsp_blk)
        self.assertIn('compatible = "qcom,sm8250-sndcard";', _node_text(dts, "/sound-ml"))
        self.assertIn('compatible = "qcom,wcd9385-codec";', _node_text(dts, "/audio-codec-ml"))
        lpass_blk = _node_text(dts, "/soc/qcom,lpass@17300000")
        self.assertIn('status = "disabled";', lpass_blk)
        self.assertNotIn("mboxes =", lpass_blk)

        # Verify mainline WCN6855 PMU, PMR735A rails, PCIe0 + PHY, and Bluetooth UART18.
        pmu_blk = _node_text(dts, "/wcn6855-pmu")
        self.assertIn('compatible = "qcom,wcn6855-pmu";', pmu_blk)
        self.assertIn("wlan-enable-gpios = <0x90 64 0>;", pmu_blk)
        self.assertIn("bt-enable-gpios = <0x90 65 0>;", pmu_blk)
        self.assertIn("swctrl-gpios = <0x90 153 0>;", pmu_blk)
        self.assertIn('compatible = "qcom,pmr735a-rpmh-regulators";', _node_text(dts, "/soc/rsc@18200000/regulators-2-ml"))
        self.assertIn('compatible = "qcom,sm8350-qmp-gen3x1-pcie-phy";', _node_text(dts, "/soc/phy-ml@1c06000"))
        pcie_blk = _node_text(dts, "/soc/pcie-ml@1c00000")
        self.assertIn('compatible = "qcom,pcie-sm8350";', pcie_blk)
        self.assertIn('compatible = "pci17cb,1103";', pcie_blk)
        self.assertIn("perst-gpios = <0x90 94 1>;", pcie_blk)
        self.assertIn("wake-gpios = <0x90 96 0>;", pcie_blk)
        bt_blk = _node_text(dts, "/soc/geniqup-ml@8c0000/serial@890000")
        self.assertIn('compatible = "qcom,geni-uart";', bt_blk)
        self.assertIn('compatible = "qcom,wcn6855-bt";', bt_blk)
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,pcie@1c00000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,cnss-qca6490@b0000000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/bt_qca6490"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,qup_uart@890000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,qupv3_2_geni_se@8c0000"))

        # Verify SLPI remoteproc, gpi_dma0, qupv3_0 (spi1 + ir-spi-led, i2c6 + aw8697), and goodix_fp (#70).
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,ssc@5c00000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,msm-ssc-sensors"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,gpi-dma@900000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,qupv3_0_geni_se@9c0000"))
        slpi_blk = _node_text(dts, "/soc/remoteproc-ml@5c00000")
        self.assertIn('compatible = "qcom,sm8350-slpi-pas";', slpi_blk)
        self.assertIn('firmware-name = "qcom/sm8350/slpi.mdt";', slpi_blk)
        self.assertIn('compatible = "qcom,fastrpc";', slpi_blk)
        self.assertIn('compatible = "qcom,sm8350-gpi-dma", "qcom,sm6350-gpi-dma";', _node_text(dts, "/soc/dma-controller-ml@900000"))
        spi1_blk = _node_text(dts, "/soc/geniqup-ml@9c0000/spi-ml@984000")
        self.assertIn('compatible = "qcom,geni-spi";', spi1_blk)
        self.assertIn('compatible = "ir-spi-led";', spi1_blk)
        i2c6_blk = _node_text(dts, "/soc/geniqup-ml@9c0000/i2c-ml@998000")
        self.assertIn('compatible = "qcom,geni-i2c";', i2c6_blk)
        self.assertIn('compatible = "awinic,aw8697";', i2c6_blk)
        self.assertIn("reset-gpios = <0x90 155 0>;", i2c6_blk)
        self.assertIn("interrupts-extended = <0x90 119 2>;", i2c6_blk)
        fp_blk = _node_text(dts, "/fingerprint")
        self.assertIn('compatible = "goodix,gf3626";', fp_blk)
        self.assertIn("reset-gpios = <0x90 39 1>;", fp_blk)
        self.assertIn('firmware-name = "goodixfp";', fp_blk)

        # Verify mainline CAMCC, PM8008I/PM8008J, camera GPIO regulators, flash LED, CCI0/1, OV13B10, and CAMSS.
        camcc_blk = _node_text(dts, "/soc/qcom,camcc@ad00000")
        self.assertIn('compatible = "qcom,sm8350-camcc";', camcc_blk)
        self.assertIn("phandle = <0x31>;", camcc_blk)
        self.assertIn('gpio = <0x90 12 0>;', _node_text(dts, "/camera-wide-vana-regulator"))
        self.assertIn('gpio = <0x90 93 0>;', _node_text(dts, "/camera-front-vdig-regulator"))
        self.assertIn('gpio = <0x90 66 0>;', _node_text(dts, "/camera-front-vana-regulator"))
        self.assertIn('gpio = <0x90 34 0>;', _node_text(dts, "/camera-macro-vana-regulator"))
        mclk4_blk = _node_text(dts, "/soc/pinctrl@f000000/cam-mclk4-default-ml-state")
        self.assertIn('pins = "gpio104";', mclk4_blk)
        self.assertIn('function = "cam_mclk";', mclk4_blk)
        self.assertIn('compatible = "qcom,pm8350c-flash-led", "qcom,spmi-flash-led";',
                      _node_text(dts, "/soc/qcom,spmi@c440000/qcom,pm8350c@2/led-controller-ml@ee00"))
        self.assertIn('regulator-name = "pm8008i_l5";', i2c13_blk)
        self.assertIn('regulator-name = "pm8008j_l5";', i2c13_blk)
        self.assertIn('compatible = "qcom,sm8350-cci", "qcom,msm8996-cci";',
                      _node_text(dts, "/soc/cci-ml@ac4f000"))
        cci1_blk = _node_text(dts, "/soc/cci-ml@ac50000")
        self.assertIn('compatible = "ovti,ov13b10";', cci1_blk)
        self.assertIn('compatible = "samsung,s5k5e9";', cci1_blk)
        s5k5e9_blk = _node_text(dts, "/soc/cci-ml@ac50000/i2c-bus@0/camera@2d")
        self.assertIn("reg = <0x2d>;", s5k5e9_blk)
        self.assertIn("clocks = <0x31 86>;", s5k5e9_blk)
        self.assertIn("pinctrl-0 = <0x7f4>;", s5k5e9_blk)
        self.assertIn("reset-gpios = <0x90 106 1>;", s5k5e9_blk)
        self.assertIn("dovdd-supply = <0x7a4>;", s5k5e9_blk)
        self.assertIn("avdd-supply = <0x7cb>;", s5k5e9_blk)
        self.assertIn("dvdd-supply = <0x7a1>;", s5k5e9_blk)
        camss_blk = _node_text(dts, "/soc/isp-ml@ac6a000")
        self.assertIn('compatible = "qcom,sm8350-camss";', camss_blk)
        self.assertIn("iommus = <0x28 0x800 0x440>", camss_blk)
        port4_blk = _node_text(dts, "/soc/isp-ml@ac6a000/ports/port@4")
        self.assertIn("data-lanes = <0 1>;", port4_blk)
        self.assertIn("remote-endpoint = <0x7fa>;", port4_blk)

        # Verify mainline MPSS remoteproc, IPA, IMEM modem-tables SRAM, and rmtfs_mem.
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,mss@8a800000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,ipa@1e00000"))
        rmtfs_blk = _node_text(dts, "/reserved-memory/memory@9f000000")
        self.assertIn('compatible = "qcom,rmtfs-mem";', rmtfs_blk)
        self.assertIn("reg = <0x00 0x9f000000 0x00 0x300000>;", rmtfs_blk)
        self.assertIn("qcom,client-id = <1>;", rmtfs_blk)
        self.assertIn("qcom,vmid = <15>;", rmtfs_blk)
        sram_blk = _node_text(dts, "/soc/sram-ml@14680000")
        self.assertIn('compatible = "qcom,imem", "mmio-sram";', sram_blk)
        self.assertIn("modem-tables@3d000", sram_blk)
        ipa_blk = _node_text(dts, "/soc/ipa-ml@1e40000")
        self.assertIn('compatible = "qcom,sm8350-ipa";', ipa_blk)
        self.assertIn("memory-region = <0x2ca>;", ipa_blk)
        self.assertIn("sram = <0x7f0>;", ipa_blk)
        self.assertIn('firmware-name = "qcom/sm8350/ipa_fws.mdt";', ipa_blk)
        mpss_blk = _node_text(dts, "/soc/remoteproc-ml@4080000")
        self.assertIn('compatible = "qcom,sm8350-mpss-pas";', mpss_blk)
        self.assertIn("memory-region = <0xb7>;", mpss_blk)
        self.assertIn('firmware-name = "qcom/sm8350/modem.mdt";', mpss_blk)
        self.assertIn('label = "modem";', mpss_blk)

        # Verify mainline MPSS remoteproc (with modem GLINK edge for QRTR/QMI LOC),
        # IPA, IMEM modem-tables SRAM, and rmtfs_mem.
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,mss@8a800000"))
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,ipa@1e00000"))
        rmtfs_blk = _node_text(dts, "/reserved-memory/memory@9f000000")
        self.assertIn('compatible = "qcom,rmtfs-mem";', rmtfs_blk)
        self.assertIn("reg = <0x00 0x9f000000 0x00 0x300000>;", rmtfs_blk)
        self.assertIn("qcom,client-id = <1>;", rmtfs_blk)
        self.assertIn("qcom,vmid = <15>;", rmtfs_blk)
        sram_blk = _node_text(dts, "/soc/sram-ml@14680000")
        self.assertIn('compatible = "qcom,imem", "mmio-sram";', sram_blk)
        self.assertIn("modem-tables@3d000", sram_blk)
        ipa_blk = _node_text(dts, "/soc/ipa-ml@1e40000")
        self.assertIn('compatible = "qcom,sm8350-ipa";', ipa_blk)
        self.assertIn("memory-region = <0x2ca>;", ipa_blk)
        self.assertIn("sram = <0x7f0>;", ipa_blk)
        self.assertIn('firmware-name = "qcom/sm8350/ipa_fws.mdt";', ipa_blk)
        mpss_blk = _node_text(dts, "/soc/remoteproc-ml@4080000")
        self.assertIn('compatible = "qcom,sm8350-mpss-pas";', mpss_blk)
        self.assertIn("memory-region = <0xb7>;", mpss_blk)
        self.assertIn('firmware-name = "qcom/sm8350/modem.mdt";', mpss_blk)
        self.assertIn('label = "modem";', mpss_blk)
        self.assertIn("qcom,remote-pid = <1>;", mpss_blk)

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
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,lpass@17300000"))
                self.assertNotIn("compatible =", _node_text(merged_dts, "/soc/i2c@a80000").split("speaker-amp@42" if "speaker-amp@42" in _node_text(merged_dts, "/soc/i2c@a80000") else "cs35l41@42")[0])
                self.assertNotIn("compatible =", _node_text(merged_dts, "/soc/i2c@a94000").split("pm8008j@d")[0])
                self.assertNotIn("compatible =", _node_text(merged_dts, "/soc/i2c@998000").split("aw8697_haptic@5A")[0])
                self.assertNotIn("compatible =", _node_text(merged_dts, "/soc/spi@984000").split("ir-spi@0")[0])
                self.assertNotIn("compatible =", _node_text(merged_dts, "/soc/i2c@884000").split("sn-nci@28")[0])
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,msm-audio-apr"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,ssc@5c00000"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,msm-ssc-sensors"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,gpi-dma@900000"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,qupv3_0_geni_se@9c0000"))
                self.assertIn('compatible = "cirrus,cs35l41";', _node_text(merged_dts, "/soc/geniqup-ml@ac0000/i2c-ml@a80000"))
                i2c8_txt = _node_text(merged_dts, "/soc/geniqup-ml@ac0000/i2c-ml@a80000")
                self.assertLess(i2c8_txt.index("speaker-amp@40"), i2c8_txt.index("speaker-amp@42"))
                self.assertIn('compatible = "qcom,apr-v2";', _node_text(merged_dts, "/soc/remoteproc-ml@3000000"))
                self.assertIn('compatible = "qcom,sm8250-sndcard";', _node_text(merged_dts, "/sound-ml"))
                self.assertIn('compatible = "qcom,wcd9385-codec";', _node_text(merged_dts, "/audio-codec-ml"))
                lpi_txt = _node_text(merged_dts, "/soc/pinctrl-ml@33c0000")
                self.assertIn('compatible = "qcom,sm8350-lpass-lpi-pinctrl";', lpi_txt)
                self.assertIn('function = "dmic3_clk";', lpi_txt)
                self.assertIn('compatible = "qcom,qcm6490-lpassaudiocc";', _node_text(merged_dts, "/soc/clock-controller-ml@3300000"))
                self.assertIn('compatible = "qcom,sc7280-lpass-rx-macro";', _node_text(merged_dts, "/soc/codec-ml@3200000"))
                self.assertIn('compatible = "qcom,sc7280-lpass-tx-macro";', _node_text(merged_dts, "/soc/codec-ml@3220000"))
                self.assertIn('compatible = "qcom,sc7280-lpass-va-macro";', _node_text(merged_dts, "/soc/codec-ml@3370000"))
                self.assertIn('compatible = "xiaomi,venus-38-08-0a";', _node_text(merged_dts, "/soc/display-subsystem-ml@ae00000"))
                self.assertIn('compatible = "qcom,adreno-660.1"', _node_text(merged_dts, "/soc/gpu@3d00000"))
                self.assertIn('compatible = "qcom,sm8350-qmp-usb3-dp-phy";', _node_text(merged_dts, "/soc/phy-ml@88e8000"))
                self.assertIn('dr_mode = "otg";', _node_text(merged_dts, "/soc/usb-ml@a6f8800"))
                self.assertIn('compatible = "fcs,fsa4480";', _node_text(merged_dts, "/soc/geniqup-ml@ac0000/i2c-ml@a94000"))
                self.assertIn('compatible = "st,ftm5-spi";', _node_text(merged_dts, "/soc/geniqup-ml@ac0000/spi-ml@a8c000"))
                self.assertNotIn('compatible = "qcom,spi-geni";', _node_text(merged_dts, "/soc/spi@a8c000"))
                self.assertIn('compatible = "nxp,nxp-nci-i2c";', _node_text(merged_dts, "/soc/geniqup-ml@8c0000/i2c-ml@884000"))
                merged_pg = _node_text(merged_dts, "/soc/qcom,pmic_glink")
                self.assertIn('compatible = "qcom,sm8350-pmic-glink", "qcom,pmic-glink";', merged_pg)
                self.assertIn('io-channel-names = "vbat", "usbin_v";', merged_pg)
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,pmic_glink_legacy_stubs/qcom,battery_charger"))
                merged_adsp_mem = _node_text(merged_dts, "/reserved-memory/pil_adsp_region@86100000")
                self.assertIn("no-map;", merged_adsp_mem)
                self.assertIn("reg = <0x00 0x86100000 0x00 0x3900000>;", merged_adsp_mem)
                merged_adsp = _node_text(merged_dts, "/soc/remoteproc-ml@3000000")
                self.assertIn('compatible = "qcom,sm8350-adsp-pas";', merged_adsp)
                self.assertIn('firmware-name = "qcom/sm8350/adsp.mdt";', merged_adsp)
                self.assertIn("memory-region = <0xbc>;", merged_adsp)
                self.assertIn("qcom,qmp = <0x2d>;", merged_adsp)
                self.assertNotIn("iommus =", merged_adsp.split("glink-edge")[0])
                self.assertNotIn("qcom,pil-reloc-info", merged_dts)
                self.assertIn('compatible = "qcom,wcn6855-pmu";', _node_text(merged_dts, "/wcn6855-pmu"))
                self.assertIn('compatible = "qcom,pcie-sm8350";', _node_text(merged_dts, "/soc/pcie-ml@1c00000"))
                self.assertIn('compatible = "qcom,wcn6855-bt";', _node_text(merged_dts, "/soc/geniqup-ml@8c0000/serial@890000"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,pcie@1c00000"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,cnss-qca6490@b0000000"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/bt_qca6490"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,qup_uart@890000"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,qupv3_2_geni_se@8c0000"))
                self.assertIn('compatible = "qcom,sm8350-slpi-pas";', _node_text(merged_dts, "/soc/remoteproc-ml@5c00000"))
                self.assertIn('compatible = "ir-spi-led";', _node_text(merged_dts, "/soc/geniqup-ml@9c0000/spi-ml@984000"))
                self.assertIn('compatible = "awinic,aw8697";', _node_text(merged_dts, "/soc/geniqup-ml@9c0000/i2c-ml@998000"))
                self.assertIn('compatible = "goodix,gf3626";', _node_text(merged_dts, "/fingerprint"))
                self.assertNotIn("\n\t\t\tcompatible =", _node_text(merged_dts, "/soc/qcom,cci0"))
                self.assertNotIn("\n\t\t\tcompatible =", _node_text(merged_dts, "/soc/qcom,cci1"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,cci0"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,cci1"))
                self.assertIn('compatible = "qcom,sm8350-camcc";', _node_text(merged_dts, "/soc/qcom,camcc@ad00000"))
                self.assertIn('compatible = "qcom,pm8350c-flash-led", "qcom,spmi-flash-led";',
                              _node_text(merged_dts, "/soc/qcom,spmi@c440000/qcom,pm8350c@2/led-controller-ml@ee00"))
                self.assertIn('compatible = "qcom,pm8008";',
                              _node_text(merged_dts, "/soc/geniqup-ml@ac0000/i2c-ml@a94000/pmic@8"))
                self.assertIn('compatible = "qcom,pm8008";',
                              _node_text(merged_dts, "/soc/geniqup-ml@ac0000/i2c-ml@a94000/pmic@c"))
                self.assertIn('compatible = "ovti,ov13b10";',
                              _node_text(merged_dts, "/soc/cci-ml@ac50000"))
                self.assertIn('compatible = "qcom,sm8350-camss";',
                              _node_text(merged_dts, "/soc/isp-ml@ac6a000"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,mss@8a800000"))
                self.assertIn('status = "disabled";', _node_text(merged_dts, "/soc/qcom,ipa@1e00000"))
                self.assertIn('compatible = "qcom,rmtfs-mem";', _node_text(merged_dts, "/reserved-memory/memory@9f000000"))
                self.assertIn('compatible = "qcom,sm8350-ipa";', _node_text(merged_dts, "/soc/ipa-ml@1e40000"))
                mpss_merged = _node_text(merged_dts, "/soc/remoteproc-ml@4080000")
                self.assertIn('compatible = "qcom,sm8350-mpss-pas";', mpss_merged)
                self.assertIn('label = "modem";', mpss_merged)


if __name__ == "__main__":
    unittest.main()
