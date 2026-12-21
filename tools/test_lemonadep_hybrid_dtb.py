#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Unit and overlay-merge tests for tools/lemonadep_hybrid_dtb.py (#56)."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.dirname(os.path.realpath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import lemonadep_hybrid_dtb as hybrid  # noqa: E402

STOCK_VENDOR_BOOT_SLOT_B = "/var/lib/lemonadep-stock/vendor_boot_slot_b.img"
STOCK_DTB0_SLOT_SIZE = 476689

SYNTHETIC_STOCK_DTS = """/dts-v1/;

/ {
\t#address-cells = <2>;
\t#size-cells = <2>;

\tchosen {
\t};

\treserved-memory {
\t\t#address-cells = <2>;
\t\t#size-cells = <2>;
\t\tranges;

\t\tsplash_region {
\t\t\treg = <0x0 0xe4d00000 0x0 0x2300000>;
\t\t};
\t};

\tcpus {
\t\tCPU0: cpu@0 {
\t\t\tqcom,freq-domain = <0x04 0x00 0x04>;
\t\t\tphandle = <0x10>;
\t\t};
\t\tcpu1: cpu@100 {
\t\t\tqcom,freq-domain = <0x04 0x00 0x04>;
\t\t\tphandle = <0x11>;
\t\t};
\t\tcpu2: cpu@200 {
\t\t\tqcom,freq-domain = <0x04 0x00 0x04>;
\t\t\tphandle = <0x12>;
\t\t};
\t\tcpu3: cpu@300 {
\t\t\tqcom,freq-domain = <0x04 0x00 0x04>;
\t\t\tphandle = <0x13>;
\t\t};
\t\tcpu4: cpu@400 {
\t\t\tqcom,freq-domain = <0x04 0x01 0x04>;
\t\t\tphandle = <0x14>;
\t\t};
\t\tcpu5: cpu@500 {
\t\t\tqcom,freq-domain = <0x04 0x01 0x04>;
\t\t\tphandle = <0x15>;
\t\t};
\t\tcpu6: cpu@600 {
\t\t\tqcom,freq-domain = <0x04 0x01 0x04>;
\t\t\tphandle = <0x16>;
\t\t};
\t\tcpu7: cpu@700 {
\t\t\tqcom,freq-domain = <0x04 0x02 0x04>;
\t\t\tphandle = <0x17>;
\t\t};
\t};

\tfirmware {
\t\tscm {
\t\t\tcompatible = "qcom,scm";
\t\t};
\t};

\taliases {
\t\tserial0 = "/soc/serial@99c000";
\t};

\tmem-offline {
\t\tcompatible = "qcom,mem-offline";
\t\tmboxes = <0x02 0x00>;
\t};

\tsoc {
\t\t#address-cells = <1>;
\t\t#size-cells = <1>;

\t\tqcom,cpufreq-hw {
\t\t\t#freq-domain-cells = <2>;
\t\t\tphandle = <0x04>;
\t\t};

\t\ttsens@c222000 {
\t\t\tphandle = <0x4a>;
\t\t};

\t\ttsens@c223000 {
\t\t\tphandle = <0x42>;
\t\t};

\t\tinterrupt-controller@b220000 {
\t\t\tcompatible = "qcom,pdc";
\t\t\tphandle = <0x2a>;
\t\t};

\t\tpinctrl@f000000 {
\t\t\tcompatible = "qcom,lahaina-pinctrl";
\t\t\tphandle = <0x93>;
\t\t};

\t\tspmi_bus: qcom,spmi@c440000 {
\t\t\tcompatible = "qcom,spmi-pmic-arb";
\t\t\t#address-cells = <2>;
\t\t\t#size-cells = <0>;
\t\t\tphandle = <0x2a2>;
\t\t};

\t\tapps-smmu@15000000 {
\t\t\tcompatible = "arm,smmu-v2";
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;

\t\t\tanoc_1_tbu@15185000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x427>;
\t\t\t};

\t\t\tanoc_2_tbu@15189000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x428>;
\t\t\t};

\t\t\tmnoc_hf_0_tbu@1518d000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x429>;
\t\t\t};

\t\t\tmnoc_hf_1_tbu@15191000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x42a>;
\t\t\t};

\t\t\tcompute_dsp_1_tbu@15195000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x42b>;
\t\t\t};

\t\t\tcompute_dsp_0_tbu@15199000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x42c>;
\t\t\t};

\t\t\tadsp_tbu@1519d000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x42d>;
\t\t\t};

\t\t\tanoc_1_pcie_tbu@151a1000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x42e>;
\t\t\t};

\t\t\tmnoc_sf_0_tbu@151a5000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x42f>;
\t\t\t};

\t\t\tmnoc_sf_1_tbu@151a9000 {
\t\t\t\tcompatible = "qcom,qsmmuv500-tbu";
\t\t\t\tphandle = <0x430>;
\t\t\t};
\t\t};

\t\tqcom,gcc@100000 {
\t\t\tphandle = <0x31>;
\t\t};

\t\tqcom,dispcc@af00000 {
\t\t\tphandle = <0x32>;
\t\t};

\t\tqcom,gpucc@3d90000 {
\t\t\tphandle = <0x35>;
\t\t};

\t\tqcom,camcc@ad00000 {
\t\t\tphandle = <0x36>;
\t\t};

\t\trefgen-regulator@88e7000 {
\t\t\tcompatible = "qcom,refgen";
\t\t};

\t\tinterconnect@1500000 {
\t\t\tcompatible = "qcom,interconnect";
\t\t};

\t\tinterconnect@1580000 {
\t\t\tcompatible = "qcom,interconnect";
\t\t\t#interconnect-cells = <1>;
\t\t\tphandle = <0x8d>;
\t\t};

\t\tinterconnect@a0c0000 {
\t\t\tcompatible = "qcom,lahaina-nsp_noc";
\t\t\t#interconnect-cells = <1>;
\t\t\tphandle = <0xc3>;
\t\t};

\t\tqcom,turing@0x98900000 {
\t\t\tcompatible = "qcom,pil-tz-generic";
\t\t\tinterconnects = <0xc3 0x29 0x8d 0x200>;
\t\t};

\t\tinterconnect@1680000 {
\t\t\tcompatible = "qcom,interconnect";
\t\t};

\t\tinterconnect@1700000 {
\t\t\tcompatible = "qcom,interconnect";
\t\t};

\t\tinterconnect@1740000 {
\t\t\tcompatible = "qcom,interconnect";
\t\t};

\t\tinterconnect@90e0000 {
\t\t\tcompatible = "qcom,interconnect";
\t\t};

\t\tinterconnect@9100000 {
\t\t\tcompatible = "qcom,interconnect";
\t\t};

\t\tqcom,qmp-aop@c300000 {
\t\t\tcompatible = "qcom,qmp-mbox";
\t\t\tmboxes = <0x2d 0x00 0x00>;
\t\t\tmbox-names = "aop_qmp";
\t\t\t#mbox-cells = <0x01>;
\t\t\tphandle = <0x02>;
\t\t};

\t\taop-msg-client {
\t\t\tcompatible = "qcom,debugfs-qmp-client";
\t\t\tmboxes = <0x02 0x00>;
\t\t\tmbox-names = "aop";
\t\t};

\t\tqcom,cpu4-cpu-ddr-qoslat {
\t\t\tcompatible = "qcom,devfreq-qoslat";
\t\t\tmboxes = <0x02 0x00>;
\t\t\tphandle = <0xb3>;
\t\t};

\t\tqcom,cpu7-cpu-ddr-qoslatfloor {
\t\t\tcompatible = "qcom,devfreq-qoslat";
\t\t\tmboxes = <0x02 0x00>;
\t\t\tphandle = <0xb4>;
\t\t};

\t\tqcom,spss@1880000 {
\t\t\tcompatible = "qcom,pil-tz-generic";
\t\t\tmboxes = <0x02 0x00>;
\t\t\tmbox-names = "spss-pil";
\t\t};

\t\tddr-stats@c300000 {
\t\t\tcompatible = "qcom,ddr-stats";
\t\t\tmboxes = <0x02 0x00>;
\t\t};

\t\tsys-pm-vx@c320000 {
\t\t\tcompatible = "qcom,sys-pm-violators", "qcom,sys-pm-lahaina";
\t\t\tmboxes = <0x02 0x00>;
\t\t\tmbox-names = "aop";
\t\t};

\t\tqcom,kgsl-ddr-qos {
\t\t\tcompatible = "qcom,devfreq-qoslat";
\t\t\tmboxes = <0x02 0x00>;
\t\t\tphandle = <0x519>;
\t\t};

\t\trsc@18200000 {
\t\t\tphandle = <0x50>;
\t\t};

\t\ti2c@a94000 {
\t\t\tcompatible = "qcom,i2c-geni";
\t\t};

\t\tqcom,cci0 {
\t\t\tcompatible = "qcom,cci";
\t\t};

\t\tqcom,cci1 {
\t\t\tcompatible = "qcom,cci";
\t\t};

\t\trsc@af20000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,pmic_glink_log {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,pmic_glink {
\t\t\tstatus = "okay";
\t\t};

\t\tkgsl-smmu@3da0000 {
\t\t\tphandle = <0xf0>;
\t\t};

\t\tqcom,kgsl-3d0@3d00000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,mdss_mdp@ae00000 {
\t\t\tstatus = "okay";
\t\t};

\t\tufshc@1d84000 {
\t\t\tstatus = "okay";
\t\t};

\t\tssusb@a600000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,qupv3_0_geni_se@9c0000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,qupv3_1_geni_se@ac0000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,qupv3_2_geni_se@8c0000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,pcie@1c00000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,cnss-qca6490@b0000000 {
\t\t\tstatus = "okay";
\t\t};

\t\tbt_qca6490 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,lpass@17300000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,mss@8a800000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,ipa@1e00000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,ssc@5c00000 {
\t\t\tstatus = "okay";
\t\t};

\t\tqcom,aopclk {
\t\t\tcompatible = "qcom,aop-qmp-clk";
\t\t\t#clock-cells = <1>;
\t\t\tmboxes = <0x02 0x00>;
\t\t\tmbox-names = "qdss_clk";
\t\t\tphandle = <0x2f>;
\t\t};

\t\treplicator@6046000 {
\t\t\tcompatible = "arm,coresight-dynamic-replicator", "arm,primecell";
\t\t\treg = <0x6046000 0x1000>;
\t\t\tclocks = <0x2f 0x00>;
\t\t\tclock-names = "apb_pclk";
\t\t\tphandle = <0x433>;

\t\t\tin-ports {
\t\t\t\tport {
\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0xfc>;
\t\t\t\t\t\tphandle = <0xff>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};

\t\t\tout-ports {
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tport@0 {
\t\t\t\t\treg = <0>;
\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0xfd>;
\t\t\t\t\t\tphandle = <0x109>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\treplicator@6b06000 {
\t\t\tcompatible = "arm,coresight-dynamic-replicator", "arm,primecell";
\t\t\treg = <0x6b06000 0x1000>;
\t\t\tclocks = <0x2f 0x00>;
\t\t\tclock-names = "apb_pclk";
\t\t\tphandle = <0x434>;

\t\t\tin-ports {
\t\t\t\tport {
\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0xfe>;
\t\t\t\t\t\tphandle = <0x106>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};

\t\t\tout-ports {
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tport@0 {
\t\t\t\t\treg = <0>;
\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0xff>;
\t\t\t\t\t\tphandle = <0xfc>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t\tport@1 {
\t\t\t\t\treg = <1>;
\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0x100>;
\t\t\t\t\t\tphandle = <0x101>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tdummy_sink {
\t\t\tcompatible = "qcom,coresight-dummy";
\t\t\tphandle = <0x435>;
\t\t\tin-ports {
\t\t\t\tport {
\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0x101>;
\t\t\t\t\t\tphandle = <0x100>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\ttmc@6b05000 {
\t\t\tcompatible = "arm,primecell";
\t\t\tarm,primecell-periphid = <0xbb961>;
\t\t\treg = <0x6b05000 0x1000>;
\t\t\tclocks = <0x2f 0x00>;
\t\t\tclock-names = "apb_pclk";
\t\t\tphandle = <0x436>;
\t\t\tout-ports {
\t\t\t\tport {
\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0x106>;
\t\t\t\t\t\tphandle = <0xfe>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\ttmc@6048000 {
\t\t\tcompatible = "arm,primecell";
\t\t\tarm,primecell-periphid = <0xbb961>;
\t\t\treg = <0x6048000 0x1000>;
\t\t\tclocks = <0x2f 0x00>;
\t\t\tclock-names = "apb_pclk";
\t\t\tphandle = <0x437>;
\t\t\tin-ports {
\t\t\t\tport {
\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0x109>;
\t\t\t\t\t\tphandle = <0xfd>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};
\t};
};
"""

