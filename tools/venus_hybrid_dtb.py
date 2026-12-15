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
        "\t\t};\n\n"
        "\t\tmemory@9f000000 {\n"
        "\t\t\tcompatible = \"qcom,rmtfs-mem\";\n"
        "\t\t\treg = <0x00 0x9f000000 0x00 0x300000>;\n"
        "\t\t\tno-map;\n"
        "\t\t\tqcom,client-id = <1>;\n"
        "\t\t\tqcom,vmid = <15>;\n"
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

    # 5. TLMM (phandle 0x90): use APPS non-secure tile 0x0f100000 (not 0x0f000000 XPU!),
    #    reserve TZ GPIOs, and add mainline display TE / reset pinctrl states.
    tlmm_ml_children = """
\t\t\tmdp-vsync-ml-state {
\t\t\t\tpins = "gpio82";
\t\t\t\tfunction = "mdp_vsync";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-down;
\t\t\t\tphandle = <0x74e>;
\t\t\t};

\t\t\tpanel-reset-ml-state {
\t\t\t\tpins = "gpio24";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <8>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x74f>;
\t\t\t};

\t\t\tqup-i2c13-default-ml-state {
\t\t\t\tpins = "gpio0", "gpio1";
\t\t\t\tfunction = "qup13";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7c0>;
\t\t\t};

\t\t\tqup-spi11-ml-state {
\t\t\t\tpins = "gpio48", "gpio49", "gpio50", "gpio51";
\t\t\t\tfunction = "qup11";
\t\t\t\tdrive-strength = <6>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x771>;
\t\t\t};

\t\t\tts-active-ml-state {
\t\t\t\tpins = "gpio22", "gpio23";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <8>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x772>;
\t\t\t};

\t\t\twlan-en-ml-state {
\t\t\t\tpins = "gpio64";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <16>;
\t\t\t\toutput-low;
\t\t\t\tbias-pull-down;
\t\t\t\tphandle = <0x77e>;
\t\t\t};

\t\t\tbt-en-ml-state {
\t\t\t\tpins = "gpio65";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <16>;
\t\t\t\toutput-low;
\t\t\t\tbias-pull-down;
\t\t\t\tphandle = <0x77f>;
\t\t\t};

\t\t\tpcie0-default-ml-state {
\t\t\t\tphandle = <0x780>;

\t\t\t\tperst-pins {
\t\t\t\t\tpins = "gpio94";
\t\t\t\t\tfunction = "gpio";
\t\t\t\t\tdrive-strength = <2>;
\t\t\t\t\tbias-pull-down;
\t\t\t\t};

\t\t\t\tclkreq-pins {
\t\t\t\t\tpins = "gpio95";
\t\t\t\t\tfunction = "pcie0_clkreqn";
\t\t\t\t\tdrive-strength = <2>;
\t\t\t\t\tbias-pull-up;
\t\t\t\t};

\t\t\t\twake-pins {
\t\t\t\t\tpins = "gpio96";
\t\t\t\t\tfunction = "gpio";
\t\t\t\t\tdrive-strength = <2>;
\t\t\t\t\tbias-pull-up;
\t\t\t\t};
\t\t\t};

\t\t\tuart18-default-ml-state {
\t\t\t\tphandle = <0x781>;

\t\t\t\tcts-pins {
\t\t\t\t\tpins = "gpio68";
\t\t\t\t\tfunction = "qup18";
\t\t\t\t\tbias-disable;
\t\t\t\t};

\t\t\t\trts-pins {
\t\t\t\t\tpins = "gpio69";
\t\t\t\t\tfunction = "qup18";
\t\t\t\t\tbias-disable;
\t\t\t\t};

\t\t\t\ttx-pins {
\t\t\t\t\tpins = "gpio70";
\t\t\t\t\tfunction = "qup18";
\t\t\t\t\tbias-disable;
\t\t\t\t};

\t\t\t\trx-pins {
\t\t\t\t\tpins = "gpio71";
\t\t\t\t\tfunction = "qup18";
\t\t\t\t\tbias-disable;
\t\t\t\t};
\t\t\t};

\t\t\tqup-i2c8-default-ml-state {
\t\t\t\tpins = "gpio36", "gpio37";
\t\t\t\tfunction = "qup8";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7d0>;
\t\t\t};

\t\t\twcd-default-ml-state {
\t\t\t\tpins = "gpio88";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <16>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7d1>;
\t\t\t};

\t\t\ttert-mi2s-active-ml-state {
\t\t\t\tphandle = <0x7d2>;

\t\t\t\tsck-pins {
\t\t\t\t\tpins = "gpio120";
\t\t\t\t\tfunction = "mi2s2_sck";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\tbias-disable;
\t\t\t\t};

\t\t\t\tdata0-pins {
\t\t\t\t\tpins = "gpio121";
\t\t\t\t\tfunction = "mi2s2_data0";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\tbias-disable;
\t\t\t\t};

\t\t\t\tws-pins {
\t\t\t\t\tpins = "gpio122";
\t\t\t\t\tfunction = "mi2s2_ws";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\tbias-disable;
\t\t\t\t};

\t\t\t\tdata1-pins {
\t\t\t\t\tpins = "gpio124";
\t\t\t\t\tfunction = "mi2s2_data1";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\tbias-disable;
\t\t\t\t};
\t\t\t};

\t\t\ttert-mi2s-sleep-ml-state {
\t\t\t\tpins = "gpio120", "gpio121", "gpio122", "gpio124";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-down;
\t\t\t\tphandle = <0x7d3>;
\t\t\t};

\t\t\tspkr-1-sd-n-active-ml-state {
\t\t\t\tpins = "gpio15";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <16>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7e8>;
\t\t\t};

\t\t\tspkr-2-sd-n-active-ml-state {
\t\t\t\tpins = "gpio42";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <16>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7e9>;
\t\t\t};

\t\t\tqup-spi1-default-ml-state {
\t\t\t\tpins = "gpio8", "gpio9", "gpio10", "gpio11";
\t\t\t\tfunction = "qup1";
\t\t\t\tdrive-strength = <6>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x791>;
\t\t\t};

\t\t\tqup-i2c6-default-ml-state {
\t\t\t\tpins = "gpio28", "gpio29";
\t\t\t\tfunction = "qup6";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x792>;
\t\t\t};

\t\t\taw8697-irq-ml-state {
\t\t\t\tpins = "gpio119";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tinput-enable;
\t\t\t\tphandle = <0x793>;
\t\t\t};

\t\t\tfp-int-ml-state {
\t\t\t\tpins = "gpio38";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-down;
\t\t\t\tinput-enable;
\t\t\t\tphandle = <0x794>;
\t\t\t};

\t\t\tcci0-default-ml-state {
\t\t\t\tpins = "gpio107", "gpio108", "gpio109", "gpio110";
\t\t\t\tfunction = "cci_i2c";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7c2>;
\t\t\t};

\t\t\tcci0-sleep-ml-state {
\t\t\t\tpins = "gpio107", "gpio108", "gpio109", "gpio110";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-down;
\t\t\t\tphandle = <0x7c3>;
\t\t\t};

\t\t\tcci1-default-ml-state {
\t\t\t\tpins = "gpio111", "gpio112", "gpio113", "gpio114";
\t\t\t\tfunction = "cci_i2c";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7c4>;
\t\t\t};

\t\t\tcci1-sleep-ml-state {
\t\t\t\tpins = "gpio111", "gpio112", "gpio113", "gpio114";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-down;
\t\t\t\tphandle = <0x7c5>;
\t\t\t};

\t\t\tcam-mclk2-default-ml-state {
\t\t\t\tpins = "gpio102";
\t\t\t\tfunction = "cam_mclk";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7f1>;
\t\t\t};

\t\t\tcam-mclk3-default-ml-state {
\t\t\t\tpins = "gpio103";
\t\t\t\tfunction = "cam_mclk";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7c6>;
\t\t\t};

\t\t\tcam-mclk5-default-ml-state {
\t\t\t\tpins = "gpio105";
\t\t\t\tfunction = "cam_mclk";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7c7>;
\t\t\t};

\t\t\tqup-i2c15-default-ml-state {
\t\t\t\tpins = "gpio60", "gpio61";
\t\t\t\tfunction = "qup15";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x798>;
\t\t\t};

\t\t\tnfc-default-ml-state {
\t\t\t\tpins = "gpio62", "gpio63", "gpio86", "gpio87";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x799>;
\t\t\t};
"""

    def _tlmm(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-tlmm";')
        blk = set_prop(
            blk,
            "reg",
            "\t\t\treg = <0xf100000 0x300000>;\n"
            "\t\t\tgpio-ranges = <0x90 0x00 0x00 204>;\n"
            "\t\t\tgpio-reserved-ranges = <52 8>;",
        )
        return blk[:blk.rfind("}")] + tlmm_ml_children + blk[blk.rfind("}"):]

    dts = replace_node_body(dts, "/soc/pinctrl@f000000", _tlmm)

    # 6. apps-smmu (phandle 0x28): mainline arm,mmu-500.
    def _smmu(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-smmu-500", "arm,mmu-500";')
        blk = set_prop(blk, "reg", "\t\t\treg = <0x15000000 0x100000>;")
        blk = del_prop(blk, "reg-names")
        blk = del_prop(blk, "interconnects")
        return blk

    dts = replace_node_body(dts, "/soc/apps-smmu@15000000", _smmu)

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
        try:
            dts = replace_node_body(
                dts,
                f"/soc/apps-smmu@15000000/{tbu_node}",
                lambda b: set_prop(b, "status", '\t\t\t\tstatus = "disabled";'),
            )
        except KeyError:
            pass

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
\t\t\tclocks = <0x701 0x00 0x3ba 0x782 0x731 0x00 0x731 0x01 0x731 0x02 0x721 0x00>;
\t\t\tclock-names = "bi_tcxo", "sleep_clk", "pcie_0_pipe_clk", "ufs_phy_rx_symbol_0_clk", "ufs_phy_rx_symbol_1_clk", "ufs_phy_tx_symbol_0_clk", "usb3_phy_wrapper_gcc_usb30_pipe_clk";
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x2e>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,gcc@100000", gcc_new)

    # 7a. dispcc@af00000 (phandle 0x30): mainline qcom,sm8350-dispcc.
    dispcc_new = """\t\tqcom,dispcc@af00000 {
\t\t\tcompatible = "qcom,sm8350-dispcc";
\t\t\treg = <0xaf00000 0x10000>;
\t\t\tclocks = <0x701 0x00 0x742 0x00 0x742 0x01>;
\t\t\tclock-names = "bi_tcxo", "dsi0_phy_pll_out_byteclk", "dsi0_phy_pll_out_dsiclk";
\t\t\tpower-domains = <0x702 6>;
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x30>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,dispcc@af00000", dispcc_new)

    # 7a1. gpucc@3d90000 (phandle 0x32): mainline qcom,sm8350-gpucc.
    gpucc_new = """\t\tqcom,gpucc@3d90000 {
\t\t\tcompatible = "qcom,sm8350-gpucc";
\t\t\treg = <0x3d90000 0x9000>;
\t\t\tclocks = <0x701 0x00 0x2e 39 0x2e 40>;
\t\t\tclock-names = "bi_tcxo", "gcc_gpu_gpll0_clk_src", "gcc_gpu_gpll0_div_clk_src";
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x32>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,gpucc@3d90000", gpucc_new)

    # 7a1b. camcc@ad00000 (phandle 0x31): mainline qcom,sm8350-camcc.
    camcc_new = """\t\tqcom,camcc@ad00000 {
\t\t\tcompatible = "qcom,sm8350-camcc";
\t\t\treg = <0xad00000 0x10000>;
\t\t\tclocks = <0x701 0x00 0x3ba>;
\t\t\tclock-names = "bi_tcxo", "sleep_clk";
\t\t\tpower-domains = <0x702 6>;
\t\t\trequired-opps = <0x704>;
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x31>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,camcc@ad00000", camcc_new)

    # 7a2. refgen-regulator@88e7000 (phandle 0xde): mainline qcom,sm8350-refgen-regulator.
    def _refgen(blk: str) -> str:
        blk = set_prop(
            blk,
            "compatible",
            '\t\t\tcompatible = "qcom,sm8350-refgen-regulator", "qcom,sm8250-refgen-regulator";',
        )
        blk = set_prop(blk, "reg", "\t\t\treg = <0x88e7000 0x84>;")
        return blk

    dts = replace_node_body(dts, "/soc/refgen-regulator@88e7000", _refgen)

    # 7b. Interconnects used by UFS, crypto, and MDSS/DPU.
    #     Stock bcm_voter inside /soc/rsc@18200000 has phandle 0x87.
    for icc_path, icc_compat in [
        ("/soc/interconnect@1500000", "qcom,sm8350-config-noc"),
        ("/soc/interconnect@1580000", "qcom,sm8350-mc-virt"),
        ("/soc/interconnect@1680000", "qcom,sm8350-system-noc"),
        ("/soc/interconnect@16e0000", "qcom,sm8350-aggre1-noc"),
        ("/soc/interconnect@1700000", "qcom,sm8350-aggre2-noc"),
        ("/soc/interconnect@1740000", "qcom,sm8350-mmss-noc"),
        ("/soc/interconnect@90e0000", "qcom,sm8350-dc-noc"),
        ("/soc/interconnect@9100000", "qcom,sm8350-gem-noc"),
    ]:
        def _icc(blk: str, c: str = icc_compat) -> str:
            blk = set_prop(blk, "compatible", f'\t\t\tcompatible = "{c}";')
            blk = set_prop(blk, "#interconnect-cells", "\t\t\t#interconnect-cells = <2>;")
            blk = del_prop(blk, "qcom,bcm-voter-names")
            blk = del_prop(blk, "clocks")
            blk = del_prop(blk, "clock-names")
            blk = set_prop(blk, "qcom,bcm-voters", "\t\t\tqcom,bcm-voters = <0x87>;")
            return blk

        dts = replace_node_body(dts, icc_path, _icc)

    # 8. Root vph-pwr + panel fixed regulators + RPMh clk/power/regulators inside /soc/rsc@18200000.
    top_vph = """\tvph-pwr-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "vph_pwr";
\t\tregulator-min-microvolt = <3700000>;
\t\tregulator-max-microvolt = <3700000>;
\t\tregulator-always-on;
\t\tregulator-boot-on;
\t\tphandle = <0x700>;
\t};

\tdisplay-panel-avdd-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "display_panel_avdd";
\t\tregulator-min-microvolt = <5500000>;
\t\tregulator-max-microvolt = <5500000>;
\t\tstartup-delay-us = <233>;
\t\tgpio = <0x90 12 0>;
\t\tenable-active-high;
\t\tregulator-boot-on;
\t\tphandle = <0x74c>;
\t};

\tdisplay-panel-vddd-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "display_panel_vddd";
\t\tregulator-min-microvolt = <1200000>;
\t\tregulator-max-microvolt = <1200000>;
\t\tgpio = <0x90 83 0>;
\t\tenable-active-high;
\t\tregulator-boot-on;
\t\tphandle = <0x74d>;
\t};

\ttouch-avdd-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "touch_avdd";
\t\tregulator-min-microvolt = <3300000>;
\t\tregulator-max-microvolt = <3300000>;
\t\tgpio = <0x90 132 0>;
\t\tenable-active-high;
\t\tphandle = <0x770>;
\t};

\tcamera-wide-vana-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "camera_wide_vana_ldo";
\t\tregulator-min-microvolt = <2800000>;
\t\tregulator-max-microvolt = <2800000>;
\t\tstartup-delay-us = <135>;
\t\tgpio = <0x90 12 0>;
\t\tenable-active-high;
\t\tvin-supply = <0x71c>;
\t\tphandle = <0x7c8>;
\t};

