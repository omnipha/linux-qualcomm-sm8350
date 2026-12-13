#!/usr/bin/env python3
"""
Build a mainline-bootable hybrid DTB from Xiaomi Mi 11 (venus) stock vendor_boot_b dtb#0.

Why hybrid DTB?
  Xiaomi SM8350 ABL selects dtb#0 inside vendor_boot_b, applies dtbo_b[31]
  via phandles/fixups resolving against /__symbols__, and passes the merged DTB
  to the kernel. Replacing dtb#0 with a standalone mainline DTB causes ABL to
  reject the boot or drop back to fastboot because dtbo_b[31] fixups fail.

  Starting from stock dtb#0 and grafting mainline 7.3.8 compatible nodes
  ("*-ml") with high non-colliding phandles (>= 0x700) keeps stock node
  names, phandles, and /__symbols__ intact for ABL + dtbo_b[31] while booting
  mainline 7.3.8 directly on SM8350 hardware.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lemonadep_hybrid_dtb import (  # noqa: E402
    del_prop,
    extract_dtb0_from_vendor_boot_v3,
    insert_before_node,
    replace_node,
    replace_node_body,
    set_prop,
)

DEFAULT_BOOTARGS = (
    "earlycon=tty0,115200n8 console=ttyGS0 console=ttyMSM0,115200n8 console=tty0 "
    "loglevel=7 printk.time=1 clk_ignore_unused pd_ignore_unused nokaslr "
    "qcom_scm.download_mode=0 ramoops.ecc=16 panic_on_no_udc=1 panic=5 oops=panic "
    "venus_watchdog=600"
)

# Stock dtb#0 -> venus phandles verified from vendor_boot_b dtb#0:
#   GIC:        0x01  (/soc/interrupt-controller@17a00000)
#   TCSR:       0x02  (/soc/syscon@1fc0000)
#   CPUFREQ_HW: 0x03  (/soc/qcom,cpufreq-hw)
#   APPS_SMMU:  0x28  (/soc/apps-smmu@15000000)
#   PDC:        0x29  (/soc/interrupt-controller@b220000)
#   AOSS_QMP:   0x2d  (/soc/qcom,qmp-aop@c300000)
#   GCC:        0x2e  (/soc/qcom,gcc@100000)
#   TLMM:       0x90  (/soc/pinctrl@f000000)
#   XO_BOARD:   0x3b9 (/soc/clocks/xo-board)
#   SLEEP_CLK:  0x3ba (/soc/clocks/sleep-clk)
#
# Mainline ("-ml") phandles allocated >= 0x700 (stock dtb#0 max is 0x566).


def build_hybrid_dts(stock_dtb0: bytes, bootargs: str) -> str:
    """Transform decompiled stock venus dtb#0 DTS into a mainline hybrid DTS."""
    with tempfile.TemporaryDirectory() as td:
        in_dtb = os.path.join(td, "stock0.dtb")
        with open(in_dtb, "wb") as f:
            f.write(stock_dtb0)
        dts = subprocess.check_output(
            ["dtc", "-I", "dtb", "-O", "dts", in_dtb],
            stderr=subprocess.DEVNULL,
        ).decode("utf-8")

    # 1. /chosen: simple-framebuffer at venus splash_region (0xe2a00000, 1440x3200) + bootargs.
    chosen_new = f"""\tchosen {{
\t\t#address-cells = <0x02>;
\t\t#size-cells = <0x02>;
\t\tranges;
\t\tstdout-path = "framebuffer0";
\t\tbootargs = "{bootargs}";

\t\tframebuffer@e2a00000 {{
\t\t\tcompatible = "simple-framebuffer";
\t\t\treg = <0x00 0xe2a00000 0x00 0x2300000>;
\t\t\twidth = <1440>;
\t\t\theight = <3200>;
\t\t\tstride = <5760>;
\t\t\tformat = "a8r8g8b8";
\t\t}};
\t}};"""
    dts = replace_node(dts, "/chosen", chosen_new)

    # 1b. Mark splash_region no-map (dtbo_b[31] fragment@124 overrides its reg to
    #     0xe2a00000+0x2300000) and declare ramoops@0xE9700000 in free System RAM.
    dts = replace_node_body(
        dts,
        "/reserved-memory/splash_region",
        lambda b: set_prop(b, "no-map", "\t\t\tno-map;"),
    )
    dts = insert_before_node(
        dts,
        "/reserved-memory/splash_region",
        "\t\tramoops@e9700000 {\n"
        "\t\t\tcompatible = \"ramoops\";\n"
        "\t\t\treg = <0x00 0xe9700000 0x00 0x280000>;\n"
        "\t\t\trecord-size = <0x40000>;\n"
        "\t\t\tconsole-size = <0x40000>;\n"
        "\t\t\tpmsg-size = <0x200000>;\n"
        "\t\t\tecc-size = <16>;\n"
        "\t\t\tno-map;\n"
        "\t\t};\n\n",
    )

    # 2. /cpus + cpufreq-hw (phandle 0x03) + tsens (phandles 0x47, 0x3f).
    def _clean_cpus(blk: str) -> str:
        blk = re.sub(r'(?m)^\t{3}power-domains = <[^>]+>;\n', "", blk)
        blk = re.sub(r'(?m)^\t{3}power-domain-names = "psci";\n', "", blk)
        blk = re.sub(
            r'(?m)^(\t{3}qcom,freq-domain = <0x03 )(0x0[0-2]) 0x04>;\n',
            r'\1\2>;\n\t\t\tclocks = <0x03 \2>;\n',
            blk,
        )
        return blk

    dts = replace_node_body(dts, "/cpus", _clean_cpus)

    def _cpufreq(blk: str) -> str:
        blk = set_prop(
            blk,
            "compatible",
            '\t\t\tcompatible = "qcom,sm8350-cpufreq-epss", "qcom,cpufreq-epss";',
        )
        blk = set_prop(blk, "clocks", "\t\t\tclocks = <0x701 0x00 0x2e 39>;")
        blk = set_prop(blk, "clock-names", '\t\t\tclock-names = "xo", "alternate";')
        blk = set_prop(
            blk,
            "interrupt-names",
            '\t\t\tinterrupt-names = "dcvsh-irq-0", "dcvsh-irq-1", "dcvsh-irq-2";',
        )
        blk = set_prop(
            blk,
            "#freq-domain-cells",
            "\t\t\t#freq-domain-cells = <1>;\n\t\t\t#clock-cells = <1>;",
        )
        blk = del_prop(blk, "qcom,lut-row-size")
        blk = del_prop(blk, "qcom,skip-enable-check")
        return blk

    dts = replace_node_body(dts, "/soc/qcom,cpufreq-hw", _cpufreq)

    def _tsens0(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-tsens", "qcom,tsens-v2";')
        blk = set_prop(blk, "reg", "\t\t\treg = <0xc263000 0x1ff 0xc222000 0x08>;")
        blk = del_prop(blk, "reg-names")
        blk = set_prop(blk, "#qcom,sensors", "\t\t\t#qcom,sensors = <15>;")
        blk = set_prop(blk, "interrupts-extended", "\t\t\tinterrupts-extended = <0x29 26 4 0x29 28 4>;")
        blk = set_prop(blk, "interrupt-names", '\t\t\tinterrupt-names = "uplow", "critical";')
        return blk

    def _tsens1(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-tsens", "qcom,tsens-v2";')
        blk = set_prop(blk, "reg", "\t\t\treg = <0xc265000 0x1ff 0xc223000 0x08>;")
        blk = del_prop(blk, "reg-names")
        blk = set_prop(blk, "#qcom,sensors", "\t\t\t#qcom,sensors = <14>;")
        blk = set_prop(blk, "interrupts-extended", "\t\t\tinterrupts-extended = <0x29 27 4 0x29 29 4>;")
        blk = set_prop(blk, "interrupt-names", '\t\t\tinterrupt-names = "uplow", "critical";')
        return blk

    dts = replace_node_body(dts, "/soc/tsens@c222000", _tsens0)
    dts = replace_node_body(dts, "/soc/tsens@c223000", _tsens1)

    # 3. /firmware/scm: preserve qcom,dload-mode = <0x02 0x13000> (TCSR) for clean reset.
    dts = replace_node_body(
        dts,
        "/firmware/scm",
        lambda b: set_prop(b, "compatible", '\t\t\tcompatible = "qcom,scm-sm8350", "qcom,scm";'),
    )

    # 4. PDC (phandle 0x29): enable mainline qcom-pdc.
    dts = replace_node_body(
        dts,
        "/soc/interrupt-controller@b220000",
        lambda b: set_prop(b, "compatible", '\t\t\tcompatible = "qcom,sm8350-pdc", "qcom,pdc";'),
    )

    # 5. TLMM (phandle 0x90): use APPS non-secure tile 0x0f100000 (not 0x0f000000 XPU!).
    def _tlmm(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-tlmm";')
        blk = set_prop(
            blk,
            "reg",
            "\t\t\treg = <0xf100000 0x300000>;\n"
            "\t\t\tgpio-ranges = <0x90 0x00 0x00 204>;\n"
            "\t\t\tgpio-reserved-ranges = <52 8>;",
        )
        return blk

    dts = replace_node_body(dts, "/soc/pinctrl@f000000", _tlmm)

    # 6. apps-smmu (phandle 0x28): mainline arm,mmu-500.
    def _smmu(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-smmu-500", "arm,mmu-500";')
        blk = set_prop(blk, "reg", "\t\t\treg = <0x15000000 0x100000>;")
        blk = del_prop(blk, "reg-names")
        blk = del_prop(blk, "interconnects")
        return blk

    dts = replace_node_body(dts, "/soc/apps-smmu@15000000", _smmu)

    # Avoid arm-smmu hijacking active bootloader display splash SIDs.
    for iommu_stub in (
        "/soc/qcom,smmu_sde_unsec_cb",
        "/soc/qcom,smmu_sde_sec_cb",
        "/soc/qcom,cam_smmu/msm_cam_smmu_ife",
        "/soc/qcom,cam_smmu/msm_cam_smmu_jpeg",
        "/soc/qcom,cam_smmu/msm_cam_smmu_icp",
        "/soc/qcom,cam_smmu/msm_cam_smmu_cpas_cdm",
    ):
        try:
            dts = replace_node_body(dts, iommu_stub, lambda b: del_prop(b, "iommus"))
        except KeyError:
            pass

    # 7. gcc@100000 (phandle 0x2e): mainline qcom,gcc-sm8350.
    gcc_new = """\t\tqcom,gcc@100000 {
\t\t\tcompatible = "qcom,gcc-sm8350";
\t\t\treg = <0x100000 0x1f0000>;
\t\t\tclocks = <0x701 0x00 0x3ba 0x731 0x00 0x731 0x01 0x731 0x02>;
\t\t\tclock-names = "bi_tcxo", "sleep_clk", "ufs_phy_rx_symbol_0_clk", "ufs_phy_rx_symbol_1_clk", "ufs_phy_tx_symbol_0_clk";
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x2e>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,gcc@100000", gcc_new)

    # 8. Root vph-pwr-regulator + RPMh clk/power/regulators inside /soc/rsc@18200000.
    top_vph = """\tvph-pwr-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "vph_pwr";
\t\tregulator-min-microvolt = <3700000>;
\t\tregulator-max-microvolt = <3700000>;
\t\tregulator-always-on;
\t\tregulator-boot-on;
\t\tphandle = <0x700>;
\t};

"""
    dts = insert_before_node(dts, "/soc", top_vph)

    rpmh_children = """
\t\t\tclock-controller-ml {
\t\t\t\tcompatible = "qcom,sm8350-rpmh-clk";
\t\t\t\t#clock-cells = <0x01>;
\t\t\t\tclock-names = "xo";
\t\t\t\tclocks = <0x3b9>;
\t\t\t\tphandle = <0x701>;
\t\t\t};

\t\t\tpower-controller-ml {
\t\t\t\tcompatible = "qcom,sm8350-rpmhpd";
\t\t\t\t#power-domain-cells = <0x01>;
\t\t\t\toperating-points-v2 = <0x703>;
\t\t\t\tphandle = <0x702>;

\t\t\t\topp-table {
\t\t\t\t\tcompatible = "operating-points-v2";
\t\t\t\t\tphandle = <0x703>;

\t\t\t\t\topp1 { opp-level = <16>; };
\t\t\t\t\topp2 { opp-level = <48>; };
\t\t\t\t\topp3 { opp-level = <64>; };
\t\t\t\t\topp4 { opp-level = <128>; phandle = <0x704>; };
\t\t\t\t\topp5 { opp-level = <192>; phandle = <0x705>; };
\t\t\t\t\topp6 { opp-level = <256>; phandle = <0x706>; };
\t\t\t\t};
\t\t\t};

\t\t\tregulators-0-ml {
\t\t\t\tcompatible = "qcom,pm8350-rpmh-regulators";
\t\t\t\tqcom,pmic-id = "b";
\t\t\t\tvdd-s1-supply = <0x700>;
\t\t\t\tvdd-s2-supply = <0x700>;
\t\t\t\tvdd-s3-supply = <0x700>;
\t\t\t\tvdd-s4-supply = <0x700>;
\t\t\t\tvdd-s5-supply = <0x700>;
\t\t\t\tvdd-s6-supply = <0x700>;
\t\t\t\tvdd-s7-supply = <0x700>;
\t\t\t\tvdd-s8-supply = <0x700>;
\t\t\t\tvdd-s9-supply = <0x700>;
\t\t\t\tvdd-s10-supply = <0x700>;
\t\t\t\tvdd-s11-supply = <0x700>;
\t\t\t\tvdd-s12-supply = <0x700>;
\t\t\t\tvdd-l1-l4-supply = <0x70b>;
\t\t\t\tvdd-l2-l7-supply = <0x71c>;
\t\t\t\tvdd-l3-l5-supply = <0x71c>;
\t\t\t\tvdd-l6-l9-l10-supply = <0x70b>;
\t\t\t\tvdd-l8-supply = <0x71b>;

\t\t\t\tsmps11 {
\t\t\t\t\tregulator-name = "vreg_s11b_0p95";
\t\t\t\t\tregulator-min-microvolt = <752000>;
\t\t\t\t\tregulator-max-microvolt = <1012000>;
\t\t\t\t\tphandle = <0x70b>;
\t\t\t\t};

\t\t\t\tsmps12 {
\t\t\t\t\tregulator-name = "vreg_s12b_1p25";
\t\t\t\t\tregulator-min-microvolt = <1224000>;
\t\t\t\t\tregulator-max-microvolt = <1360000>;
\t\t\t\t\tphandle = <0x70c>;
\t\t\t\t};

\t\t\t\tldo2 {
\t\t\t\t\tregulator-name = "vreg_l2b_3p07";
\t\t\t\t\tregulator-min-microvolt = <3072000>;
\t\t\t\t\tregulator-max-microvolt = <3072000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x712>;
\t\t\t\t};

\t\t\t\tldo5 {
\t\t\t\t\tregulator-name = "vreg_l5b_0p88";
\t\t\t\t\tregulator-min-microvolt = <880000>;
\t\t\t\t\tregulator-max-microvolt = <888000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x715>;
\t\t\t\t};

\t\t\t\tldo6 {
\t\t\t\t\tregulator-name = "vreg_l6b_1p2";
\t\t\t\t\tregulator-min-microvolt = <1200000>;
\t\t\t\t\tregulator-max-microvolt = <1208000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x716>;
\t\t\t\t};

\t\t\t\tldo7 {
\t\t\t\t\tregulator-name = "vreg_l7b_2p96";
\t\t\t\t\tregulator-min-microvolt = <2400000>;
\t\t\t\t\tregulator-max-microvolt = <3008000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x717>;
\t\t\t\t};

\t\t\t\tldo9 {
\t\t\t\t\tregulator-name = "vreg_l9b_1p2";
\t\t\t\t\tregulator-min-microvolt = <1200000>;
\t\t\t\t\tregulator-max-microvolt = <1200000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x719>;
\t\t\t\t};
\t\t\t};

\t\t\tregulators-1-ml {
\t\t\t\tcompatible = "qcom,pm8350c-rpmh-regulators";
\t\t\t\tqcom,pmic-id = "c";
\t\t\t\tvdd-s1-supply = <0x700>;
\t\t\t\tvdd-s2-supply = <0x700>;
\t\t\t\tvdd-s3-supply = <0x700>;
\t\t\t\tvdd-s4-supply = <0x700>;
\t\t\t\tvdd-s5-supply = <0x700>;
\t\t\t\tvdd-s6-supply = <0x700>;
\t\t\t\tvdd-s7-supply = <0x700>;
\t\t\t\tvdd-s8-supply = <0x700>;
\t\t\t\tvdd-s9-supply = <0x700>;
\t\t\t\tvdd-s10-supply = <0x700>;
\t\t\t\tvdd-l1-l12-supply = <0x71a>;
\t\t\t\tvdd-l2-l8-supply = <0x71a>;
\t\t\t\tvdd-l3-l4-l5-l7-l13-supply = <0x71c>;
\t\t\t\tvdd-l6-l9-l11-supply = <0x71c>;
\t\t\t\tvdd-l10-supply = <0x70c>;
\t\t\t\tvdd-bob-supply = <0x700>;

\t\t\t\tsmps1 {
\t\t\t\t\tregulator-name = "vreg_s1c_1p86";
\t\t\t\t\tregulator-min-microvolt = <1800000>;
\t\t\t\t\tregulator-max-microvolt = <1952000>;
\t\t\t\t\tphandle = <0x71a>;
\t\t\t\t};

\t\t\t\tsmps2 {
\t\t\t\t\tregulator-name = "vreg_s2c_0p8";
\t\t\t\t\tregulator-min-microvolt = <640000>;
\t\t\t\t\tregulator-max-microvolt = <1000000>;
\t\t\t\t\tphandle = <0x71b>;
\t\t\t\t};

\t\t\t\tbob {
\t\t\t\t\tregulator-name = "vreg_bob";
\t\t\t\t\tregulator-min-microvolt = <3008000>;
\t\t\t\t\tregulator-max-microvolt = <3960000>;
\t\t\t\t\tregulator-initial-mode = <2>;
\t\t\t\t\tphandle = <0x71c>;
\t\t\t\t};

\t\t\t\tldo1 {
\t\t\t\t\tregulator-name = "vreg_l1c_1p8";
\t\t\t\t\tregulator-min-microvolt = <1800000>;
\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x71d>;
\t\t\t\t};
\t\t\t};
"""

    dts = replace_node_body(
        dts,
        "/soc/rsc@18200000",
        lambda b: b[:b.rfind("}")] + rpmh_children + b[b.rfind("}"):],
    )

    # 9. Replace large unused/conflicting stock nodes with minimal disabled stubs
    #    (preserving phandles so dtbo_b[31] applies and keeping DTB <= stock dtb#0 size).
    def _stub_disabled(blk: str) -> str:
        header = blk.splitlines()[0]
        ph = re.search(r'^\t{3}phandle = <0x[0-9a-f]+>;', blk, re.M)
        ph_line = f"\n{ph.group(0)}" if ph else ""
        return f'{header}\n\t\t\tstatus = "disabled";{ph_line}\n\t\t}};'

    for disable_path in [
        "/soc/ssusb@a800000",
        "/soc/hsphy@88e3000",
        "/soc/ssphy@88e8000",
        "/soc/ufshc@1d84000",
        "/soc/ufsphy_mem@1d87000",
        "/soc/qcom,kgsl-iommu@3da0000",
        "/soc/qcom,gmu@3d69000",
        "/soc/qcom,mdss_mdp@ae00000",
        "/soc/qcom,mdss_dsi_ctrl0@ae94000",
        "/soc/qcom,mdss_dsi_ctrl1@ae96000",
        "/soc/qcom,mdss_dsi_phy0@ae94900",
        "/soc/qcom,mdss_dsi_phy1@ae96900",
        "/soc/qcom,csiphy0",
        "/soc/qcom,csiphy1",
        "/soc/qcom,csiphy2",
        "/soc/qcom,csiphy3",
        "/soc/qcom,csiphy4",
        "/soc/qcom,csiphy5",
        "/soc/qcom,cam-isp",
        "/soc/qcom,csid0",
        "/soc/qcom,csid1",
        "/soc/qcom,csid2",
        "/soc/qcom,csid-lite0",
        "/soc/qcom,csid-lite1",
        "/soc/qcom,ife0",
        "/soc/qcom,ife1",
        "/soc/qcom,ife2",
        "/soc/qcom,ife-lite0",
        "/soc/qcom,ife-lite1",
    ]:
        try:
            dts = replace_node_body(dts, disable_path, _stub_disabled)
        except KeyError:
            pass

    # Disable stock ssusb@a600000, rsc@af20000, and glink nodes without deleting children
    # referenced by dtbo_b[31] (e.g. battery_charger, spmi_glink_debug).
    for path in ("/soc/ssusb@a600000", "/soc/rsc@af20000", "/soc/qcom,pmic_glink_log", "/soc/qcom,pmic_glink"):
        try:
            dts = replace_node_body(
                dts,
                path,
                lambda b: set_prop(b, "status", '\t\t\tstatus = "disabled";'),
            )
        except KeyError:
            pass

    # 10. Mainline PMK8350 PON keys (pwrkey + Vol-Down) under /soc/qcom,spmi@c440000.
    #     dtbo_b[31] provides sdam@7100/restart@48 and soc:reboot_reason (qcom,reboot-reason),
    #     which drivers/power/reset/nvmem-reboot-mode.c already matches directly.
    pmk8350_pon_ml = """
\t\t\tqcom,pmk8350@0 {
\t\t\t\tcompatible = "qcom,spmi-pmic";
\t\t\t\treg = <0x00 0x00>;
\t\t\t\t#address-cells = <0x01>;
\t\t\t\t#size-cells = <0x00>;

\t\t\t\tpon-ml@1300 {
\t\t\t\t\tcompatible = "qcom,pmk8350-pon";
\t\t\t\t\treg = <0x1300>, <0x800>;
\t\t\t\t\treg-names = "hlos", "pbs";

\t\t\t\t\tpwrkey {
\t\t\t\t\t\tcompatible = "qcom,pmk8350-pwrkey";
\t\t\t\t\t\tinterrupts = <0x00 0x13 0x07 0x03>;
\t\t\t\t\t\tlinux,code = <116>;
\t\t\t\t\t\tstatus = "okay";
\t\t\t\t\t};

\t\t\t\t\tresin {
\t\t\t\t\t\tcompatible = "qcom,pmk8350-resin";
\t\t\t\t\t\tinterrupts = <0x00 0x13 0x06 0x03>;
\t\t\t\t\t\tlinux,code = <114>;
\t\t\t\t\t\tstatus = "okay";
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
"""
    dts = replace_node_body(
        dts,
        "/soc/qcom,spmi@c440000",
        lambda b: b[:b.rfind("}")] + pmk8350_pon_ml + b[b.rfind("}"):],
    )

    # 11. Mainline UFS & USB 2.0 peripheral gadget nodes.
    ufs_ml_nodes = """\t\tufsphy-ml@1d87000 {
\t\t\tcompatible = "qcom,sm8350-qmp-ufs-phy";
\t\t\treg = <0x1d87000 0x1000>;
\t\t\tclocks = <0x701 0x00 0x2e 161 0x2e 134>;
\t\t\tclock-names = "ref", "ref_aux", "qref";
\t\t\tpower-domains = <0x2e 3>;
\t\t\tresets = <0x730 0>;
\t\t\treset-names = "ufsphy";
\t\t\tvdda-phy-supply = <0x715>;
\t\t\tvdda-pll-supply = <0x716>;
\t\t\t#clock-cells = <1>;
\t\t\t#phy-cells = <0>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x731>;
\t\t};

\t\tufshc-ml@1d84000 {
\t\t\tcompatible = "qcom,sm8350-ufshc", "qcom,ufshc", "jedec,ufs-2.0";
\t\t\treg = <0x1d84000 0x3000>;
\t\t\tinterrupts = <0 265 4>;
\t\t\tphys = <0x731>;
\t\t\tphy-names = "ufsphy";
\t\t\tlanes-per-direction = <2>;
\t\t\t#reset-cells = <1>;
\t\t\tresets = <0x2e 25>;
\t\t\treset-names = "rst";
\t\t\treset-gpios = <0x90 203 1>;
\t\t\tpower-domains = <0x2e 3>;
\t\t\tiommus = <0x28 0xe0 0>;
\t\t\tdma-coherent;
\t\t\tclock-names = "core_clk", "bus_aggr_clk", "iface_clk", "core_clk_unipro", "ref_clk", "tx_lane0_sync_clk", "rx_lane0_sync_clk", "rx_lane1_sync_clk";
\t\t\tclocks = <0x2e 155 0x2e 16 0x2e 154 0x2e 170 0x701 0 0x2e 168 0x2e 164 0x2e 166>;
\t\t\tfreq-table-hz = <75000000 300000000 0 0 0 0 75000000 300000000 0 0 0 0 0 0 0 0>;
\t\t\tvcc-supply = <0x717>;
\t\t\tvcc-max-microamp = <800000>;
\t\t\tvccq-supply = <0x719>;
\t\t\tvccq-max-microamp = <900000>;
\t\t\tvdd-hba-supply = <0x719>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x730>;
\t\t};

"""

    usb_ml_nodes = """\t\tphy-ml@88e3000 {
\t\t\tcompatible = "qcom,sm8350-usb-hs-phy", "qcom,usb-snps-hs-7nm-phy";
\t\t\treg = <0x88e3000 0x400>;
\t\t\tstatus = "okay";
\t\t\t#phy-cells = <0x00>;
\t\t\tclocks = <0x701 0x00>;
\t\t\tclock-names = "ref";
\t\t\tresets = <0x2e 20>;
\t\t\tvdda-pll-supply = <0x715>;
\t\t\tvdda18-supply = <0x71d>;
\t\t\tvdda33-supply = <0x712>;
\t\t\tphandle = <0x720>;
\t\t};

\t\tusb-ml@a6f8800 {
\t\t\tcompatible = "qcom,sm8350-dwc3", "qcom,dwc3";
\t\t\treg = <0xa6f8800 0x400>;
\t\t\tstatus = "okay";
\t\t\t#address-cells = <0x01>;
\t\t\t#size-cells = <0x01>;
\t\t\tranges;
\t\t\tqcom,select-utmi-as-pipe-clk;
\t\t\tclocks = <0x2e 23 0x2e 173 0x2e 18 0x2e 179 0x2e 176>;
\t\t\tclock-names = "cfg_noc", "core", "iface", "sleep", "mock_utmi";
\t\t\tassigned-clocks = <0x2e 176 0x2e 173>;
\t\t\tassigned-clock-rates = <19200000 200000000>;
\t\t\tinterrupts-extended = <0x01 0 130 4 0x01 0 131 4 0x29 14 3 0x29 15 3 0x29 17 4>;
\t\t\tinterrupt-names = "pwr_event", "hs_phy_irq", "dp_hs_phy_irq", "dm_hs_phy_irq", "ss_phy_irq";
\t\t\tpower-domains = <0x2e 4>;
\t\t\tresets = <0x2e 26>;

\t\t\tusb@a600000 {
\t\t\t\tcompatible = "snps,dwc3";
\t\t\t\treg = <0xa600000 0xe000>;
\t\t\t\tinterrupts = <0 133 4>;
\t\t\t\tiommus = <0x28 0 0>;
\t\t\t\tdr_mode = "peripheral";
\t\t\t\tmaximum-speed = "high-speed";
\t\t\t\tphys = <0x720>;
\t\t\t\tphy-names = "usb2-phy";
\t\t\t\tsnps,dis_u2_susphy_quirk;
\t\t\t\tsnps,dis_u3_susphy_quirk;
\t\t\t\tsnps,dis_enblslpm_quirk;
\t\t\t\tsnps,dis-u1-entry-quirk;
\t\t\t\tsnps,dis-u2-entry-quirk;
\t\t\t};
\t\t};

"""

    dts = insert_before_node(dts, "/soc/ufshc@1d84000", ufs_ml_nodes)
    dts = insert_before_node(dts, "/soc/ssusb@a600000", usb_ml_nodes)

    return dts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stock-vendor-boot", required=True, help="stock v3 vendor_boot_b.img")
    ap.add_argument("--bootargs", default=DEFAULT_BOOTARGS, help="kernel bootargs")
    ap.add_argument("--out-dtb", required=True, help="output compiled hybrid DTB")
    ap.add_argument("--out-dts", help="optional output hybrid DTS")
    args = ap.parse_args()

    stock_dtb0 = extract_dtb0_from_vendor_boot_v3(args.stock_vendor_boot)
    hybrid_dts = build_hybrid_dts(stock_dtb0, args.bootargs)

    with tempfile.TemporaryDirectory() as td:
        dts_path = args.out_dts or os.path.join(td, "hybrid.dts")
        with open(dts_path, "w") as f:
            f.write(hybrid_dts)
        subprocess.check_call(
            ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", args.out_dtb, dts_path]
        )
    print(f"Generated hybrid DTB: {args.out_dtb} ({os.path.getsize(args.out_dtb)} B)")


if __name__ == "__main__":
    main()