SYNTHETIC_DTBO_DTS = """/dts-v1/;
/plugin/;

&spmi_bus {
\tqcom,pmk8350@0 {
\t\tcompatible = "qcom,spmi-pmic";
\t\treg = <0x00 0x00>;
\t\t#address-cells = <1>;
\t\t#size-cells = <0>;

\t\tpmk8350_vadc: vadc@3100 {
\t\t\tcompatible = "qcom,spmi-adc7";
\t\t\treg = <0x3100>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <0>;
\t\t\tinterrupts = <0x00 0x31 0x00 0x01>;
\t\t\t#io-channel-cells = <1>;

\t\t\tsmb139x_1_iin_smb {
\t\t\t\treg = <0xb19>;
\t\t\t\tlabel = "smb139x_1_iin_smb";
\t\t\t\tqcom,pre-scaling = <32 100>;
\t\t\t};
\t\t};
\t};

\tqcom,pm8350@1 {
\t\tcompatible = "qcom,spmi-pmic";
\t\treg = <0x01 0x00>;
\t\t#address-cells = <1>;
\t\t#size-cells = <0>;

\t\tqcom,temp-alarm@a00 {
\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\treg = <0xa00>;
\t\t\tinterrupts = <0x01 0x0a 0x00 0x03>;
\t\t\t#thermal-sensor-cells = <0>;
\t\t\tio-channels = <&pmk8350_vadc 0x103>;
\t\t\tio-channel-names = "thermal";
\t\t};
\t};

\tqcom,pm8350c@2 {
\t\tcompatible = "qcom,spmi-pmic";
\t\treg = <0x02 0x00>;
\t\t#address-cells = <1>;
\t\t#size-cells = <0>;

\t\tqcom,temp-alarm@a00 {
\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\treg = <0xa00>;
\t\t\tinterrupts = <0x02 0x0a 0x00 0x03>;
\t\t\t#thermal-sensor-cells = <0>;
\t\t};
\t};

\tqcom,pm8350b@3 {
\t\tcompatible = "qcom,spmi-pmic";
\t\treg = <0x03 0x00>;
\t\t#address-cells = <1>;
\t\t#size-cells = <0>;

\t\tqcom,temp-alarm@a00 {
\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\treg = <0xa00>;
\t\t\tinterrupts = <0x03 0x0a 0x00 0x03>;
\t\t\t#thermal-sensor-cells = <0>;
\t\t\tio-channels = <&pmk8350_vadc 0x303>;
\t\t\tio-channel-names = "thermal";
\t\t};
\t};

\tqcom,pmr735a@4 {
\t\tcompatible = "qcom,spmi-pmic";
\t\treg = <0x04 0x00>;
\t\t#address-cells = <1>;
\t\t#size-cells = <0>;

\t\tqcom,temp-alarm@a00 {
\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\treg = <0xa00>;
\t\t\tinterrupts = <0x04 0x0a 0x00 0x03>;
\t\t\t#thermal-sensor-cells = <0>;
\t\t\tio-channels = <&pmk8350_vadc 0x403>;
\t\t\tio-channel-names = "thermal";
\t\t};
\t};

\tqcom,pmr735b@5 {
\t\tcompatible = "qcom,spmi-pmic";
\t\treg = <0x05 0x00>;
\t\t#address-cells = <1>;
\t\t#size-cells = <0>;

\t\tqcom,temp-alarm@a00 {
\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\treg = <0xa00>;
\t\t\tinterrupts = <0x05 0x0a 0x00 0x03>;
\t\t\t#thermal-sensor-cells = <0>;
\t\t\tio-channels = <&pmk8350_vadc 0x503>;
\t\t\tio-channel-names = "thermal";
\t\t};
\t};
};
"""