\tcamera-front-vdig-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "camera_front_vdig_ldo";
\t\tregulator-min-microvolt = <1050000>;
\t\tregulator-max-microvolt = <1050000>;
\t\tstartup-delay-us = <135>;
\t\tgpio = <0x90 93 0>;
\t\tenable-active-high;
\t\tvin-supply = <0x70c>;
\t\tphandle = <0x7c9>;
\t};

\tcamera-front-vana-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "camera_front_vana_ldo";
\t\tregulator-min-microvolt = <2800000>;
\t\tregulator-max-microvolt = <2800000>;
\t\tstartup-delay-us = <135>;
\t\tgpio = <0x90 66 0>;
\t\tenable-active-high;
\t\tvin-supply = <0x71c>;
\t\tphandle = <0x7ca>;
\t};

\tcamera-macro-vana-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "camera_macro_vana_ldo";
\t\tregulator-min-microvolt = <2800000>;
\t\tregulator-max-microvolt = <2800000>;
\t\tstartup-delay-us = <135>;
\t\tgpio = <0x90 34 0>;
\t\tenable-active-high;
\t\tvin-supply = <0x71c>;
\t\tphandle = <0x7cb>;
\t};

\twcn6855-pmu {
\t\tcompatible = "qcom,wcn6855-pmu";
\t\tpinctrl-names = "default";
\t\tpinctrl-0 = <0x77e 0x77f>;
\t\twlan-enable-gpios = <0x90 64 0>;
\t\tbt-enable-gpios = <0x90 65 0>;
\t\tswctrl-gpios = <0x90 153 0>;
\t\tvddio-supply = <0x70a>;
\t\tvddaon-supply = <0x785>;
\t\tvddpmu-supply = <0x70b>;
\t\tvddpmumx-supply = <0x785>;
\t\tvddpmucx-supply = <0x70b>;
\t\tvddrfa0p95-supply = <0x70b>;
\t\tvddrfa1p3-supply = <0x70c>;
\t\tvddrfa1p9-supply = <0x71a>;
\t\tvddpcie1p3-supply = <0x70c>;
\t\tvddpcie1p9-supply = <0x71a>;
\t\tphandle = <0x77d>;

\t\tregulators {
\t\t\tldo0 {
\t\t\t\tregulator-name = "vreg_pmu_rfa_cmn_0p8";
\t\t\t\tphandle = <0x773>;
\t\t\t};

\t\t\tldo1 {
\t\t\t\tregulator-name = "vreg_pmu_aon_0p8";
\t\t\t\tphandle = <0x774>;
\t\t\t};

\t\t\tldo2 {
\t\t\t\tregulator-name = "vreg_pmu_wlcx_0p8";
\t\t\t\tphandle = <0x775>;
\t\t\t};

\t\t\tldo3 {
\t\t\t\tregulator-name = "vreg_pmu_wlmx_0p8";
\t\t\t\tphandle = <0x776>;
\t\t\t};

\t\t\tldo4 {
\t\t\t\tregulator-name = "vreg_pmu_btcmx_0p8";
\t\t\t\tphandle = <0x777>;
\t\t\t};

\t\t\tldo5 {
\t\t\t\tregulator-name = "vreg_pmu_pcie_1p8";
\t\t\t\tphandle = <0x778>;
\t\t\t};

\t\t\tldo6 {
\t\t\t\tregulator-name = "vreg_pmu_pcie_0p9";
\t\t\t\tphandle = <0x779>;
\t\t\t};

\t\t\tldo7 {
\t\t\t\tregulator-name = "vreg_pmu_rfa_0p8";
\t\t\t\tphandle = <0x77a>;
\t\t\t};

\t\t\tldo8 {
\t\t\t\tregulator-name = "vreg_pmu_rfa_1p2";
\t\t\t\tphandle = <0x77b>;
\t\t\t};

\t\t\tldo9 {
\t\t\t\tregulator-name = "vreg_pmu_rfa_1p7";
\t\t\t\tphandle = <0x77c>;
\t\t\t};
\t\t};
\t};

\tfingerprint {
\t\tcompatible = "goodix,gf3626";
\t\tinterrupt-parent = <0x90>;
\t\tinterrupts = <38 1>;
\t\treset-gpios = <0x90 39 1>;
\t\tvdd-supply = <0x71f>;
\t\tfirmware-name = "goodixfp";
\t\tpinctrl-names = "default";
\t\tpinctrl-0 = <0x794>;
\t};

\topp-table-qup100mhz {
\t\tcompatible = "operating-points-v2";
\t\tphandle = <0x709>;

\t\topp-50000000 {
\t\t\topp-hz = /bits/ 64 <50000000>;
\t\t\trequired-opps = <0x707>;
\t\t};

\t\topp-75000000 {
\t\t\topp-hz = /bits/ 64 <75000000>;
\t\t\trequired-opps = <0x708>;
\t\t};

\t\topp-100000000 {
\t\t\topp-hz = /bits/ 64 <100000000>;
\t\t\trequired-opps = <0x704>;
\t\t};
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
\t\t\t\t\topp2 { opp-level = <48>; phandle = <0x707>; };
\t\t\t\t\topp3 { opp-level = <64>; phandle = <0x708>; };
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

\t\t\t\tsmps10 {
\t\t\t\t\tregulator-name = "vreg_s10b_1p8";
\t\t\t\t\tregulator-min-microvolt = <1800000>;
\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\tphandle = <0x70a>;
\t\t\t\t};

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

\t\t\t\tldo1 {
\t\t\t\t\tregulator-name = "vreg_l1b_0p88";
\t\t\t\t\tregulator-min-microvolt = <912000>;
\t\t\t\t\tregulator-max-microvolt = <920000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x711>;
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

\t\t\t\tldo2 {
\t\t\t\t\tregulator-name = "vreg_l2c_1p8";
\t\t\t\t\tregulator-min-microvolt = <1800000>;
\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x71e>;
\t\t\t\t};

\t\t\t\tldo11 {
\t\t\t\t\tregulator-name = "vreg_l11c_2p96";
\t\t\t\t\tregulator-min-microvolt = <2400000>;
\t\t\t\t\tregulator-max-microvolt = <3008000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x71f>;
\t\t\t\t};

\t\t\t\tldo12 {
\t\t\t\t\tregulator-name = "vreg_l12c_1p8";
\t\t\t\t\tregulator-min-microvolt = <1800000>;
\t\t\t\t\tregulator-max-microvolt = <2000000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x74a>;
\t\t\t\t};

\t\t\t\tldo13 {
\t\t\t\t\tregulator-name = "vreg_l13c_3p0";
\t\t\t\t\tregulator-min-microvolt = <3000000>;
\t\t\t\t\tregulator-max-microvolt = <3000000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x74b>;
\t\t\t\t};
\t\t\t};

\t\t\tregulators-2-ml {
\t\t\t\tcompatible = "qcom,pmr735a-rpmh-regulators";
\t\t\t\tqcom,pmic-id = "e";
\t\t\t\tvdd-s1-supply = <0x700>;
\t\t\t\tvdd-s2-supply = <0x700>;
\t\t\t\tvdd-s3-supply = <0x700>;
\t\t\t\tvdd-l7-bob-supply = <0x71c>;

\t\t\t\tsmps2 {
\t\t\t\t\tregulator-name = "vreg_s2e_0p85";
\t\t\t\t\tregulator-min-microvolt = <852000>;
\t\t\t\t\tregulator-max-microvolt = <1012000>;
\t\t\t\t\tphandle = <0x785>;
\t\t\t\t};

\t\t\t\tldo7 {
\t\t\t\t\tregulator-name = "vreg_l7e_2p8";
\t\t\t\t\tregulator-min-microvolt = <2800000>;
\t\t\t\t\tregulator-max-microvolt = <2800000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tregulator-boot-on;
\t\t\t\t\tregulator-always-on;
\t\t\t\t\tphandle = <0x786>;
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
        "/soc/qcom,lpass@17300000",
        "/soc/qcom,ssc@5c00000",
        "/soc/qcom,msm-ssc-sensors",
        "/soc/qcom,gpi-dma@800000",
        "/soc/qcom,gpi-dma@900000",
        "/soc/qcom,qupv3_0_geni_se@9c0000",
        "/soc/qcom,mss@8a800000",
        "/soc/qcom,ipa@1e00000",
        "/soc/qcom,gpi-dma@a00000",
        "/soc/qcom,qupv3_1_geni_se@ac0000",
        "/soc/qcom,pcie@1c00000",
        "/soc/qcom,cnss-qca6490@b0000000",
        "/soc/bt_qca6490",
        "/soc/qcom,qupv3_2_geni_se@8c0000",
        "/soc/qcom,qup_uart@890000",
        "/soc/qcom,kgsl-iommu@3da0000",
        "/soc/qcom,gmu@3d69000",
        "/soc/qcom,mdss_mdp@ae00000",
        "/soc/qcom,mdss_dsi_ctrl0@ae94000",
        "/soc/qcom,mdss_dsi_ctrl1@ae96000",
        "/soc/qcom,mdss_dsi_phy0@ae94900",
        "/soc/qcom,mdss_dsi_phy1@ae96900",
        "/soc/qcom,sde_rscc@af20000",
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
        "/soc/spi@a8c000",
    ]:
        try:
            dts = replace_node_body(dts, disable_path, _stub_disabled)
        except KeyError:
            pass

    # Disable stock ssusb@a600000 and glink log node without deleting children
    # referenced by dtbo_b[31] (e.g. spmi_glink_debug).
    for path in ("/soc/ssusb@a600000", "/soc/qcom,pmic_glink_log"):
        try:
            dts = replace_node_body(
                dts,
                path,
                lambda b: set_prop(b, "status", '\t\t\tstatus = "disabled";'),
            )
        except KeyError:
            pass

    # Disable stock i2c@a80000, i2c@a94000, i2c@998000, i2c@884000, spi@984000,
    # qcom,msm-audio-apr, and stock cci0/cci1 without dropping child nodes
    # referenced by dtbo_b[31] (cs35l41@40/@42, fsa4480@42, pm8008i/j,
    # aw8697_haptic@5A, ir-spi@0, sn-nci@28, cam-sensor0..3), and strip compatible
    # so dtbo_b[31] status = "ok" cannot bind duplicate drivers.
    for path in (
        "/soc/i2c@a80000",
        "/soc/i2c@a94000",
        "/soc/i2c@998000",
        "/soc/i2c@884000",
        "/soc/spi@984000",
        "/soc/qcom,msm-audio-apr",
        "/soc/qcom,cci0",
        "/soc/qcom,cci1",
    ):
        dts = replace_node_body(
            dts,
            path,
            lambda b: del_prop(set_prop(b, "status", '\t\t\tstatus = "disabled";'), "compatible"),
        )

    # Replace downstream /soc/qcom,pmic_glink with mainline SM8350 pmic-glink +
    # usb-c-connector wired to usb@a600000 (role-switch), phy-ml@88e8000
    # (orientation-switch), and fsa4480 typec-mux@42 (SBU/orientation switch).
    # Keep legacy child phandles (0xed/0xf0/0x29d) under a disabled sibling and
    # repoint /__symbols__ so dtbo_b[31] overlays do not pollute mainline pmic-glink.
    pmic_glink_ml = """\t\tqcom,pmic_glink {
\t\t\tcompatible = "qcom,sm8350-pmic-glink", "qcom,pmic-glink";
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <0>;
\t\t\torientation-gpios = <0x90 81 0>;
\t\t\tio-channels = <0x757 0x38f 0x757 0x311>;
\t\t\tio-channel-names = "vbat", "usbin_v";

\t\t\tconnector@0 {
\t\t\t\tcompatible = "usb-c-connector";
\t\t\t\treg = <0>;
\t\t\t\tpower-role = "dual";
\t\t\t\tdata-role = "dual";

\t\t\t\tports {
\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\tport@0 {
\t\t\t\t\t\treg = <0>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x722>;
\t\t\t\t\t\t\tphandle = <0x724>;
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tport@1 {
\t\t\t\t\t\treg = <1>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x723>;
\t\t\t\t\t\t\tphandle = <0x725>;
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tport@2 {
\t\t\t\t\t\treg = <2>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x729>;
\t\t\t\t\t\t\tphandle = <0x728>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tqcom,pmic_glink_legacy_stubs {
\t\t\tstatus = "disabled";

\t\t\tqcom,battery_charger {
\t\t\t\tstatus = "disabled";
\t\t\t\tphandle = <0xed>;
\t\t\t};

\t\t\tqcom,ucsi {
\t\t\t\tstatus = "disabled";

\t\t\t\tport {
\t\t\t\t\tendpoint {
\t\t\t\t\t\tphandle = <0xf0>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};

\t\t\tqcom,altmode {
\t\t\t\tstatus = "disabled";
\t\t\t\t#altmode-cells = <0x01>;
\t\t\t\tphandle = <0x29d>;
\t\t\t};
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,pmic_glink", pmic_glink_ml)

    def _pmic_glink_syms(blk: str) -> str:
        return (
            blk.replace(
                '"/soc/qcom,pmic_glink/qcom,battery_charger"',
                '"/soc/qcom,pmic_glink_legacy_stubs/qcom,battery_charger"',
            )
            .replace(
                '"/soc/qcom,pmic_glink/qcom,ucsi/port/endpoint"',
                '"/soc/qcom,pmic_glink_legacy_stubs/qcom,ucsi/port/endpoint"',
            )
            .replace(
                '"/soc/qcom,pmic_glink/qcom,altmode"',
                '"/soc/qcom,pmic_glink_legacy_stubs/qcom,altmode"',
            )
        )

    dts = replace_node_body(dts, "/__symbols__", _pmic_glink_syms)

    # Convert /soc/qcom,qmp-aop@c300000 (phandle 0x2d) to mainline qcom,sm8350-aoss-qmp
    # so ADSP remoteproc (qcom_q6v5_pas) can signal load-state via AOSS QMP, and strip
    # stale mboxes/mbox-names on unbound downstream QMP consumers (#77 pattern).
    def _aoss_qmp(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-aoss-qmp", "qcom,aoss-qmp";')
        blk = set_prop(blk, "#clock-cells", "\t\t\t#clock-cells = <0>;")
        for p in ("mbox-names", "reg-names", "label", "qcom,early-boot", "priority", "mbox-desc-offset", "#mbox-cells"):
            blk = del_prop(blk, p)
        return blk

    dts = replace_node_body(dts, "/soc/qcom,qmp-aop@c300000", _aoss_qmp)

    for qmp_consumer in (
        "/soc/qcom,aopclk",
        "/soc/aop-msg-client",
        "/soc/qcom,cpu4-cpu-ddr-qoslat",
        "/soc/qcom,cpu7-cpu-ddr-qoslatfloor",
        "/soc/qcom,mss@8a800000",
        "/soc/qcom,lpass@17300000",
        "/soc/qcom,ipa@1e00000",
        "/soc/qcom,ssc@5c00000",
        "/soc/qcom,spss@1880000",
        "/soc/ddr-stats@c300000",
        "/soc/sys-pm-vx@c320000",
        "/soc/qcom,kgsl-ddr-qos",
    ):
        try:
            dts = replace_node_body(
                dts,
                qmp_consumer,
                lambda b: del_prop(del_prop(b, "mboxes"), "mbox-names"),
            )
        except KeyError:
            pass

    # 10. Mainline PMK8350 PON/ADC7 and PM8350/PM8350C/PM8350B/PMR735A temp-alarm
    #     nodes under /soc/qcom,spmi@c440000.
    #     - Pre-disable stock dtbo_b[31] vadc@3100 (contains non-existent SID 5
    #       PMR735B channels 0x500/0x501/0x503 that stall VADC and mismatched
    #       pinctrl-0/1) and stock qcom,temp-alarm@a00 nodes (no status in dtbo).
    #     - Pre-disable qcom,pmr735b@5: PMR735B is unpopulated on venus (SID 5
    #       returns SPMI transaction failed 0x3 / pmic-spmi -5).
    #     - dtbo_b[31] provides sdam@7100/restart@48 and soc:reboot_reason.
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

\t\t\t\tvadc@3100 {
\t\t\t\t\tstatus = "disabled";
\t\t\t\t};

\t\t\t\tadc-ml@3100 {
\t\t\t\t\tcompatible = "qcom,spmi-adc7";
\t\t\t\t\treg = <0x3100>;
\t\t\t\t\t#address-cells = <0x01>;
\t\t\t\t\t#size-cells = <0x00>;
\t\t\t\t\tinterrupts = <0x00 0x31 0x00 0x01>;
\t\t\t\t\t#io-channel-cells = <0x01>;
\t\t\t\t\tphandle = <0x757>;

\t\t\t\t\tchannel@0 {
\t\t\t\t\t\treg = <0x00>;
\t\t\t\t\t\tlabel = "pmk8350_ref_gnd";
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@1 {
\t\t\t\t\t\treg = <0x01>;
\t\t\t\t\t\tlabel = "pmk8350_vref_1p25";
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@3 {
\t\t\t\t\t\treg = <0x03>;
\t\t\t\t\t\tlabel = "pmk8350_die_temp";
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@44 {
\t\t\t\t\t\treg = <0x44>;
\t\t\t\t\t\tlabel = "pmk8350_xo_therm";
\t\t\t\t\t\tqcom,ratiometric;
\t\t\t\t\t\tqcom,hw-settle-time = <200>;
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@103 {
\t\t\t\t\t\treg = <0x103>;
\t\t\t\t\t\tlabel = "pm8350_die_temp";
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@144 {
\t\t\t\t\t\treg = <0x144>;
\t\t\t\t\t\tlabel = "pm8350_msm_therm";
\t\t\t\t\t\tqcom,ratiometric;
\t\t\t\t\t\tqcom,hw-settle-time = <200>;
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@146 {
\t\t\t\t\t\treg = <0x146>;
\t\t\t\t\t\tlabel = "pm8350_hot_pocket_therm";
\t\t\t\t\t\tqcom,ratiometric;
\t\t\t\t\t\tqcom,hw-settle-time = <200>;
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@147 {
\t\t\t\t\t\treg = <0x147>;
\t\t\t\t\t\tlabel = "pm8350_wide_rfc_therm";
\t\t\t\t\t\tqcom,ratiometric;
\t\t\t\t\t\tqcom,hw-settle-time = <200>;
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@18e {
\t\t\t\t\t\treg = <0x18e>;
\t\t\t\t\t\tlabel = "pm8350_vph_pwr";
\t\t\t\t\t\tqcom,pre-scaling = <1 3>;
\t\t\t\t\t};

\t\t\t\t\tchannel@303 {
\t\t\t\t\t\treg = <0x303>;
\t\t\t\t\t\tlabel = "pm8350b_die_temp";
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@311 {
\t\t\t\t\t\treg = <0x311>;
\t\t\t\t\t\tlabel = "pm8350b_usb_in_v_div_16";
\t\t\t\t\t\tqcom,pre-scaling = <1 16>;
\t\t\t\t\t};

\t\t\t\t\tchannel@347 {
\t\t\t\t\t\treg = <0x347>;
\t\t\t\t\t\tlabel = "pm8350_cam_flash_therm";
\t\t\t\t\t\tqcom,ratiometric;
\t\t\t\t\t\tqcom,hw-settle-time = <200>;
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@34a {
\t\t\t\t\t\treg = <0x34a>;
\t\t\t\t\t\tlabel = "pm8350b_wl_chg_therm";
\t\t\t\t\t\tqcom,ratiometric;
\t\t\t\t\t\tqcom,hw-settle-time = <200>;
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@34b {
\t\t\t\t\t\treg = <0x34b>;
\t\t\t\t\t\tlabel = "pm8350b_usb_conn_therm";
\t\t\t\t\t\tqcom,ratiometric;
\t\t\t\t\t\tqcom,hw-settle-time = <200>;
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@38e {
\t\t\t\t\t\treg = <0x38e>;
\t\t\t\t\t\tlabel = "pm8350b_vph_pwr";
\t\t\t\t\t\tqcom,pre-scaling = <1 3>;
\t\t\t\t\t};

\t\t\t\t\tchannel@38f {
\t\t\t\t\t\treg = <0x38f>;
\t\t\t\t\t\tlabel = "pm8350b_vbat_sns";
\t\t\t\t\t\tqcom,pre-scaling = <1 3>;
\t\t\t\t\t};

\t\t\t\t\tchannel@403 {
\t\t\t\t\t\treg = <0x403>;
\t\t\t\t\t\tlabel = "pmr735a_die_temp";
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};

\t\t\t\t\tchannel@44b {
\t\t\t\t\t\treg = <0x44b>;
\t\t\t\t\t\tlabel = "pm8350b_rear_tof_therm";
\t\t\t\t\t\tqcom,ratiometric;
\t\t\t\t\t\tqcom,hw-settle-time = <200>;
\t\t\t\t\t\tqcom,pre-scaling = <1 1>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};

\t\t\tqcom,pm8350@1 {
\t\t\t\tcompatible = "qcom,spmi-pmic";
\t\t\t\treg = <0x01 0x00>;
\t\t\t\t#address-cells = <0x01>;
\t\t\t\t#size-cells = <0x00>;

\t\t\t\tqcom,temp-alarm@a00 {
\t\t\t\t\tstatus = "disabled";
\t\t\t\t};

\t\t\t\ttemp-alarm-ml@a00 {
\t\t\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\t\t\treg = <0xa00>;
\t\t\t\t\tinterrupts = <0x01 0x0a 0x00 0x03>;
\t\t\t\t\t#thermal-sensor-cells = <0x00>;
\t\t\t\t\tio-channels = <0x757 0x103>;
\t\t\t\t\tio-channel-names = "thermal";
\t\t\t\t\tphandle = <0x758>;
\t\t\t\t};
\t\t\t};

\t\t\tqcom,pm8350c@2 {
\t\t\t\tcompatible = "qcom,pm8350c", "qcom,spmi-pmic";
\t\t\t\treg = <0x02 0x00>;
\t\t\t\t#address-cells = <0x01>;
\t\t\t\t#size-cells = <0x00>;

\t\t\t\tqcom,temp-alarm@a00 {
\t\t\t\t\tstatus = "disabled";
\t\t\t\t};

\t\t\t\ttemp-alarm-ml@a00 {
\t\t\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\t\t\treg = <0xa00>;
\t\t\t\t\tinterrupts = <0x02 0x0a 0x00 0x03>;
\t\t\t\t\t#thermal-sensor-cells = <0x00>;
\t\t\t\t\tphandle = <0x75a>;
\t\t\t\t};

\t\t\t\tqcom,flash_led@ee00 {
\t\t\t\t\tstatus = "disabled";
\t\t\t\t};

\t\t\t\tled-controller-ml@ee00 {
\t\t\t\t\tcompatible = "qcom,pm8350c-flash-led", "qcom,spmi-flash-led";
\t\t\t\t\treg = <0xee00>;
\t\t\t\t\tstatus = "okay";

\t\t\t\t\tled-0 {
\t\t\t\t\t\tfunction = "flash";
\t\t\t\t\t\tcolor = <0>;
\t\t\t\t\t\tled-sources = <1>;
\t\t\t\t\t\tled-max-microamp = <500000>;
\t\t\t\t\t\tflash-max-microamp = <1500000>;
\t\t\t\t\t\tflash-max-timeout-us = <1280000>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};

\t\t\tqcom,pm8350b@3 {
\t\t\t\tcompatible = "qcom,spmi-pmic";
\t\t\t\treg = <0x03 0x00>;
\t\t\t\t#address-cells = <0x01>;
\t\t\t\t#size-cells = <0x00>;

\t\t\t\tqcom,temp-alarm@a00 {
\t\t\t\t\tstatus = "disabled";
\t\t\t\t};

\t\t\t\ttemp-alarm-ml@a00 {
\t\t\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\t\t\treg = <0xa00>;
\t\t\t\t\tinterrupts = <0x03 0x0a 0x00 0x03>;
\t\t\t\t\t#thermal-sensor-cells = <0x00>;
\t\t\t\t\tio-channels = <0x757 0x303>;
\t\t\t\t\tio-channel-names = "thermal";
\t\t\t\t\tphandle = <0x759>;
\t\t\t\t};
\t\t\t};

\t\t\tqcom,pmr735a@4 {
\t\t\t\tcompatible = "qcom,spmi-pmic";
\t\t\t\treg = <0x04 0x00>;
\t\t\t\t#address-cells = <0x01>;
\t\t\t\t#size-cells = <0x00>;

\t\t\t\tqcom,temp-alarm@a00 {
\t\t\t\t\tstatus = "disabled";
\t\t\t\t};

\t\t\t\ttemp-alarm-ml@a00 {
\t\t\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\t\t\treg = <0xa00>;
\t\t\t\t\tinterrupts = <0x04 0x0a 0x00 0x03>;
\t\t\t\t\t#thermal-sensor-cells = <0x00>;
\t\t\t\t\tio-channels = <0x757 0x403>;
\t\t\t\t\tio-channel-names = "thermal";
\t\t\t\t\tphandle = <0x75b>;
\t\t\t\t};
\t\t\t};

\t\t\tqcom,pmr735b@5 {
\t\t\t\tstatus = "disabled";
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

\t\tice-ml@1d88000 {
\t\t\tcompatible = "qcom,inline-crypto-engine";
\t\t\treg = <0x1d88000 0x18000>;
\t\t\tclocks = <0x2e 158 0x2e 154>;
\t\t\tclock-names = "core", "iface";
\t\t\tpower-domains = <0x2e 3>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x732>;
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
\t\t\tinterconnects = <0x8d 4 7 0x8a 1 7 0x8e 2 7 0x8f 43 7>;
\t\t\tinterconnect-names = "ufs-ddr", "cpu-ufs";
\t\t\tclock-names = "core_clk", "bus_aggr_clk", "iface_clk", "core_clk_unipro", "ref_clk", "tx_lane0_sync_clk", "rx_lane0_sync_clk", "rx_lane1_sync_clk";
\t\t\tclocks = <0x2e 155 0x2e 16 0x2e 154 0x2e 170 0x701 0 0x2e 168 0x2e 164 0x2e 166>;
\t\t\tfreq-table-hz = <75000000 300000000 0 0 0 0 75000000 300000000 0 0 0 0 0 0 0 0>;
\t\t\tqcom,ice = <0x732>;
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

\t\tphy-ml@88e8000 {
\t\t\tcompatible = "qcom,sm8350-qmp-usb3-dp-phy";
\t\t\treg = <0x88e8000 0x3000>;
\t\t\tstatus = "okay";
\t\t\tclocks = <0x2e 187 0x701 0x00 0x2e 189 0x2e 190>;
\t\t\tclock-names = "aux", "ref", "com_aux", "usb3_pipe";
\t\t\tresets = <0x2e 28 0x2e 30>;
\t\t\treset-names = "phy", "common";
\t\t\tvdda-phy-supply = <0x711>;
\t\t\tvdda-pll-supply = <0x716>;
\t\t\t#clock-cells = <0x01>;
\t\t\t#phy-cells = <0x01>;
\t\t\torientation-switch;
\t\t\tphandle = <0x721>;

\t\t\tports {
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tport@0 {
\t\t\t\t\treg = <0>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0x725>;
\t\t\t\t\t\tphandle = <0x723>;
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tport@1 {
\t\t\t\t\treg = <1>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0x726>;
\t\t\t\t\t\tphandle = <0x727>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tusb-ml@a6f8800 {
\t\t\tcompatible = "qcom,sm8350-dwc3", "qcom,dwc3";
\t\t\treg = <0xa6f8800 0x400>;
\t\t\tstatus = "okay";
\t\t\t#address-cells = <0x01>;
\t\t\t#size-cells = <0x01>;
\t\t\tranges;
\t\t\tclocks = <0x2e 23 0x2e 173 0x2e 18 0x2e 179 0x2e 176>;
\t\t\tclock-names = "cfg_noc", "core", "iface", "sleep", "mock_utmi";
\t\t\tassigned-clocks = <0x2e 176 0x2e 173>;
\t\t\tassigned-clock-rates = <19200000 200000000>;
\t\t\tinterrupts-extended = <0x01 0 130 4 0x01 0 131 4 0x29 14 3 0x29 15 3 0x29 17 4>;
\t\t\tinterrupt-names = "pwr_event", "hs_phy_irq", "dp_hs_phy_irq", "dm_hs_phy_irq", "ss_phy_irq";
\t\t\tpower-domains = <0x2e 4>;
\t\t\tresets = <0x2e 26>;
\t\t\tinterconnects = <0x8d 5 0 0x8a 1 0 0x8e 2 0 0x8f 44 0>;
\t\t\tinterconnect-names = "usb-ddr", "apps-usb";

\t\t\tusb@a600000 {
\t\t\t\tcompatible = "snps,dwc3";
\t\t\t\treg = <0xa600000 0xe000>;
\t\t\t\tinterrupts = <0 133 4>;
\t\t\t\tiommus = <0x28 0 0>;
\t\t\t\tdr_mode = "otg";
\t\t\t\tusb-role-switch;
\t\t\t\trole-switch-default-mode = "peripheral";
\t\t\t\tmaximum-speed = "super-speed";
\t\t\t\tphys = <0x720>, <0x721 0>;
\t\t\t\tphy-names = "usb2-phy", "usb3-phy";
\t\t\t\tsnps,dis_u2_susphy_quirk;
\t\t\t\tsnps,dis_u3_susphy_quirk;
\t\t\t\tsnps,dis_enblslpm_quirk;
\t\t\t\tsnps,dis-u1-entry-quirk;
\t\t\t\tsnps,dis-u2-entry-quirk;

\t\t\t\tports {
\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\tport@0 {
\t\t\t\t\t\treg = <0>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x724>;
\t\t\t\t\t\t\tphandle = <0x722>;
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tport@1 {
\t\t\t\t\t\treg = <1>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x727>;
\t\t\t\t\t\t\tphandle = <0x726>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tdma-controller-ml@900000 {
\t\t\tcompatible = "qcom,sm8350-gpi-dma", "qcom,sm6350-gpi-dma";
\t\t\t#dma-cells = <3>;
\t\t\treg = <0x900000 0x60000>;
\t\t\tinterrupts = <0 244 4 0 245 4 0 246 4 0 247 4 0 248 4 0 249 4 0 250 4 0 251 4 0 252 4 0 253 4 0 254 4 0 255 4>;
\t\t\tdma-channels = <12>;
\t\t\tdma-channel-mask = <0x7e>;
\t\t\tiommus = <0x28 0x5b6 0>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x790>;
\t\t};

\t\tgeniqup-ml@9c0000 {
\t\t\tcompatible = "qcom,geni-se-qup";
\t\t\treg = <0x9c0000 0x6000>;
\t\t\tclock-names = "m-ahb", "s-ahb";
\t\t\tclocks = <0x2e 121 0x2e 122>;
\t\t\tiommus = <0x28 0x5a3 0>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;
\t\t\tstatus = "okay";

\t\t\tspi-ml@984000 {
\t\t\t\tcompatible = "qcom,geni-spi";
\t\t\t\treg = <0x984000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x2e 79>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x791>;
\t\t\t\tinterrupts = <0 602 4>;
\t\t\t\tpower-domains = <0x702 0>;
\t\t\t\toperating-points-v2 = <0x709>;
\t\t\t\tdmas = <0x790 0 1 1 0x790 1 1 1>;
\t\t\t\tdma-names = "tx", "rx";
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\tirled@0 {
\t\t\t\t\tcompatible = "ir-spi-led";
\t\t\t\t\treg = <0>;
\t\t\t\t\tspi-max-frequency = <19200000>;
\t\t\t\t};
\t\t\t};

\t\t\ti2c-ml@998000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0x998000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x2e 89>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x792>;
\t\t\t\tinterrupts = <0 607 4>;
\t\t\t\tdmas = <0x790 0 6 3 0x790 1 6 3>;
\t\t\t\tdma-names = "tx", "rx";
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\thaptics@5a {
\t\t\t\t\tcompatible = "awinic,aw8697";
\t\t\t\t\treg = <0x5a>;
\t\t\t\t\tinterrupts-extended = <0x90 119 2>;
\t\t\t\t\treset-gpios = <0x90 155 0>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x793>;
\t\t\t\t\tawinic,f0-preset = <1700>;
\t\t\t\t\tawinic,f0-coefficient = <260>;
\t\t\t\t\tawinic,f0-calibration-percent = <7>;
\t\t\t\t\tawinic,drive-level = <73>;
\t\t\t\t\tawinic,f0-detection-play-time = <9>;
\t\t\t\t\tawinic,f0-detection-wait-time = <3>;
\t\t\t\t\tawinic,f0-detection-repeat = <1>;
\t\t\t\t\tawinic,f0-detection-trace = <31>;
\t\t\t\t\tawinic,boost-debug = /bits/ 8 <0x30 0xeb 0xd4>;
\t\t\t\t\tawinic,tset = /bits/ 8 <0x12>;
\t\t\t\t\tawinic,r-spare = /bits/ 8 <0x68>;
\t\t\t\t\tawinic,bemf-upper-threshold = <8>;
\t\t\t\t\tawinic,bemf-lower-threshold = <1016>;
\t\t\t\t};
\t\t\t};
\t\t};

\t\tdma-controller-ml@a00000 {
\t\t\tcompatible = "qcom,sm8350-gpi-dma", "qcom,sm6350-gpi-dma";
\t\t\t#dma-cells = <3>;
\t\t\treg = <0xa00000 0x60000>;
\t\t\tinterrupts = <0 279 4 0 280 4 0 281 4 0 282 4 0 283 4 0 284 4 0 293 4 0 294 4 0 295 4 0 296 4 0 297 4 0 298 4>;
\t\t\tdma-channels = <12>;
\t\t\tdma-channel-mask = <0xff>;
\t\t\tiommus = <0x28 0x56 0>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x7c1>;
\t\t};

\t\tgeniqup-ml@ac0000 {
\t\t\tcompatible = "qcom,geni-se-qup";
\t\t\treg = <0xac0000 0x6000>;
\t\t\tclock-names = "m-ahb", "s-ahb";
\t\t\tclocks = <0x2e 123 0x2e 124>;
\t\t\tiommus = <0x28 0x43 0>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;
\t\t\tstatus = "okay";

\t\t\tspi-ml@a8c000 {
\t\t\t\tcompatible = "qcom,geni-spi";
\t\t\t\treg = <0xa8c000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x2e 101>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x771>;
\t\t\t\tinterrupts = <0 356 4>;
\t\t\t\tpower-domains = <0x702 0>;
\t\t\t\toperating-points-v2 = <0x709>;
\t\t\t\tdmas = <0x7c1 0 3 1 0x7c1 1 3 1>;
\t\t\t\tdma-names = "tx", "rx";
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\ttouchscreen@0 {
\t\t\t\t\tcompatible = "st,ftm5-spi";
\t\t\t\t\treg = <0>;
\t\t\t\t\tspi-max-frequency = <7000000>;
\t\t\t\t\tinterrupt-parent = <0x90>;
\t\t\t\t\tinterrupts = <23 8>;
\t\t\t\t\treset-gpios = <0x90 22 1>;
\t\t\t\t\tvdd-supply = <0x71e>;
\t\t\t\t\tavdd-supply = <0x770>;
\t\t\t\t\ttouchscreen-size-x = <1440>;
\t\t\t\t\ttouchscreen-size-y = <3200>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x772>;
\t\t\t\t};
\t\t\t};

\t\t\ti2c-ml@a80000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0xa80000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x2e 95>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x7d0>;
\t\t\t\tinterrupts = <0 353 4>;
\t\t\t\tdmas = <0x7c1 0 0 3 0x7c1 1 0 3>;
\t\t\t\tdma-names = "tx", "rx";
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\tspeaker-amp@40 {
\t\t\t\t\tcompatible = "cirrus,cs35l41";
\t\t\t\t\treg = <0x40>;
\t\t\t\t\tinterrupt-parent = <0x90>;
\t\t\t\t\tinterrupts = <44 8>;
\t\t\t\t\treset-gpios = <0x90 15 0>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7e8>;
\t\t\t\t\tVA-supply = <0x70a>;
\t\t\t\t\tVP-supply = <0x700>;
\t\t\t\t\tcirrus,boost-type = <0>;
\t\t\t\t\tcirrus,boost-peak-milliamp = <4000>;
\t\t\t\t\tcirrus,boost-ind-nanohenry = <1000>;
\t\t\t\t\tcirrus,boost-cap-microfarad = <15>;
\t\t\t\t\tcirrus,asp-sdout-hiz = <3>;
\t\t\t\t\tcirrus,gpio2-src-select = <4>;
\t\t\t\t\tcirrus,gpio2-output-enable;
\t\t\t\t\tsound-name-prefix = "Bottom Speaker";
\t\t\t\t\t#sound-dai-cells = <1>;
\t\t\t\t\tphandle = <0x7d5>;
\t\t\t\t};

\t\t\t\tspeaker-amp@42 {
\t\t\t\t\tcompatible = "cirrus,cs35l41";
\t\t\t\t\treg = <0x42>;
\t\t\t\t\tinterrupt-parent = <0x90>;
\t\t\t\t\tinterrupts = <116 8>;
\t\t\t\t\treset-gpios = <0x90 42 0>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7e9>;
\t\t\t\t\tVA-supply = <0x70a>;
\t\t\t\t\tVP-supply = <0x700>;
\t\t\t\t\tcirrus,boost-type = <0>;
\t\t\t\t\tcirrus,boost-peak-milliamp = <4000>;
\t\t\t\t\tcirrus,boost-ind-nanohenry = <1000>;
\t\t\t\t\tcirrus,boost-cap-microfarad = <15>;
\t\t\t\t\tcirrus,asp-sdout-hiz = <3>;
\t\t\t\t\tcirrus,gpio2-src-select = <4>;
\t\t\t\t\tcirrus,gpio2-output-enable;
\t\t\t\t\tsound-name-prefix = "Top Speaker";
\t\t\t\t\t#sound-dai-cells = <1>;
\t\t\t\t\tphandle = <0x7d4>;
\t\t\t\t};
\t\t\t};

\t\t\ti2c-ml@a94000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0xa94000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x2e 105>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x7c0>;
\t\t\t\tinterrupts = <0 358 4>;
\t\t\t\tdmas = <0x7c1 0 5 3 0x7c1 1 5 3>;
\t\t\t\tdma-names = "tx", "rx";
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\tpmic@8 {
\t\t\t\t\tcompatible = "qcom,pm8008";
\t\t\t\t\treg = <0x08>;
\t\t\t\t\treset-gpios = <0x90 33 1>;
\t\t\t\t\tvdd-l1-l2-supply = <0x70c>;
\t\t\t\t\tvdd-l3-l4-supply = <0x71c>;
\t\t\t\t\tvdd-l5-supply = <0x71a>;
\t\t\t\t\tvdd-l6-supply = <0x71c>;
\t\t\t\t\tvdd-l7-supply = <0x71c>;

\t\t\t\t\tregulators {
\t\t\t\t\t\tldo1 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l1";
\t\t\t\t\t\t\tregulator-min-microvolt = <1000000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1104000>;
\t\t\t\t\t\t\tphandle = <0x7a0>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo2 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l2";
\t\t\t\t\t\t\tregulator-min-microvolt = <944000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1200000>;
\t\t\t\t\t\t\tphandle = <0x7a1>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo3 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l3";
\t\t\t\t\t\t\tregulator-min-microvolt = <2696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <3000000>;
\t\t\t\t\t\t\tphandle = <0x7a2>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo4 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l4";
\t\t\t\t\t\t\tregulator-min-microvolt = <2696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <2904000>;
\t\t\t\t\t\t\tphandle = <0x7a3>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo5 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l5";
\t\t\t\t\t\t\tregulator-min-microvolt = <1696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\t\t\tphandle = <0x7a4>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo6 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l6";
\t\t\t\t\t\t\tregulator-min-microvolt = <2696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <2904000>;
\t\t\t\t\t\t\tphandle = <0x7a5>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo7 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l7";
\t\t\t\t\t\t\tregulator-min-microvolt = <2904000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <3104000>;
\t\t\t\t\t\t\tphandle = <0x7a6>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tpmic@c {
\t\t\t\t\tcompatible = "qcom,pm8008";
\t\t\t\t\treg = <0x0c>;
\t\t\t\t\treset-gpios = <0x90 35 1>;
\t\t\t\t\tvdd-l1-l2-supply = <0x70c>;
\t\t\t\t\tvdd-l3-l4-supply = <0x71a>;
\t\t\t\t\tvdd-l5-supply = <0x71c>;
\t\t\t\t\tvdd-l6-supply = <0x71c>;
\t\t\t\t\tvdd-l7-supply = <0x71c>;

\t\t\t\t\tregulators {
\t\t\t\t\t\tldo1 {
\t\t\t\t\t\t\tregulator-name = "pm8008j_l1";
\t\t\t\t\t\t\tregulator-min-microvolt = <944000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1152000>;
\t\t\t\t\t\t\tphandle = <0x7a7>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo2 {
\t\t\t\t\t\t\tregulator-name = "pm8008j_l2";
\t\t\t\t\t\t\tregulator-min-microvolt = <944000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1056000>;
\t\t\t\t\t\t\tphandle = <0x7a8>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo3 {
\t\t\t\t\t\t\tregulator-name = "pm8008j_l3";
\t\t\t\t\t\t\tregulator-min-microvolt = <1728000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\t\t\tphandle = <0x7a9>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo4 {
\t\t\t\t\t\t\tregulator-name = "pm8008j_l4";
\t\t\t\t\t\t\tregulator-min-microvolt = <1728000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\t\t\tphandle = <0x7aa>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo5 {
\t\t\t\t\t\t\tregulator-name = "pm8008j_l5";
\t\t\t\t\t\t\tregulator-min-microvolt = <2696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <2904000>;
\t\t\t\t\t\t\tphandle = <0x7ab>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo6 {
\t\t\t\t\t\t\tregulator-name = "pm8008j_l6";
\t\t\t\t\t\t\tregulator-min-microvolt = <2800000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <2800000>;
\t\t\t\t\t\t\tphandle = <0x7ac>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo7 {
\t\t\t\t\t\t\tregulator-name = "pm8008j_l7";
\t\t\t\t\t\t\tregulator-min-microvolt = <2808000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <3600000>;
\t\t\t\t\t\t\tphandle = <0x7ad>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\ttypec-mux@42 {
\t\t\t\t\tcompatible = "fcs,fsa4480";
\t\t\t\t\treg = <0x42>;
\t\t\t\t\tvcc-supply = <0x71c>;
\t\t\t\t\tmode-switch;
\t\t\t\t\torientation-switch;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x728>;
\t\t\t\t\t\t\tphandle = <0x729>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tremoteproc-ml@3000000 {
\t\t\tcompatible = "qcom,sm8350-adsp-pas";
\t\t\treg = <0x3000000 0x10000>;
\t\t\tinterrupts-extended = <0x29 6 1 0xbd 0 1 0xbd 1 1 0xbd 2 1 0xbd 3 1>;
\t\t\tinterrupt-names = "wdog", "fatal", "ready", "handover", "stop-ack";
\t\t\tclocks = <0x701 0>;
\t\t\tclock-names = "xo";
\t\t\tpower-domains = <0x702 4 0x702 5>;
\t\t\tpower-domain-names = "lcx", "lmx";
\t\t\tmemory-region = <0xbc>;
\t\t\tqcom,qmp = <0x2d>;
\t\t\tqcom,smem-states = <0xbe 0>;
\t\t\tqcom,smem-state-names = "stop";
\t\t\tfirmware-name = "qcom/sm8350/adsp.mdt";
\t\t\tstatus = "okay";

\t\t\tglink-edge {
\t\t\t\tinterrupts-extended = <0x2a 3 0 1>;
\t\t\t\tmboxes = <0x2a 3 0>;
\t\t\t\tlabel = "lpass";
\t\t\t\tqcom,remote-pid = <2>;

\t\t\t\tapr {
\t\t\t\t\tcompatible = "qcom,apr-v2";
\t\t\t\t\tqcom,glink-channels = "apr_audio_svc";
\t\t\t\t\tqcom,domain = <4>;
\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\tservice@3 {
\t\t\t\t\t\tcompatible = "qcom,q6core";
\t\t\t\t\t\treg = <3>;
\t\t\t\t\t\tqcom,protection-domain = "avs/audio", "msm/adsp/audio_pd";
\t\t\t\t\t};

\t\t\t\t\tservice@4 {
\t\t\t\t\t\tcompatible = "qcom,q6afe";
\t\t\t\t\t\treg = <4>;
\t\t\t\t\t\tqcom,protection-domain = "avs/audio", "msm/adsp/audio_pd";

\t\t\t\t\t\tdais {
\t\t\t\t\t\t\tcompatible = "qcom,q6afe-dais";
\t\t\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t\t\t#size-cells = <0>;
\t\t\t\t\t\t\t#sound-dai-cells = <1>;
\t\t\t\t\t\t\tphandle = <0x7d6>;

\t\t\t\t\t\t\tdai@20 {
\t\t\t\t\t\t\t\treg = <20>;
\t\t\t\t\t\t\t\tqcom,sd-lines = <1>;
\t\t\t\t\t\t\t};

\t\t\t\t\t\t\tdai@21 {
\t\t\t\t\t\t\t\treg = <21>;
\t\t\t\t\t\t\t\tqcom,sd-lines = <0>;
\t\t\t\t\t\t\t};
\t\t\t\t\t\t};

\t\t\t\t\t\tclock-controller {
\t\t\t\t\t\t\tcompatible = "qcom,q6afe-clocks";
\t\t\t\t\t\t\t#clock-cells = <2>;
\t\t\t\t\t\t\tphandle = <0x7d7>;
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tservice@7 {
\t\t\t\t\t\tcompatible = "qcom,q6asm";
\t\t\t\t\t\treg = <7>;
\t\t\t\t\t\tqcom,protection-domain = "avs/audio", "msm/adsp/audio_pd";

\t\t\t\t\t\tdais {
\t\t\t\t\t\t\tcompatible = "qcom,q6asm-dais";
\t\t\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t\t\t#size-cells = <0>;
\t\t\t\t\t\t\t#sound-dai-cells = <1>;
\t\t\t\t\t\t\tiommus = <0x28 0x1801 0x0>;
\t\t\t\t\t\t\tphandle = <0x7d8>;

\t\t\t\t\t\t\tdai@0 {
\t\t\t\t\t\t\t\treg = <0>;
\t\t\t\t\t\t\t};

\t\t\t\t\t\t\tdai@1 {
\t\t\t\t\t\t\t\treg = <1>;
\t\t\t\t\t\t\t};

\t\t\t\t\t\t\tdai@2 {
\t\t\t\t\t\t\t\treg = <2>;
\t\t\t\t\t\t\t};
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tservice@8 {
\t\t\t\t\t\tcompatible = "qcom,q6adm";
\t\t\t\t\t\treg = <8>;
\t\t\t\t\t\tqcom,protection-domain = "avs/audio", "msm/adsp/audio_pd";

\t\t\t\t\t\trouting {
\t\t\t\t\t\t\tcompatible = "qcom,q6adm-routing";
\t\t\t\t\t\t\t#sound-dai-cells = <0>;
\t\t\t\t\t\t\tphandle = <0x7d9>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tpinctrl-ml@33c0000 {
\t\t\tcompatible = "qcom,sm8350-lpass-lpi-pinctrl";
\t\t\treg = <0x33c0000 0x20000 0x3550000 0x10000>;
\t\t\tclocks = <0x7d7 102 1 0x7d7 103 1>;
\t\t\tclock-names = "core", "audio";
\t\t\tgpio-controller;
\t\t\t#gpio-cells = <2>;
\t\t\tgpio-ranges = <0x7da 0 0 15>;
\t\t\tphandle = <0x7da>;

\t\t\ttx-swr-active-ml-state {
\t\t\t\tphandle = <0x7db>;

\t\t\t\tclk-pins {
\t\t\t\t\tpins = "gpio0";
\t\t\t\t\tfunction = "swr_tx_clk";
\t\t\t\t\tdrive-strength = <4>;
\t\t\t\t\tslew-rate = <1>;
\t\t\t\t\tbias-disable;
\t\t\t\t};

\t\t\t\tdata-pins {
\t\t\t\t\tpins = "gpio1", "gpio2", "gpio14";
\t\t\t\t\tfunction = "swr_tx_data";
\t\t\t\t\tdrive-strength = <4>;
\t\t\t\t\tslew-rate = <1>;
\t\t\t\t\tbias-bus-hold;
\t\t\t\t};
\t\t\t};

\t\t\trx-swr-active-ml-state {
\t\t\t\tphandle = <0x7dc>;

\t\t\t\tclk-pins {
\t\t\t\t\tpins = "gpio3";
\t\t\t\t\tfunction = "swr_rx_clk";
\t\t\t\t\tdrive-strength = <2>;
\t\t\t\t\tslew-rate = <1>;
\t\t\t\t\tbias-disable;
\t\t\t\t};

\t\t\t\tdata-pins {
\t\t\t\t\tpins = "gpio4", "gpio5";
\t\t\t\t\tfunction = "swr_rx_data";
\t\t\t\t\tdrive-strength = <2>;
\t\t\t\t\tslew-rate = <1>;
\t\t\t\t\tbias-bus-hold;
\t\t\t\t};
\t\t\t};

\t\t\tdmic01-active-ml-state {
\t\t\t\tphandle = <0x7dd>;

\t\t\t\tclk-pins {
\t\t\t\t\tpins = "gpio6";
\t\t\t\t\tfunction = "dmic1_clk";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\toutput-high;
\t\t\t\t};

\t\t\t\tdata-pins {
\t\t\t\t\tpins = "gpio7";
\t\t\t\t\tfunction = "dmic1_data";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\tinput-enable;
\t\t\t\t};
\t\t\t};

\t\t\tdmic23-active-ml-state {
\t\t\t\tphandle = <0x7de>;

\t\t\t\tclk-pins {
\t\t\t\t\tpins = "gpio8";
\t\t\t\t\tfunction = "dmic2_clk";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\toutput-high;
\t\t\t\t};

\t\t\t\tdata-pins {
\t\t\t\t\tpins = "gpio9";
\t\t\t\t\tfunction = "dmic2_data";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\tinput-enable;
\t\t\t\t};
\t\t\t};

\t\t\tdmic45-active-ml-state {
\t\t\t\tphandle = <0x7ea>;

\t\t\t\tclk-pins {
\t\t\t\t\tpins = "gpio12";
\t\t\t\t\tfunction = "dmic3_clk";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\toutput-high;
\t\t\t\t};

\t\t\t\tdata-pins {
\t\t\t\t\tpins = "gpio13";
\t\t\t\t\tfunction = "dmic3_data";
\t\t\t\t\tdrive-strength = <8>;
\t\t\t\t\tinput-enable;
\t\t\t\t};
\t\t\t};
\t\t};

\t\tclock-controller-ml@3300000 {
\t\t\tcompatible = "qcom,qcm6490-lpassaudiocc";
\t\t\treg = <0x3300000 0x30000 0x32a9000 0x1000>;
\t\t\t#reset-cells = <1>;
\t\t\tphandle = <0x7df>;
\t\t};

\t\tcodec-ml@3370000 {
\t\t\tcompatible = "qcom,sc7280-lpass-va-macro";
\t\t\treg = <0x3370000 0x1000>;
\t\t\tclocks = <0x7d7 56 1 0x7d7 102 1 0x7d7 103 1>;
\t\t\tclock-names = "mclk", "macro", "dcodec";
\t\t\tpinctrl-names = "default";
\t\t\tpinctrl-0 = <0x7dd 0x7de 0x7ea>;
\t\t\tqcom,dmic-sample-rate = <600000>;
\t\t\tvdd-micb-supply = <0x70a>;
\t\t\t#clock-cells = <0>;
\t\t\tclock-output-names = "fsgen";
\t\t\t#sound-dai-cells = <1>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x7e0>;
\t\t};

\t\tcodec-ml@3200000 {
\t\t\tcompatible = "qcom,sc7280-lpass-rx-macro";
\t\t\treg = <0x3200000 0x1000>;
\t\t\tpinctrl-names = "default";
\t\t\tpinctrl-0 = <0x7dc>;
\t\t\tclocks = <0x7d7 59 1 0x7d7 60 1 0x7d7 102 1 0x7d7 103 1 0x7e0>;
\t\t\tclock-names = "mclk", "npl", "macro", "dcodec", "fsgen";
\t\t\t#clock-cells = <0>;
\t\t\tclock-output-names = "mclk";
\t\t\t#sound-dai-cells = <1>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x7e1>;
\t\t};

\t\tsoundwire-ml@3210000 {
\t\t\tcompatible = "qcom,soundwire-v1.6.0";
\t\t\treg = <0x3210000 0x2000>;
\t\t\tinterrupts = <0 155 4>;
\t\t\tclocks = <0x7e1>;
\t\t\tclock-names = "iface";
\t\t\tresets = <0x7df 0>;
\t\t\treset-names = "swr_audio_cgcr";
\t\t\tlabel = "RX";
\t\t\tqcom,din-ports = <1>;
\t\t\tqcom,dout-ports = <6>;
\t\t\tqcom,ports-sinterval = /bits/ 16 <0x03 0x3f 0x1f 0x07 0x00 0x18f 0x03>;
\t\t\tqcom,ports-offset1 = /bits/ 8 <0x00 0x00 0x0b 0x01 0x00 0x00 0x00>;
\t\t\tqcom,ports-offset2 = /bits/ 8 <0x00 0x00 0x0b 0x00 0x00 0x00 0x00>;
\t\t\tqcom,ports-hstart = /bits/ 8 <0xff 0x03 0xff 0xff 0xff 0x08 0xff>;
\t\t\tqcom,ports-hstop = /bits/ 8 <0xff 0x06 0xff 0xff 0xff 0x08 0xff>;
\t\t\tqcom,ports-word-length = /bits/ 8 <0x01 0x07 0x04 0xff 0xff 0x0f 0xff>;
\t\t\tqcom,ports-block-pack-mode = /bits/ 8 <0xff 0x00 0x01 0xff 0xff 0x00 0xff>;
\t\t\tqcom,ports-block-group-count = /bits/ 8 <0xff 0xff 0xff 0xff 0x00 0x00 0xff>;
\t\t\tqcom,ports-lane-control = /bits/ 8 <0x01 0x00 0x00 0x00 0x00 0x00 0x00>;
\t\t\t#address-cells = <2>;
\t\t\t#size-cells = <0>;
\t\t\t#sound-dai-cells = <1>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x7e2>;

\t\t\tcodec@0,4 {
\t\t\t\tcompatible = "sdw20217010d00";
\t\t\t\treg = <0 4>;
\t\t\t\tqcom,rx-port-mapping = <1 2 3 4 5>;
\t\t\t\tphandle = <0x7e3>;
\t\t\t};
\t\t};

\t\tcodec-ml@3220000 {
\t\t\tcompatible = "qcom,sc7280-lpass-tx-macro";
\t\t\treg = <0x3220000 0x1000>;
\t\t\tpinctrl-names = "default";
\t\t\tpinctrl-0 = <0x7db>;
\t\t\tclocks = <0x7d7 57 1 0x7d7 58 1 0x7d7 102 1 0x7d7 103 1 0x7e0>;
\t\t\tclock-names = "mclk", "npl", "macro", "dcodec", "fsgen";
\t\t\t#clock-cells = <0>;
\t\t\tclock-output-names = "mclk";
\t\t\t#sound-dai-cells = <1>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x7e4>;
\t\t};

\t\tsoundwire-ml@3230000 {
\t\t\tcompatible = "qcom,soundwire-v1.6.0";
\t\t\treg = <0x3230000 0x2000>;
\t\t\tinterrupts-extended = <0x01 0 166 4 0x29 130 4>;
\t\t\tinterrupt-names = "core", "wakeup";
\t\t\tclocks = <0x7e4>;
\t\t\tclock-names = "iface";
\t\t\tresets = <0x7df 1>;
\t\t\treset-names = "swr_audio_cgcr";
\t\t\tlabel = "TX";
\t\t\tqcom,din-ports = <4>;
\t\t\tqcom,dout-ports = <0>;
\t\t\tqcom,ports-sinterval-low = /bits/ 8 <0x01 0x01 0x03 0x03>;
\t\t\tqcom,ports-offset1 = /bits/ 8 <0x00 0x00 0x01 0x01>;
\t\t\tqcom,ports-offset2 = /bits/ 8 <0x00 0x00 0x00 0x00>;
\t\t\tqcom,ports-hstart = /bits/ 8 <0xff 0xff 0xff 0xff>;
\t\t\tqcom,ports-hstop = /bits/ 8 <0xff 0xff 0xff 0xff>;
\t\t\tqcom,ports-word-length = /bits/ 8 <0xff 0xff 0xff 0xff>;
\t\t\tqcom,ports-block-pack-mode = /bits/ 8 <0xff 0xff 0xff 0xff>;
\t\t\tqcom,ports-block-group-count = /bits/ 8 <0xff 0xff 0xff 0xff>;
\t\t\tqcom,ports-lane-control = /bits/ 8 <0x01 0x02 0x00 0x00>;
\t\t\t#address-cells = <2>;
\t\t\t#size-cells = <0>;
\t\t\t#sound-dai-cells = <1>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x7e5>;

\t\t\tcodec@0,3 {
\t\t\t\tcompatible = "sdw20217010d00";
\t\t\t\treg = <0 3>;
\t\t\t\tqcom,tx-port-mapping = <1 1 2 3>;
\t\t\t\tphandle = <0x7e6>;
\t\t\t};
\t\t};

\t\tremoteproc-ml@5c00000 {
\t\t\tcompatible = "qcom,sm8350-slpi-pas";
\t\t\treg = <0x5c00000 0x4000>;
\t\t\tinterrupts-extended = <0x29 9 1 0xcc 0 1 0xcc 1 1 0xcc 2 1 0xcc 3 1>;
\t\t\tinterrupt-names = "wdog", "fatal", "ready", "handover", "stop-ack";
\t\t\tclocks = <0x701 0>;
\t\t\tclock-names = "xo";
\t\t\tpower-domains = <0x702 4 0x702 5>;
\t\t\tpower-domain-names = "lcx", "lmx";
\t\t\tmemory-region = <0xcb>;
\t\t\tqcom,qmp = <0x2d>;
\t\t\tqcom,smem-states = <0xcd 0>;
\t\t\tqcom,smem-state-names = "stop";
\t\t\tfirmware-name = "qcom/sm8350/slpi.mdt";
\t\t\tstatus = "okay";

\t\t\tglink-edge {
\t\t\t\tinterrupts-extended = <0x2a 4 0 1>;
\t\t\t\tmboxes = <0x2a 4 0>;
\t\t\t\tlabel = "slpi";
\t\t\t\tqcom,remote-pid = <3>;

\t\t\t\tfastrpc {
\t\t\t\t\tcompatible = "qcom,fastrpc";
\t\t\t\t\tqcom,glink-channels = "fastrpcglink-apps-dsp";
\t\t\t\t\tlabel = "sdsp";
\t\t\t\t\tqcom,non-secure-domain;
\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\tcompute-cb@1 {
\t\t\t\t\t\tcompatible = "qcom,fastrpc-compute-cb";
\t\t\t\t\t\treg = <1>;
\t\t\t\t\t\tiommus = <0x28 0x541 0>;
\t\t\t\t\t};

\t\t\t\t\tcompute-cb@2 {
\t\t\t\t\t\tcompatible = "qcom,fastrpc-compute-cb";
\t\t\t\t\t\treg = <2>;
\t\t\t\t\t\tiommus = <0x28 0x542 0>;
\t\t\t\t\t};

\t\t\t\t\tcompute-cb@3 {
\t\t\t\t\t\tcompatible = "qcom,fastrpc-compute-cb";
\t\t\t\t\t\treg = <3>;
\t\t\t\t\t\tiommus = <0x28 0x543 0>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tsram-ml@14680000 {
\t\t\tcompatible = "qcom,imem", "mmio-sram";
\t\t\treg = <0x14680000 0x3f000>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges = <0 0x14680000 0x3f000>;

\t\t\tmodem-tables@3d000 {
\t\t\t\treg = <0x3d000 0x2000>;
\t\t\t\tphandle = <0x7f0>;
\t\t\t};
\t\t};

\t\tipa-ml@1e40000 {
\t\t\tcompatible = "qcom,sm8350-ipa";
\t\t\tiommus = <0x28 0x5c0 0 0x28 0x5c2 0>;
\t\t\treg = <0x1e40000 0x8000 0x1e50000 0x4b20 0x1e04000 0x23000>;
\t\t\treg-names = "ipa-reg", "ipa-shared", "gsi";
\t\t\tinterrupts-extended = <0x01 0 654 1 0x01 0 432 4 0xc8 0 1 0xc8 1 1>;
\t\t\tinterrupt-names = "ipa", "gsi", "ipa-clock-query", "ipa-setup-ready";
\t\t\tclocks = <0x701 12>;
\t\t\tclock-names = "core";
\t\t\tinterconnects = <0x89 5 0 0x8a 1 0 0x8e 2 0 0x8f 20 0>;
\t\t\tinterconnect-names = "memory", "config";
\t\t\tqcom,qmp = <0x2d>;
\t\t\tqcom,smem-states = <0xc7 0 0xc7 1>;
\t\t\tqcom,smem-state-names = "ipa-clock-enabled-valid", "ipa-clock-enabled";
\t\t\tqcom,gsi-loader = "self";
\t\t\tmemory-region = <0x2ca>;
\t\t\tsram = <0x7f0>;
\t\t\tfirmware-name = "qcom/sm8350/ipa_fws.mdt";
\t\t\tstatus = "okay";
\t\t};

\t\tremoteproc-ml@4080000 {
\t\t\tcompatible = "qcom,sm8350-mpss-pas";
\t\t\treg = <0x4080000 0x10000>;
\t\t\tinterrupts-extended = <0x01 0 264 1 0xb8 0 1 0xb8 1 1 0xb8 2 1 0xb8 3 1 0xb8 7 1>;
\t\t\tinterrupt-names = "wdog", "fatal", "ready", "handover", "stop-ack", "shutdown-ack";
\t\t\tclocks = <0x701 0>;
\t\t\tclock-names = "xo";
\t\t\tpower-domains = <0x702 0 0x702 12>;
\t\t\tpower-domain-names = "cx", "mss";
\t\t\tinterconnects = <0x8a 0 0 0x8a 1 0>;
\t\t\tmemory-region = <0xb7>;
\t\t\tqcom,qmp = <0x2d>;
\t\t\tqcom,smem-states = <0xb9 0>;
\t\t\tqcom,smem-state-names = "stop";
\t\t\tfirmware-name = "qcom/sm8350/modem.mdt";
\t\t\tstatus = "okay";

\t\t\tglink-edge {
\t\t\t\tinterrupts-extended = <0x2a 2 0 1>;
\t\t\t\tmboxes = <0x2a 2 0>;
\t\t\t\tlabel = "modem";
\t\t\t\tqcom,remote-pid = <1>;
\t\t\t};
\t\t};

"""

    nfc_ml_nodes = """\t\tdma-controller-ml@800000 {
\t\t\tcompatible = "qcom,sm8350-gpi-dma", "qcom,sm6350-gpi-dma";
\t\t\t#dma-cells = <3>;
\t\t\treg = <0x800000 0x60000>;
\t\t\tinterrupts = <0 588 4 0 589 4 0 590 4 0 591 4 0 592 4 0 593 4 0 594 4 0 595 4 0 596 4 0 597 4 0 598 4 0 599 4>;
\t\t\tdma-channels = <12>;
\t\t\tdma-channel-mask = <0xff>;
\t\t\tiommus = <0x28 0x5f6 0>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x79a>;
\t\t};

"""

    mdss_ml_nodes = """\t\tdisplay-subsystem-ml@ae00000 {
\t\t\tcompatible = "qcom,sm8350-mdss";
\t\t\treg = <0xae00000 0x1000>;
\t\t\treg-names = "mdss";
\t\t\tinterconnects = <0xc4 7 0 0x8a 1 0>,
\t\t\t\t\t<0xc4 8 0 0x8a 1 0>,
\t\t\t\t\t<0x8e 2 2 0x8f 16 2>;
\t\t\tinterconnect-names = "mdp0-mem", "mdp1-mem", "cpu-cfg";
\t\t\tpower-domains = <0x30 0>;
\t\t\tresets = <0x30 0>;
\t\t\tclocks = <0x30 0 0x2e 27 0x2e 28 0x30 32>;
\t\t\tclock-names = "iface", "bus", "nrt_bus", "core";
\t\t\tinterrupts = <0 83 4>;
\t\t\tinterrupt-controller;
\t\t\t#interrupt-cells = <1>;
\t\t\tiommus = <0x28 0x820 0x402>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x740>;

\t\t\tdisplay-controller@ae01000 {
\t\t\t\tcompatible = "qcom,sm8350-dpu";
\t\t\t\treg = <0xae01000 0x8f000 0xaeb0000 0x3000>;
\t\t\t\treg-names = "mdp", "vbif";
\t\t\t\tclocks = <0x2e 27 0x2e 28 0x30 0 0x30 34 0x30 32 0x30 44>;
\t\t\t\tclock-names = "bus", "nrt_bus", "iface", "lut", "core", "vsync";
\t\t\t\tassigned-clocks = <0x30 44>;
\t\t\t\tassigned-clock-rates = <19200000>;
\t\t\t\toperating-points-v2 = <0x746>;
\t\t\t\tpower-domains = <0x702 6>;
\t\t\t\tinterrupt-parent = <0x740>;
\t\t\t\tinterrupts = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\tports {
\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\tport@0 {
\t\t\t\t\t\treg = <0>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x744>;
\t\t\t\t\t\t\tphandle = <0x743>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\topp-table {
\t\t\t\t\tcompatible = "operating-points-v2";
\t\t\t\t\tphandle = <0x746>;

\t\t\t\t\topp-200000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <200000000>;
\t\t\t\t\t\trequired-opps = <0x704>;
\t\t\t\t\t};

\t\t\t\t\topp-300000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <300000000>;
\t\t\t\t\t\trequired-opps = <0x704>;
\t\t\t\t\t};

\t\t\t\t\topp-345000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <345000000>;
\t\t\t\t\t\trequired-opps = <0x705>;
\t\t\t\t\t};

\t\t\t\t\topp-460000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <460000000>;
\t\t\t\t\t\trequired-opps = <0x706>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};

\t\t\tdsi@ae94000 {
\t\t\t\tcompatible = "qcom,sm8350-dsi-ctrl", "qcom,mdss-dsi-ctrl";
\t\t\t\treg = <0xae94000 0x400>;
\t\t\t\treg-names = "dsi_ctrl";
\t\t\t\tinterrupt-parent = <0x740>;
\t\t\t\tinterrupts = <4>;
\t\t\t\tclocks = <0x30 2 0x30 5 0x30 36 0x30 28 0x30 0 0x2e 27>;
\t\t\t\tclock-names = "byte", "byte_intf", "pixel", "core", "iface", "bus";
\t\t\t\tassigned-clocks = <0x30 3 0x30 37>;
\t\t\t\tassigned-clock-parents = <0x742 0 0x742 1>;
\t\t\t\toperating-points-v2 = <0x747>;
\t\t\t\tpower-domains = <0x702 6>;
\t\t\t\trefgen-supply = <0xde>;
\t\t\t\tvdda-supply = <0x716>;
\t\t\t\tphys = <0x742>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";
\t\t\t\tphandle = <0x741>;

\t\t\t\tports {
\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\tport@0 {
\t\t\t\t\t\treg = <0>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x743>;
\t\t\t\t\t\t\tphandle = <0x744>;
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tport@1 {
\t\t\t\t\t\treg = <1>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x748>;
\t\t\t\t\t\t\tdata-lanes = <0 1 2 3>;
\t\t\t\t\t\t\tphandle = <0x745>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\topp-table {
\t\t\t\t\tcompatible = "operating-points-v2";
\t\t\t\t\tphandle = <0x747>;

\t\t\t\t\topp-187500000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <187500000>;
\t\t\t\t\t\trequired-opps = <0x704>;
\t\t\t\t\t};

\t\t\t\t\topp-300000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <300000000>;
\t\t\t\t\t\trequired-opps = <0x704>;
\t\t\t\t\t};

\t\t\t\t\topp-358000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <358000000>;
\t\t\t\t\t\trequired-opps = <0x705>;
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tpanel@0 {
\t\t\t\t\tcompatible = "xiaomi,venus-38-08-0a";
\t\t\t\t\treg = <0>;
\t\t\t\t\tvddio-supply = <0x74a>;
\t\t\t\t\tvdd-supply = <0x74b>;
\t\t\t\t\tvddd-supply = <0x74d>;
\t\t\t\t\tavdd-supply = <0x74c>;
\t\t\t\t\treset-gpios = <0x90 24 1>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x74e 0x74f>;

\t\t\t\t\tport {

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x745>;
\t\t\t\t\t\t\tphandle = <0x748>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};

\t\t\tphy@ae94400 {
\t\t\t\tcompatible = "qcom,sm8350-dsi-phy-5nm";
\t\t\t\treg = <0xae94400 0x200 0xae94600 0x280 0xae94900 0x27c>;
\t\t\t\treg-names = "dsi_phy", "dsi_phy_lane", "dsi_pll";
\t\t\t\t#clock-cells = <1>;
\t\t\t\t#phy-cells = <0>;
\t\t\t\tclocks = <0x30 0 0x701 0>;
\t\t\t\tclock-names = "iface", "ref";
\t\t\t\tvdds-supply = <0x715>;
\t\t\t\tstatus = "okay";
\t\t\t\tphandle = <0x742>;
\t\t\t};
\t\t};

"""

    dts = insert_before_node(dts, "/soc/ufshc@1d84000", ufs_ml_nodes)
    dts = insert_before_node(dts, "/soc/ssusb@a600000", usb_ml_nodes)
    dts = insert_before_node(dts, "/soc/qcom,qupv3_2_geni_se@8c0000", nfc_ml_nodes)
    dts = insert_before_node(dts, "/soc/qcom,mdss_mdp@ae00000", mdss_ml_nodes)

    wlan_bt_ml_nodes = """\t\tgeniqup-ml@8c0000 {
\t\t\tcompatible = "qcom,geni-se-qup";
\t\t\treg = <0x8c0000 0x6000>;
\t\t\tclock-names = "m-ahb", "s-ahb";
\t\t\tclocks = <0x2e 125 0x2e 126>;
\t\t\tiommus = <0x28 0x5e3 0>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;
\t\t\tstatus = "okay";

\t\t\ti2c-ml@884000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0x884000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x2e 111>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x798>;
\t\t\t\tinterrupts = <0 583 4>;
\t\t\t\tdmas = <0x79a 0 1 3 0x79a 1 1 3>;
\t\t\t\tdma-names = "tx", "rx";
\t\t\t\tclock-frequency = <1000000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\tnfc@28 {
\t\t\t\t\tcompatible = "nxp,nxp-nci-i2c";
\t\t\t\t\treg = <0x28>;
\t\t\t\t\tinterrupt-parent = <0x90>;
\t\t\t\t\tinterrupts = <87 1>;
\t\t\t\t\tenable-gpios = <0x90 62 0>;
\t\t\t\t\tfirmware-gpios = <0x90 86 0>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x799>;
\t\t\t\t};
\t\t\t};

\t\t\tserial@890000 {
\t\t\t\tcompatible = "qcom,geni-uart";
\t\t\t\treg = <0x890000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x2e 117>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x781>;
\t\t\t\tinterrupts = <0 586 4>;
\t\t\t\tpower-domains = <0x702 0>;
\t\t\t\toperating-points-v2 = <0x709>;
\t\t\t\tstatus = "okay";

\t\t\t\tbluetooth {
\t\t\t\t\tcompatible = "qcom,wcn6855-bt";
\t\t\t\t\tvddrfacmn-supply = <0x773>;
\t\t\t\t\tvddaon-supply = <0x774>;
\t\t\t\t\tvddwlcx-supply = <0x775>;
\t\t\t\t\tvddwlmx-supply = <0x776>;
\t\t\t\t\tvddbtcmx-supply = <0x777>;
\t\t\t\t\tvddrfa0p8-supply = <0x77a>;
\t\t\t\t\tvddrfa1p2-supply = <0x77b>;
\t\t\t\t\tvddrfa1p7-supply = <0x77c>;
\t\t\t\t\tmax-speed = <3200000>;
\t\t\t\t};
\t\t\t};
\t\t};

\t\tphy-ml@1c06000 {
\t\t\tcompatible = "qcom,sm8350-qmp-gen3x1-pcie-phy";
\t\t\treg = <0x1c06000 0x2000>;
\t\t\tclocks = <0x2e 46 0x2e 48 0x2e 49 0x2e 44 0x2e 52>;
\t\t\tclock-names = "aux", "cfg_ahb", "ref", "rchng", "pipe";
\t\t\tresets = <0x2e 7>;
\t\t\treset-names = "phy";
\t\t\tassigned-clocks = <0x2e 44>;
\t\t\tassigned-clock-rates = <100000000>;
\t\t\tvdda-phy-supply = <0x715>;
\t\t\tvdda-pll-supply = <0x716>;
\t\t\t#clock-cells = <0>;
\t\t\tclock-output-names = "pcie_0_pipe_clk";
\t\t\t#phy-cells = <0>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x782>;
\t\t};

\t\tpcie-ml@1c00000 {
\t\t\tcompatible = "qcom,pcie-sm8350";
\t\t\treg = <0x1c00000 0x3000 0x60000000 0xf1d 0x60000f20 0xa8 0x60001000 0x1000 0x60100000 0x100000>;
\t\t\treg-names = "parf", "dbi", "elbi", "atu", "config";
\t\t\tdevice_type = "pci";
\t\t\tlinux,pci-domain = <0>;
\t\t\tbus-range = <0x00 0xff>;
\t\t\tnum-lanes = <1>;
\t\t\t#address-cells = <3>;
\t\t\t#size-cells = <2>;
\t\t\tranges = <0x01000000 0x0 0x00000000 0x60200000 0x0 0x100000>,
\t\t\t\t <0x02000000 0x0 0x60300000 0x60300000 0x0 0x3d00000>;
\t\t\tinterrupts = <0 141 4 0 142 4 0 143 4 0 144 4 0 145 4 0 146 4 0 147 4 0 148 4 0 140 4>;
\t\t\tinterrupt-names = "msi0", "msi1", "msi2", "msi3", "msi4", "msi5", "msi6", "msi7", "global";
\t\t\t#interrupt-cells = <1>;
\t\t\tinterrupt-map-mask = <0 0 0 0x7>;
\t\t\tinterrupt-map = <0 0 0 1 0x01 0 149 4>,
\t\t\t\t\t<0 0 0 2 0x01 0 150 4>,
\t\t\t\t\t<0 0 0 3 0x01 0 151 4>,
\t\t\t\t\t<0 0 0 4 0x01 0 152 4>;
\t\t\tinterconnects = <0x8d 6 0 0x8a 1 0>,
\t\t\t\t\t<0x8e 2 0 0x8f 25 0>;
\t\t\tinterconnect-names = "pcie-mem", "cpu-pcie";
\t\t\tclocks = <0x2e 46 0x2e 48 0x2e 50 0x2e 54 0x2e 55 0x2e 13 0x2e 26 0x2e 12 0x2e 11>;
\t\t\tclock-names = "aux", "cfg", "bus_master", "bus_slave", "slave_q2a", "tbu", "ddrss_sf_tbu", "aggre1", "aggre0";
\t\t\tiommu-map = <0x0 0x28 0x1c00 0x0 0x1>,
\t\t\t\t    <0x100 0x28 0x1c01 0x0 0x1>;
\t\t\tresets = <0x2e 4>;
\t\t\treset-names = "pci";
\t\t\tpower-domains = <0x2e 0>;
\t\t\tphys = <0x782>;
\t\t\tphy-names = "pciephy";
\t\t\tpinctrl-names = "default";
\t\t\tpinctrl-0 = <0x780>;
\t\t\tperst-gpios = <0x90 94 1>;
\t\t\twake-gpios = <0x90 96 0>;
\t\t\tmax-link-speed = <2>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x783>;

\t\t\tpcie@0 {
\t\t\t\tdevice_type = "pci";
\t\t\t\treg = <0x0 0x0 0x0 0x0 0x0>;
\t\t\t\tbus-range = <0x01 0xff>;
\t\t\t\t#address-cells = <3>;
\t\t\t\t#size-cells = <2>;
\t\t\t\tranges;

\t\t\t\twifi@0 {
\t\t\t\t\tcompatible = "pci17cb,1103";
\t\t\t\t\treg = <0x10000 0x0 0x0 0x0 0x0>;
\t\t\t\t\tvddrfacmn-supply = <0x773>;
\t\t\t\t\tvddaon-supply = <0x774>;
\t\t\t\t\tvddwlcx-supply = <0x775>;
\t\t\t\t\tvddwlmx-supply = <0x776>;
\t\t\t\t\tvddpcie1p8-supply = <0x778>;
\t\t\t\t\tvddpcie0p9-supply = <0x779>;
\t\t\t\t\tvddrfa0p8-supply = <0x77a>;
\t\t\t\t\tvddrfa1p2-supply = <0x77b>;
\t\t\t\t\tvddrfa1p8-supply = <0x77c>;
\t\t\t\t};
\t\t\t};
\t\t};

"""
    dts = insert_before_node(dts, "/soc/qcom,pcie@1c00000", wlan_bt_ml_nodes)
    dts = replace_node_body(
        dts,
        "/aliases",
        lambda b: set_prop(b, "serial1", '\t\tserial1 = "/soc/geniqup-ml@8c0000/serial@890000";'),
    )

    camera_ml_nodes = """\t\tcci-ml@ac4f000 {
\t\t\tcompatible = "qcom,sm8350-cci", "qcom,msm8996-cci";
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <0>;
\t\t\treg = <0xac4f000 0x1000>;
\t\t\tinterrupts = <0 460 1>;
\t\t\tpower-domains = <0x31 6>;
\t\t\tclocks = <0x31 5 0x31 118 0x31 13 0x31 8 0x31 9>;
\t\t\tclock-names = "camnoc_axi", "slow_ahb_src", "cpas_ahb", "cci", "cci_src";
\t\t\tpinctrl-names = "default", "sleep";
\t\t\tpinctrl-0 = <0x7c2>;
\t\t\tpinctrl-1 = <0x7c3>;
\t\t\tstatus = "okay";

\t\t\ti2c-bus@0 {
\t\t\t\treg = <0>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t};

\t\t\ti2c-bus@1 {
\t\t\t\treg = <1>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tcamera@3d {
\t\t\t\t\tcompatible = "samsung,s5khmx";
\t\t\t\t\treg = <0x3d>;
\t\t\t\t\tclocks = <0x31 82>;
\t\t\t\t\tassigned-clocks = <0x31 82>;
\t\t\t\t\tassigned-clock-rates = <19200000>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7f1>;
\t\t\t\t\treset-gpios = <0x90 16 1>;
\t\t\t\t\tdovdd-supply = <0x7a4>;
\t\t\t\t\tdvdd-supply = <0x7a0>;
\t\t\t\t\tavdd-supply = <0x7c8>;
\t\t\t\t\tafvdd-supply = <0x7a5>;
\t\t\t\t\torientation = <1>;
\t\t\t\t\trotation = <90>;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tbus-type = <1>;
\t\t\t\t\t\t\tdata-lanes = <1 2 3>;
\t\t\t\t\t\t\tlink-frequencies = /bits/ 64 <300800000 899200000>;
\t\t\t\t\t\t\tremote-endpoint = <0x7f3>;
\t\t\t\t\t\t\tphandle = <0x7f2>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tcci-ml@ac50000 {
\t\t\tcompatible = "qcom,sm8350-cci", "qcom,msm8996-cci";
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <0>;
\t\t\treg = <0xac50000 0x1000>;
\t\t\tinterrupts = <0 271 1>;
\t\t\tpower-domains = <0x31 6>;
\t\t\tclocks = <0x31 5 0x31 118 0x31 13 0x31 10 0x31 11>;
\t\t\tclock-names = "camnoc_axi", "slow_ahb_src", "cpas_ahb", "cci", "cci_src";
\t\t\tpinctrl-names = "default", "sleep";
\t\t\tpinctrl-0 = <0x7c4>;
\t\t\tpinctrl-1 = <0x7c5>;
\t\t\tstatus = "okay";

\t\t\ti2c-bus@0 {
\t\t\t\treg = <0>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t};

\t\t\ti2c-bus@1 {
\t\t\t\treg = <1>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tcamera@36 {
\t\t\t\t\tcompatible = "ovti,ov13b10";
\t\t\t\t\treg = <0x36>;
\t\t\t\t\tclocks = <0x31 84>;
\t\t\t\t\tassigned-clocks = <0x31 84>;
\t\t\t\t\tassigned-clock-rates = <19200000>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7c6>;
\t\t\t\t\treset-gpios = <0x90 117 1>;
\t\t\t\t\tdovdd-supply = <0x7a4>;
\t\t\t\t\tavdd-supply = <0x7a2>;
\t\t\t\t\tdvdd-supply = <0x7a1>;
\t\t\t\t\torientation = <1>;
\t\t\t\t\trotation = <90>;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tbus-type = <4>;
\t\t\t\t\t\t\tdata-lanes = <1 2 3 4>;
\t\t\t\t\t\t\tlink-frequencies = /bits/ 64 <560000000>;
\t\t\t\t\t\t\tremote-endpoint = <0x7af>;
\t\t\t\t\t\t\tphandle = <0x7ae>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tisp-ml@ac6a000 {
\t\t\tcompatible = "qcom,sm8350-camss";
\t\t\tstatus = "okay";
\t\t\treg = <0xac6a000 0x2000>,
\t\t\t      <0xac6c000 0x2000>,
\t\t\t      <0xac6e000 0x2000>,
\t\t\t      <0xac70000 0x2000>,
\t\t\t      <0xac72000 0x2000>,
\t\t\t      <0xac74000 0x2000>,
\t\t\t      <0xacb4000 0xd000>,
\t\t\t      <0xacc3000 0xd000>,
\t\t\t      <0xacef000 0xd000>,
\t\t\t      <0xacd9000 0x2200>,
\t\t\t      <0xacdb200 0x2200>;
\t\t\treg-names = "csiphy0", "csiphy1", "csiphy2", "csiphy3", "csiphy4", "csiphy5",
\t\t\t\t    "vfe0", "vfe1", "vfe2", "vfe_lite0", "vfe_lite1";
\t\t\tinterrupts = <0 477 1>, <0 478 1>, <0 479 1>, <0 448 1>, <0 122 1>, <0 89 1>,
\t\t\t\t     <0 464 1>, <0 466 1>, <0 640 1>, <0 468 1>, <0 359 1>,
\t\t\t\t     <0 465 1>, <0 467 1>, <0 641 1>, <0 469 1>, <0 360 1>;
\t\t\tinterrupt-names = "csiphy0", "csiphy1", "csiphy2", "csiphy3", "csiphy4", "csiphy5",
\t\t\t\t\t  "csid0", "csid1", "csid2", "csid3", "csid4",
\t\t\t\t\t  "vfe0", "vfe1", "vfe2", "vfe_lite0", "vfe_lite1";
\t\t\tpower-domains = <0x31 3>, <0x31 4>, <0x31 5>, <0x31 6>;
\t\t\tpower-domain-names = "ife0", "ife1", "ife2", "top";
\t\t\tclocks = <0x2e 21>, <0x2e 22>,
\t\t\t\t <0x31 5>, <0x31 6>, <0x31 12>, <0x31 13>,
\t\t\t\t <0x31 27>, <0x31 15>, <0x31 28>, <0x31 17>,
\t\t\t\t <0x31 29>, <0x31 19>, <0x31 30>, <0x31 21>,
\t\t\t\t <0x31 31>, <0x31 23>, <0x31 32>, <0x31 25>,
\t\t\t\t <0x31 118>,
\t\t\t\t <0x31 38>, <0x31 40>, <0x31 41>, <0x31 43>, <0x31 44>, <0x31 39>,
\t\t\t\t <0x31 47>, <0x31 49>, <0x31 50>, <0x31 52>, <0x31 53>, <0x31 48>,
\t\t\t\t <0x31 56>, <0x31 58>, <0x31 59>, <0x31 61>, <0x31 62>, <0x31 57>,
\t\t\t\t <0x31 64>, <0x31 65>, <0x31 66>, <0x31 68>, <0x31 69>;
\t\t\tclock-names = "cam_hf_axi", "cam_sf_axi",
\t\t\t\t      "camnoc_axi", "camnoc_axi_src", "core_ahb", "cpas_ahb",
\t\t\t\t      "csiphy0", "csiphy0_timer", "csiphy1", "csiphy1_timer",
\t\t\t\t      "csiphy2", "csiphy2_timer", "csiphy3", "csiphy3_timer",
\t\t\t\t      "csiphy4", "csiphy4_timer", "csiphy5", "csiphy5_timer",
\t\t\t\t      "slow_ahb_src",
\t\t\t\t      "vfe0_ahb", "vfe0_axi", "vfe0", "vfe0_cphy_rx", "vfe0_csid", "vfe0_areg",
\t\t\t\t      "vfe1_ahb", "vfe1_axi", "vfe1", "vfe1_cphy_rx", "vfe1_csid", "vfe1_areg",
\t\t\t\t      "vfe2_ahb", "vfe2_axi", "vfe2", "vfe2_cphy_rx", "vfe2_csid", "vfe2_areg",
\t\t\t\t      "vfe_lite_ahb", "vfe_lite_axi", "vfe_lite", "vfe_lite_cphy_rx", "vfe_lite_csid";
\t\t\tiommus = <0x28 0x800 0x440>, <0x28 0x840 0x440>,
\t\t\t\t <0x28 0xc00 0x440>, <0x28 0xc40 0x440>;
\t\t\tinterconnects = <0x8e 2 0 0x8f 7 0>,
\t\t\t\t\t<0xc4 0 0 0x8a 1 0>,
\t\t\t\t\t<0xc4 2 0 0x8a 1 0>,
\t\t\t\t\t<0xc4 1 0 0x8a 1 0>;
\t\t\tinterconnect-names = "cam_ahb", "cam_hf_0_mnoc", "cam_sf_0_mnoc", "cam_sf_icp_mnoc";
\t\t\tvdda-phy-supply = <0x715>;
\t\t\tvdda-pll-supply = <0x716>;

\t\t\tports {
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tport@2 {
\t\t\t\t\treg = <2>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tbus-type = <1>;
\t\t\t\t\t\tdata-lanes = <0 1 2>;
\t\t\t\t\t\tremote-endpoint = <0x7f2>;
\t\t\t\t\t\tphandle = <0x7f3>;
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tport@3 {
\t\t\t\t\treg = <3>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tbus-type = <4>;
\t\t\t\t\t\tclock-lanes = <7>;
\t\t\t\t\t\tdata-lanes = <0 1 2 3>;
\t\t\t\t\t\tremote-endpoint = <0x7ae>;
\t\t\t\t\t\tphandle = <0x7af>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

"""
    dts = insert_before_node(dts, "/soc/qcom,cci0", camera_ml_nodes)

    audio_root_nodes = """\taudio-codec-ml {
\t\tcompatible = "qcom,wcd9385-codec";
\t\tpinctrl-0 = <0x7d1>;
\t\tpinctrl-names = "default";
\t\tqcom,mbhc-buttons-vthreshold-microvolt = <75000 150000 237000 500000 500000 500000 500000 500000>;
\t\tqcom,mbhc-headset-vthreshold-microvolt = <2600000>;
\t\tqcom,mbhc-headphone-vthreshold-microvolt = <75000>;
\t\tqcom,micbias1-microvolt = <2750000>;
\t\tqcom,micbias2-microvolt = <2750000>;
\t\tqcom,micbias3-microvolt = <2750000>;
\t\tqcom,micbias4-microvolt = <2750000>;
\t\tqcom,rx-device = <0x7e3>;
\t\tqcom,tx-device = <0x7e6>;
\t\treset-gpios = <0x90 88 1>;
\t\tvdd-buck-supply = <0x70a>;
\t\tvdd-rxtx-supply = <0x70a>;
\t\tvdd-io-supply = <0x70a>;
\t\tvdd-mic-bias-supply = <0x71c>;
\t\t#sound-dai-cells = <1>;
\t\tphandle = <0x7e7>;
\t};

\tsound-ml {
\t\tcompatible = "qcom,sm8250-sndcard";
\t\tmodel = "Xiaomi Mi 11";
\t\tpinctrl-names = "default", "sleep";
\t\tpinctrl-0 = <0x7d2>;
\t\tpinctrl-1 = <0x7d3>;
\t\taudio-routing =
\t\t\t"AMIC1", "MIC BIAS1",
\t\t\t"AMIC2", "MIC BIAS2",
\t\t\t"AMIC3", "MIC BIAS3",
\t\t\t"AMIC4", "MIC BIAS3",
\t\t\t"AMIC5", "MIC BIAS4",
\t\t\t"TX DMIC0", "MIC BIAS3",
\t\t\t"TX DMIC1", "MIC BIAS3",
\t\t\t"TX DMIC2", "MIC BIAS1",
\t\t\t"TX DMIC3", "MIC BIAS1",
\t\t\t"TX DMIC4", "MIC BIAS4",
\t\t\t"TX DMIC5", "MIC BIAS4",
\t\t\t"TX DMIC0", "VA DMIC0",
\t\t\t"TX DMIC1", "VA DMIC1",
\t\t\t"TX DMIC2", "VA DMIC2",
\t\t\t"TX DMIC3", "VA DMIC3",
\t\t\t"TX DMIC4", "VA DMIC4",
\t\t\t"TX DMIC5", "VA DMIC5",
\t\t\t"VA DMIC0", "VA_MCLK",
\t\t\t"VA DMIC1", "VA_MCLK",
\t\t\t"VA DMIC2", "VA_MCLK",
\t\t\t"VA DMIC3", "VA_MCLK",
\t\t\t"VA DMIC4", "VA_MCLK",
\t\t\t"VA DMIC5", "VA_MCLK",
\t\t\t"VA DMIC0", "MIC BIAS3",
\t\t\t"VA DMIC1", "MIC BIAS3",
\t\t\t"VA DMIC2", "MIC BIAS1",
\t\t\t"VA DMIC3", "MIC BIAS1",
\t\t\t"VA DMIC4", "MIC BIAS4",
\t\t\t"VA DMIC5", "MIC BIAS4",
\t\t\t"IN1_HPHL", "HPHL_OUT",
\t\t\t"IN2_HPHR", "HPHR_OUT",
\t\t\t"IN3_AUX", "AUX_OUT",
\t\t\t"TX SWR_ADC0", "ADC1_OUTPUT",
\t\t\t"TX SWR_ADC1", "ADC2_OUTPUT",
\t\t\t"TX SWR_ADC2", "ADC3_OUTPUT",
\t\t\t"TX SWR_ADC3", "ADC4_OUTPUT",
\t\t\t"TX SWR_DMIC0", "DMIC1_OUTPUT",
\t\t\t"TX SWR_DMIC1", "DMIC2_OUTPUT",
\t\t\t"TX SWR_DMIC2", "DMIC3_OUTPUT",
\t\t\t"TX SWR_DMIC3", "DMIC4_OUTPUT",
\t\t\t"TX SWR_DMIC4", "DMIC5_OUTPUT",
\t\t\t"TX SWR_DMIC5", "DMIC6_OUTPUT",
\t\t\t"TX SWR_DMIC6", "DMIC7_OUTPUT",
\t\t\t"TX SWR_DMIC7", "DMIC8_OUTPUT",
\t\t\t"RX_TX DEC0_INP", "TX DEC0 MUX",
\t\t\t"RX_TX DEC1_INP", "TX DEC1 MUX",
\t\t\t"RX_TX DEC2_INP", "TX DEC2 MUX",
\t\t\t"RX_TX DEC3_INP", "TX DEC3 MUX",
\t\t\t"VA DMIC0", "VA MIC BIAS3",
\t\t\t"VA DMIC1", "VA MIC BIAS3",
\t\t\t"VA DMIC2", "VA MIC BIAS1",
\t\t\t"VA DMIC3", "VA MIC BIAS1",
\t\t\t"VA DMIC4", "VA MIC BIAS4",
\t\t\t"VA DMIC5", "VA MIC BIAS4";

\t\tmm1-dai-link {
\t\t\tlink-name = "MultiMedia1";

\t\t\tcpu {
\t\t\t\tsound-dai = <0x7d8 0>;
\t\t\t};
\t\t};

\t\tmm2-dai-link {
\t\t\tlink-name = "MultiMedia2";

\t\t\tcpu {
\t\t\t\tsound-dai = <0x7d8 1>;
\t\t\t};
\t\t};

\t\tmm3-dai-link {
\t\t\tlink-name = "MultiMedia3";

\t\t\tcpu {
\t\t\t\tsound-dai = <0x7d8 2>;
\t\t\t};
\t\t};

\t\tspeaker-dai-link {
\t\t\tlink-name = "Speaker Playback";

\t\t\tcodec {
\t\t\t\tsound-dai = <0x7d4 0 0x7d5 0>;
\t\t\t};

\t\t\tcpu {
\t\t\t\tsound-dai = <0x7d6 20>;
\t\t\t};

\t\t\tplatform {
\t\t\t\tsound-dai = <0x7d9>;
\t\t\t};
\t\t};

\t\tva-dai-link {
\t\t\tlink-name = "VA Capture";

\t\t\tcodec {
\t\t\t\tsound-dai = <0x7e0 0>;
\t\t\t};

\t\t\tcpu {
\t\t\t\tsound-dai = <0x7d6 110>;
\t\t\t};

\t\t\tplatform {
\t\t\t\tsound-dai = <0x7d9>;
\t\t\t};
\t\t};

\t\twcd-playback-dai-link {
\t\t\tlink-name = "WCD Playback";

\t\t\tcodec {
\t\t\t\tsound-dai = <0x7e7 0 0x7e2 0 0x7e1 0>;
\t\t\t};

\t\t\tcpu {
\t\t\t\tsound-dai = <0x7d6 113>;
\t\t\t};

\t\t\tplatform {
\t\t\t\tsound-dai = <0x7d9>;
\t\t\t};
\t\t};

\t\twcd-capture-dai-link {
\t\t\tlink-name = "WCD Capture";

\t\t\tcodec {
\t\t\t\tsound-dai = <0x7e7 1 0x7e5 0 0x7e4 0>;
\t\t\t};

\t\t\tcpu {
\t\t\t\tsound-dai = <0x7d6 120>;
\t\t\t};

\t\t\tplatform {
\t\t\t\tsound-dai = <0x7d9>;
\t\t\t};
\t\t};
\t};

"""
    dts = insert_before_node(dts, "/soc", audio_root_nodes)

    # 11b. Mainline Adreno 660 GPU (phandle 0x71), GMU (0x7b0), and Adreno SMMU (0xea).
    #      Preserves stock pil_gpu_mem phandle <0x296> (0x8e71a000) and msm_gpu <0x71>.
    adreno_smmu_ml = """\t\tiommu@3da0000 {
\t\t\tcompatible = "qcom,sm8350-smmu-500", "qcom,adreno-smmu", "qcom,smmu-500", "arm,mmu-500";
\t\t\treg = <0x3da0000 0x20000>;
\t\t\t#iommu-cells = <2>;
\t\t\t#global-interrupts = <2>;
\t\t\tinterrupts = <0 672 4 0 673 4 0 678 4 0 679 4 0 680 4 0 681 4 0 682 4 0 683 4 0 684 4 0 685 4 0 686 4 0 687 4>;
\t\t\tclocks = <0x2e 42 0x2e 43 0x32 0 0x32 16 0x32 4 0x32 20 0x32 18>;
\t\t\tclock-names = "bus", "iface", "ahb", "hlos1_vote_gpu_smmu", "cx_gmu", "hub_cx_int", "hub_aon";
\t\t\tpower-domains = <0x32 0>;
\t\t\tdma-coherent;
\t\t\tphandle = <0xea>;
\t\t};"""
    dts = replace_node(dts, "/soc/kgsl-smmu@3da0000", adreno_smmu_ml)

    gpu_ml = """\t\tgmu@3d6a000 {
\t\t\tcompatible = "qcom,adreno-gmu-660.1", "qcom,adreno-gmu";
\t\t\treg = <0x3d6a000 0x34000 0x3de0000 0x10000 0xb290000 0x10000>;
\t\t\treg-names = "gmu", "rscc", "gmu_pdc";
\t\t\tinterrupts = <0 304 4 0 305 4>;
\t\t\tinterrupt-names = "hfi", "gmu";
\t\t\tclocks = <0x32 4 0x32 10 0x2e 25 0x2e 42 0x32 0 0x32 20 0x32 16>;
\t\t\tclock-names = "gmu", "cxo", "axi", "memnoc", "ahb", "hub", "smmu_vote";
\t\t\tpower-domains = <0x32 0 0x32 1>;
\t\t\tpower-domain-names = "cx", "gx";
\t\t\tiommus = <0xea 5 0x400>;
\t\t\toperating-points-v2 = <0x7b1>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x7b0>;

\t\t\topp-table {
\t\t\t\tcompatible = "operating-points-v2";
\t\t\t\tphandle = <0x7b1>;

\t\t\t\topp-200000000 {
\t\t\t\t\topp-hz = /bits/ 64 <200000000>;
\t\t\t\t\topp-level = <48>;
\t\t\t\t};
\t\t\t};
\t\t};

\t\tgpu@3d00000 {
\t\t\tcompatible = "qcom,adreno-660.1", "qcom,adreno";
\t\t\treg = <0x3d00000 0x40000 0x3d9e000 0x1000 0x3d61000 0x800>;
\t\t\treg-names = "kgsl_3d0_reg_memory", "cx_mem", "cx_dbgc";
\t\t\tinterrupts = <0 300 4>;
\t\t\tiommus = <0xea 0 0x400 0xea 1 0x400>;
\t\t\toperating-points-v2 = <0x7b2>;
\t\t\tqcom,gmu = <0x7b0>;
\t\t\t#cooling-cells = <2>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x71>;

\t\t\tzap-shader {
\t\t\t\tmemory-region = <0x296>;
\t\t\t\tfirmware-name = "qcom/sm8350/a660_zap.mbn";
\t\t\t};

\t\t\topp-table {
\t\t\t\tcompatible = "operating-points-v2";
\t\t\t\tphandle = <0x7b2>;

\t\t\t\topp-840000000 { opp-hz = /bits/ 64 <840000000>; opp-level = <416>; };
\t\t\t\topp-778000000 { opp-hz = /bits/ 64 <778000000>; opp-level = <384>; };
\t\t\t\topp-738000000 { opp-hz = /bits/ 64 <738000000>; opp-level = <320>; };
\t\t\t\topp-676000000 { opp-hz = /bits/ 64 <676000000>; opp-level = <256>; };
\t\t\t\topp-608000000 { opp-hz = /bits/ 64 <608000000>; opp-level = <224>; };
\t\t\t\topp-540000000 { opp-hz = /bits/ 64 <540000000>; opp-level = <192>; };
\t\t\t\topp-491000000 { opp-hz = /bits/ 64 <491000000>; opp-level = <144>; };
\t\t\t\topp-443000000 { opp-hz = /bits/ 64 <443000000>; opp-level = <128>; };
\t\t\t\topp-379000000 { opp-hz = /bits/ 64 <379000000>; opp-level = <80>; };
\t\t\t\topp-315000000 { opp-hz = /bits/ 64 <315000000>; opp-level = <64>; };
\t\t\t};
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,kgsl-3d0@3d00000", gpu_ml)

    dts = replace_node_body(
        dts,
        "/__symbols__",
        lambda b: (
            b.replace('"/soc/qcom,kgsl-3d0@3d00000"', '"/soc/gpu@3d00000"')
            .replace('"/soc/kgsl-smmu@3da0000"', '"/soc/iommu@3da0000"')
        ),
    )

    # 12. Pre-disable dtbo_b[31] camera gpio-regulator@0..3 (their vin-supply points
    #     to downstream stock rpmh-regulator-bobc1 / rpmh-regulator-smpb12 which have
    #     no mainline driver, leaving 0..3.gpio-regulator permanently deferred), and
    #     pre-disable stock dtbo_b[31] display_gpio_regulator@1 / display_panel_vddd /
    #     touch_avddsource_vreg so our mainline regulators own GPIO 12, 83, and 132.
    gpio_reg_stubs = "".join(
        f'\n\t\tgpio-regulator@{idx} {{\n\t\t\tstatus = "disabled";\n\t\t}};\n'
        for idx in range(4)
    ) + (
        '\n\t\tdisplay_gpio_regulator@1 {\n\t\t\tstatus = "disabled";\n\t\t};\n'
        '\n\t\tdisplay_panel_vddd {\n\t\t\tstatus = "disabled";\n\t\t};\n'
        '\n\t\ttouch_avddsource_vreg {\n\t\t\tstatus = "disabled";\n\t\t};\n'
        '\n\t\tqcom,dsi-display-primary {\n\t\t\tstatus = "disabled";\n\t\t};\n'
    )
    dts = replace_node_body(
        dts,
        "/soc",
        lambda b: b[:b.rfind("}")] + gpio_reg_stubs + b[b.rfind("}"):],
    )

    # 13. Replace stock /soc/thermal-zones (which uses downstream 0xfffffffe
    #     cooling limits causing cpufreq-cpu4/7 -22 and qcom,cpu-isolate stubs)
    #     with mainline SM8350 thermal zones (TSENS0 0..14, TSENS1 0..13, and
    #     PM8350/PM8350B/PM8350C/PMR735A temp-alarm) while preserving phandle 0x3bf
    #     for dtbo_b[31] target = <&thermal_zones> resolution.
    tz_lines = [
        "\t\tthermal-zones {",
        "\t\t\tphandle = <0x3bf>;",
    ]
    next_ph = 0x760

    def _add_cpu_tz(name: str, sensor_ph: int, ch: int, cpus: list[int]) -> None:
        nonlocal next_ph
        t0 = next_ph
        next_ph += 1
        cdevs = ", ".join(f"<{hex(c)} 0xffffffff 0xffffffff>" for c in cpus)
        tz_lines.append(f"""\t\t\t{name} {{
\t\t\t\tpolling-delay-passive = <250>;
\t\t\t\tthermal-sensors = <{hex(sensor_ph)} {ch}>;
\t\t\t\ttrips {{
\t\t\t\t\ttrip-point0 {{
\t\t\t\t\t\ttemperature = <90000>;
\t\t\t\t\t\thysteresis = <2000>;
\t\t\t\t\t\ttype = "passive";
\t\t\t\t\t\tphandle = <{hex(t0)}>;
\t\t\t\t\t}};
\t\t\t\t\tcpu-crit {{
\t\t\t\t\t\ttemperature = <110000>;
\t\t\t\t\t\thysteresis = <1000>;
\t\t\t\t\t\ttype = "critical";
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t\tcooling-maps {{
\t\t\t\t\tmap0 {{
\t\t\t\t\t\ttrip = <{hex(t0)}>;
\t\t\t\t\t\tcooling-device = {cdevs};
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t}};""")

    def _add_simple_tz(name: str, sensor_spec: str, crit_mc: int = 115000) -> None:
        tz_lines.append(f"""\t\t\t{name} {{
\t\t\t\tpolling-delay-passive = <250>;
\t\t\t\tthermal-sensors = <{sensor_spec}>;
\t\t\t\ttrips {{
\t\t\t\t\ttrip-crit {{
\t\t\t\t\t\ttemperature = <{crit_mc}>;
\t\t\t\t\t\thysteresis = <1000>;
\t\t\t\t\t\ttype = "critical";
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t}};""")

    def _add_pmic_alarm_tz(name: str, sensor_ph: int) -> None:
        tz_lines.append(f"""\t\t\t{name} {{
\t\t\t\tpolling-delay-passive = <100>;
\t\t\t\tthermal-sensors = <{hex(sensor_ph)}>;
\t\t\t\ttrips {{
\t\t\t\t\ttrip0 {{
\t\t\t\t\t\ttemperature = <95000>;
\t\t\t\t\t\thysteresis = <0>;
\t\t\t\t\t\ttype = "passive";
\t\t\t\t\t}};
\t\t\t\t\ttrip-crit {{
\t\t\t\t\t\ttemperature = <115000>;
\t\t\t\t\t\thysteresis = <0>;
\t\t\t\t\t\ttype = "critical";
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t}};""")

    silver = [0x0f, 0x10, 0x11, 0x12]
    gold = [0x13, 0x14, 0x15]
    prime = [0x16]

    _add_simple_tz("aoss0-thermal", "0x47 0")
    for i, ch in enumerate([1, 2, 3, 4]):
        _add_cpu_tz(f"cpu{i}-thermal", 0x47, ch, silver)
    _add_simple_tz("cluster0-thermal", "0x47 5", 110000)
    _add_simple_tz("cluster1-thermal", "0x47 6", 110000)
    for name, ch, grp in [
        ("cpu4-top-thermal", 7, gold),
        ("cpu5-top-thermal", 8, gold),
        ("cpu6-top-thermal", 9, gold),
        ("cpu7-top-thermal", 10, prime),
        ("cpu4-bottom-thermal", 11, gold),
        ("cpu5-bottom-thermal", 12, gold),
        ("cpu6-bottom-thermal", 13, gold),
        ("cpu7-bottom-thermal", 14, prime),
    ]:
        _add_cpu_tz(name, 0x47, ch, grp)

    def _add_gpu_tz(name: str, ch: int) -> None:
        nonlocal next_ph
        t0 = next_ph
        next_ph += 1
        tz_lines.append(f"""\t\t\t{name} {{
\t\t\t\tpolling-delay-passive = <250>;
\t\t\t\tthermal-sensors = <0x3f {ch}>;
\t\t\t\ttrips {{
\t\t\t\t\ttrip-point0 {{
\t\t\t\t\t\ttemperature = <85000>;
\t\t\t\t\t\thysteresis = <1000>;
\t\t\t\t\t\ttype = "passive";
\t\t\t\t\t\tphandle = <{hex(t0)}>;
\t\t\t\t\t}};
\t\t\t\t\ttrip-point1 {{
\t\t\t\t\t\ttemperature = <90000>;
\t\t\t\t\t\thysteresis = <1000>;
\t\t\t\t\t\ttype = "hot";
\t\t\t\t\t}};
\t\t\t\t\ttrip-point2 {{
\t\t\t\t\t\ttemperature = <110000>;
\t\t\t\t\t\thysteresis = <1000>;
\t\t\t\t\t\ttype = "critical";
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t\tcooling-maps {{
\t\t\t\t\tmap0 {{
\t\t\t\t\t\ttrip = <{hex(t0)}>;
\t\t\t\t\t\tcooling-device = <0x71 0xffffffff 0xffffffff>;
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t}};""")

    _add_simple_tz("aoss1-thermal", "0x3f 0")
    _add_gpu_tz("gpu-top-thermal", 1)
    _add_gpu_tz("gpu-bottom-thermal", 2)
    for name, ch in [
        ("nspss1-thermal", 3),
        ("nspss2-thermal", 4),
        ("nspss3-thermal", 5),
        ("video-thermal", 6),
        ("mem-thermal", 7),
        ("modem1-top-thermal", 8),
        ("modem2-top-thermal", 9),
        ("modem3-top-thermal", 10),
        ("modem4-top-thermal", 11),
        ("camera-top-thermal", 12),
        ("cam-bottom-thermal", 13),
    ]:
        _add_simple_tz(name, f"0x3f {ch}")

    _add_pmic_alarm_tz("pm8350-thermal", 0x758)
    _add_pmic_alarm_tz("pm8350b-thermal", 0x759)
    _add_pmic_alarm_tz("pm8350c-thermal", 0x75a)
    _add_pmic_alarm_tz("pmr735a-thermal", 0x75b)
    tz_lines.append("\t\t};")
    dts = replace_node(dts, "/soc/thermal-zones", "\n".join(tz_lines))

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