def _node_text(dts: str, path: str) -> str:
    s, e = hybrid.find_node_span(dts, path)
    return dts[s:e]


@unittest.skipUnless(shutil.which("dtc") and shutil.which("fdtoverlay"), "dtc and fdtoverlay required")
class LemonadepHybridDtbTest(unittest.TestCase):
    def test_pmic_adc_and_temp_alarm_overlay_merge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stock_dts_p = os.path.join(td, "stock.dts")
            stock_dtb_p = os.path.join(td, "stock.dtb")
            with open(stock_dts_p, "w", encoding="utf-8") as f:
                f.write(SYNTHETIC_STOCK_DTS)
            subprocess.check_call(["dtc", "-q", "-@", "-I", "dts", "-O", "dtb", "-o", stock_dtb_p, stock_dts_p])

            with open(stock_dtb_p, "rb") as f:
                hybrid_dts = hybrid.build_hybrid_dts(f.read(), hybrid.DEFAULT_BOOTARGS)

            # Verify no duplicate phandles exist in generated hybrid DTS.
            phs = [int(m, 16) for m in re.findall(r"phandle = <(0x[0-9a-fA-F]+)>", hybrid_dts)]
            self.assertEqual(len(phs), len(set(phs)), "duplicate phandle in generated hybrid DTS")

            hybrid_dts_p = os.path.join(td, "hybrid.dts")
            hybrid_dtb_p = os.path.join(td, "hybrid.dtb")
            dtbo_dts_p = os.path.join(td, "dtbo.dts")
            dtbo_dtb_p = os.path.join(td, "dtbo.dtbo")
            merged_dtb_p = os.path.join(td, "merged.dtb")

            with open(hybrid_dts_p, "w", encoding="utf-8") as f:
                f.write(hybrid_dts)
            with open(dtbo_dts_p, "w", encoding="utf-8") as f:
                f.write(SYNTHETIC_DTBO_DTS)
            subprocess.check_call(["dtc", "-q", "-@", "-I", "dts", "-O", "dtb", "-o", hybrid_dtb_p, hybrid_dts_p])
            subprocess.check_call(["dtc", "-q", "-@", "-I", "dts", "-O", "dtb", "-o", dtbo_dtb_p, dtbo_dts_p])
            subprocess.check_call(["fdtoverlay", "-i", hybrid_dtb_p, "-o", merged_dtb_p, dtbo_dtb_p])

            merged_dts = subprocess.check_output(
                ["dtc", "-q", "-I", "dtb", "-O", "dts", merged_dtb_p]
            ).decode("utf-8")

            # Conflicting stock DTBO nodes must stay disabled after overlay merge.
            disabled_paths = [
                "/soc/qcom,spmi@c440000/qcom,pmk8350@0/vadc@3100",
                "/soc/qcom,spmi@c440000/qcom,pm8350@1/qcom,temp-alarm@a00",
                "/soc/qcom,spmi@c440000/qcom,pm8350c@2/qcom,temp-alarm@a00",
                "/soc/qcom,spmi@c440000/qcom,pm8350b@3/qcom,temp-alarm@a00",
                "/soc/qcom,spmi@c440000/qcom,pmr735a@4/qcom,temp-alarm@a00",
                "/soc/qcom,spmi@c440000/qcom,pmr735b@5/qcom,temp-alarm@a00",
            ]
            for p in disabled_paths:
                blk = _node_text(merged_dts, p)
                self.assertIn('status = "disabled";', blk, f"{p} should stay disabled after overlay")

            # Mainline ADC7 node and all 5 PMIC temp-alarm-ml@a00 nodes must be present and active.
            adc_blk = _node_text(merged_dts, "/soc/qcom,spmi@c440000/qcom,pmk8350@0/adc-ml@3100")
            self.assertNotIn('status = "disabled"', adc_blk)
            for ch in ("channel@103", "channel@303", "channel@403", "channel@503"):
                self.assertIn(ch, adc_blk)

            for pmic, expected_io in [
                ("qcom,pm8350@1", "<0x757 0x103>"),
                ("qcom,pm8350c@2", None),
                ("qcom,pm8350b@3", "<0x757 0x303>"),
                ("qcom,pmr735a@4", "<0x757 0x403>"),
                ("qcom,pmr735b@5", "<0x757 0x503>"),
            ]:
                blk = _node_text(merged_dts, f"/soc/qcom,spmi@c440000/{pmic}/temp-alarm-ml@a00")
                self.assertNotIn('status = "disabled"', blk)
                if expected_io is not None:
                    self.assertIn(f"io-channels = {expected_io};", blk)
                else:
                    self.assertNotIn("io-channels", blk)

            for tz, sensor_ph in [
                ("pm8350-thermal", "0x758"),
                ("pm8350c-thermal", "0x75a"),
                ("pm8350b-thermal", "0x759"),
                ("pmr735a-thermal", "0x75b"),
                ("pmr735b-thermal", "0x75c"),
            ]:
                tz_blk = _node_text(merged_dts, f"/thermal-zones/{tz}")
                self.assertIn(f"thermal-sensors = <{sensor_ph}>;", tz_blk)

            for cs_path in (
                "/soc/replicator@6046000",
                "/soc/replicator@6b06000",
                "/soc/tmc@6048000",
                "/soc/tmc@6b05000",
                "/soc/dummy_sink",
            ):
                cs_blk = _node_text(merged_dts, cs_path)
                self.assertIn('status = "disabled";', cs_blk, f"{cs_path} should be disabled")

            for tbu_node in (
                "anoc_1_tbu@15185000",
                "anoc_2_tbu@15189000",
                "mnoc_hf_0_tbu@1518d000",
                "mnoc_hf_1_tbu@15191000",
                "compute_dsp_1_tbu@15195000",
                "compute_dsp_0_tbu@15199000",
                "adsp_tbu@1519d000",
                "anoc_1_pcie_tbu@151a1000",
                "mnoc_sf_0_tbu@151a5000",
                "mnoc_sf_1_tbu@151a9000",
            ):
                tbu_blk = _node_text(merged_dts, f"/soc/apps-smmu@15000000/{tbu_node}")
                self.assertIn('status = "disabled";', tbu_blk, f"{tbu_node} should be disabled")

    def test_turing_stale_interconnects_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stock_dts_p = os.path.join(td, "stock.dts")
            stock_dtb_p = os.path.join(td, "stock.dtb")
            with open(stock_dts_p, "w", encoding="utf-8") as f:
                f.write(SYNTHETIC_STOCK_DTS)
            subprocess.check_call(["dtc", "-q", "-@", "-I", "dts", "-O", "dtb", "-o", stock_dtb_p, stock_dts_p])

            with open(stock_dtb_p, "rb") as f:
                hybrid_dts = hybrid.build_hybrid_dts(f.read(), hybrid.DEFAULT_BOOTARGS)

            turing_blk = _node_text(hybrid_dts, "/soc/qcom,turing@0x98900000")
            self.assertNotIn("interconnects", turing_blk)
            self.assertIn('compatible = "qcom,pil-tz-generic";', turing_blk)
            self.assertNotIn('status = "disabled"', turing_blk)

    def test_qmp_aop_stale_mboxes_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stock_dts_p = os.path.join(td, "stock.dts")
            stock_dtb_p = os.path.join(td, "stock.dtb")
            with open(stock_dts_p, "w", encoding="utf-8") as f:
                f.write(SYNTHETIC_STOCK_DTS)
            subprocess.check_call(["dtc", "-q", "-@", "-I", "dts", "-O", "dtb", "-o", stock_dtb_p, stock_dts_p])

            with open(stock_dtb_p, "rb") as f:
                hybrid_dts = hybrid.build_hybrid_dts(f.read(), hybrid.DEFAULT_BOOTARGS)

            qmp_blk = _node_text(hybrid_dts, "/soc/qcom,qmp-aop@c300000")
            self.assertIn('compatible = "qcom,sm8350-aoss-qmp", "qcom,aoss-qmp";', qmp_blk)
            self.assertIn("#clock-cells = <0>;", qmp_blk)
            self.assertIn("mboxes = <0x2d 0x00 0x00>;", qmp_blk)
            self.assertNotIn("#mbox-cells", qmp_blk)

            for path in (
                "/mem-offline",
                "/soc/qcom,aopclk",
                "/soc/aop-msg-client",
                "/soc/qcom,cpu4-cpu-ddr-qoslat",
                "/soc/qcom,cpu7-cpu-ddr-qoslatfloor",
                "/soc/qcom,spss@1880000",
                "/soc/ddr-stats@c300000",
                "/soc/sys-pm-vx@c320000",
                "/soc/qcom,kgsl-ddr-qos",
            ):
                blk = _node_text(hybrid_dts, path)
                self.assertNotIn("mboxes", blk, f"{path} should drop stale mboxes")
                self.assertNotIn("mbox-names", blk, f"{path} should drop stale mbox-names")
                self.assertNotIn('status = "disabled"', blk, f"{path} should stay intact")

    @unittest.skipUnless(os.path.exists(STOCK_VENDOR_BOOT_SLOT_B), "stock vendor_boot_slot_b.img not present")
    def test_real_stock_vendor_boot_size_and_phandles(self) -> None:
        stock_dtb0 = hybrid.extract_dtb0_from_vendor_boot_v3(STOCK_VENDOR_BOOT_SLOT_B)
        dts = hybrid.build_hybrid_dts(stock_dtb0, hybrid.DEFAULT_BOOTARGS)
        phs = [int(m, 16) for m in re.findall(r"phandle = <(0x[0-9a-fA-F]+)>", dts)]
        self.assertEqual(len(phs), len(set(phs)), "duplicate phandle in real hybrid DTS")

        for cs_path in (
            "/soc/replicator@6046000",
            "/soc/replicator@6b06000",
            "/soc/tmc@6048000",
            "/soc/tmc@6b05000",
            "/soc/dummy_sink",
        ):
            cs_blk = _node_text(dts, cs_path)
            self.assertIn('status = "disabled";', cs_blk, f"{cs_path} should be disabled in real hybrid DTS")

        for tbu_node in (
            "anoc_1_tbu@15185000",
            "anoc_2_tbu@15189000",
            "mnoc_hf_0_tbu@1518d000",
            "mnoc_hf_1_tbu@15191000",
            "compute_dsp_1_tbu@15195000",
            "compute_dsp_0_tbu@15199000",
            "adsp_tbu@1519d000",
            "anoc_1_pcie_tbu@151a1000",
            "mnoc_sf_0_tbu@151a5000",
            "mnoc_sf_1_tbu@151a9000",
        ):
            tbu_blk = _node_text(dts, f"/soc/apps-smmu@15000000/{tbu_node}")
            self.assertIn('status = "disabled";', tbu_blk, f"{tbu_node} should be disabled in real hybrid DTS")

        # Keep #56 PMIC ADC and temp-alarm disabled-stock + -ml nodes intact.
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/qcom,spmi@c440000/qcom,pmk8350@0/vadc@3100"))
        self.assertIn("channel@403", _node_text(dts, "/soc/qcom,spmi@c440000/qcom,pmk8350@0/adc-ml@3100"))
        flash_blk = _node_text(dts, "/soc/qcom,spmi@c440000/qcom,pm8350c@2/led-controller-ml@ee00")
        self.assertIn('compatible = "qcom,pm8350c-flash-led", "qcom,spmi-flash-led";', flash_blk)
        self.assertIn("led-sources = <1>;", flash_blk)
        self.assertIn("led-sources = <2>;", flash_blk)
        self.assertNotIn('status = "disabled"', flash_blk)

        # #76: /soc/qcom,turing@0x98900000 drops stale 1-cell downstream interconnects.
        turing_blk = _node_text(dts, "/soc/qcom,turing@0x98900000")
        self.assertNotIn("interconnects", turing_blk)
        self.assertIn('compatible = "qcom,pil-tz-generic";', turing_blk)
        self.assertNotIn('status = "disabled"', turing_blk)

        # #77: /soc/qcom,qmp-aop@c300000 stays mainline AOSS QMP without #mbox-cells,
        # and the 9 unbound downstream QMP-mailbox consumers drop stale mboxes/mbox-names.
        qmp_blk = _node_text(dts, "/soc/qcom,qmp-aop@c300000")
        self.assertIn('compatible = "qcom,sm8350-aoss-qmp", "qcom,aoss-qmp";', qmp_blk)
        self.assertIn("#clock-cells = <0>;", qmp_blk)
        self.assertIn("mboxes = <0x2d 0x00 0x00>;", qmp_blk)
        self.assertNotIn("#mbox-cells", qmp_blk)
        for path in (
            "/mem-offline",
            "/soc/qcom,aopclk",
            "/soc/aop-msg-client",
            "/soc/qcom,cpu4-cpu-ddr-qoslat",
            "/soc/qcom,cpu7-cpu-ddr-qoslatfloor",
            "/soc/qcom,spss@1880000",
            "/soc/ddr-stats@c300000",
            "/soc/sys-pm-vx@c320000",
            "/soc/qcom,kgsl-ddr-qos",
        ):
            blk = _node_text(dts, path)
            self.assertNotIn("mboxes", blk, f"{path} should drop stale mboxes in real hybrid DTS")
            self.assertNotIn("mbox-names", blk, f"{path} should drop stale mbox-names in real hybrid DTS")
        self.assertIsNone(re.search(r"mboxes\s*=\s*<0x0?2\b", dts))

        # #156: FSA4480 typec-mux@42 under i2c-ml@a94000 + pmic-glink port@2 + wcd938x port
        fsa_blk = _node_text(dts, "/soc/geniqup-ml@ac0000/i2c-ml@a94000/typec-mux@42")
        self.assertIn('compatible = "fcs,fsa4480";', fsa_blk)
        self.assertIn("reg = <0x42>;", fsa_blk)
        self.assertIn("vcc-supply = <0x71c>;", fsa_blk)
        self.assertIn("mode-switch;", fsa_blk)
        self.assertIn("orientation-switch;", fsa_blk)
        self.assertIn("remote-endpoint = <0x7f1>;", fsa_blk)
        self.assertIn('status = "disabled";', _node_text(dts, "/soc/i2c@a94000"))

        port2_blk = _node_text(dts, "/soc/qcom,pmic_glink/connector@0/ports/port@2")
        self.assertIn("remote-endpoint = <0x7f0>;", port2_blk)
        self.assertIn("remote-endpoint = <0x7f2>;", port2_blk)

        wcd_blk = _node_text(dts, "/audio-codec-ml")
        self.assertIn("mode-switch;", wcd_blk)
        self.assertIn("orientation-switch;", wcd_blk)
        self.assertIn("remote-endpoint = <0x7f3>;", wcd_blk)

        # #180: Q6Voice APR services (MVM/CVS/CVP) and VoiceMMode1 FE link
        mvm_blk = _node_text(dts, "/soc/remoteproc-ml@3000000/glink-edge/apr/service@9")
        self.assertIn('compatible = "qcom,q6mvm";', mvm_blk)
        self.assertIn('compatible = "qcom,q6voice-dais";', mvm_blk)
        self.assertIn("phandle = <0x7f9>;", mvm_blk)
        self.assertIn('compatible = "qcom,q6cvs";', _node_text(dts, "/soc/remoteproc-ml@3000000/glink-edge/apr/service@a"))
        self.assertIn('compatible = "qcom,q6cvp";', _node_text(dts, "/soc/remoteproc-ml@3000000/glink-edge/apr/service@b"))
        vm_blk = _node_text(dts, "/sound-ml/voicemmode1-dai-link")
        self.assertIn('link-name = "VoiceMMode1";', vm_blk)
        self.assertIn("sound-dai = <0x7f9 1>;", vm_blk)

        with tempfile.TemporaryDirectory() as td:
            dts_p = os.path.join(td, "hybrid.dts")
            dtb_p = os.path.join(td, "hybrid.dtb")
            with open(dts_p, "w", encoding="utf-8") as f:
                f.write(dts)
            subprocess.check_call(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb_p, dts_p])
            self.assertLessEqual(os.path.getsize(dtb_p), STOCK_DTB0_SLOT_SIZE)


if __name__ == "__main__":
    unittest.main()
