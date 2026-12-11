#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Generate a bootable OnePlus 9 Pro (LE2123, lemonadep, SM8350) hybrid DTB
reproducibly from the dumped stock v3 vendor_boot_b dtb#0.

Why a stock-dtb0-based hybrid DTB is needed (same Oplus Qualcomm ABL quirk as
omnipha/linux-qualcomm-sm8450 tools/gt2pro_hybrid_dtb.py):
    Stock Oplus SM8350 ABL refuses standalone mainline-compiled DTBs in
    vendor_boot_b (staying in / returning to fastboot), whereas modifying
    stock dtb#0 from vendor_boot_b.img in-place preserves the exact skeleton
    and __symbols__ expected by ABL and dtbo_b[0] while exposing mainline
    Linux 7.3.8 SM8350 subsystem nodes.
"""

import argparse
import os
import re
import struct
import subprocess
import tempfile

FDT_MAGIC_BYTES = b"\xd0\x0d\xfe\xed"
VENDOR_BOOT_MAGIC = b"VNDRBOOT"
HEADER_V3_STRUCT = struct.Struct("<8s5I2048sI16sIIQ")

DEFAULT_BOOTARGS = (
    "earlycon=tty0,115200n8 console=tty0 console=ttyMSM0,115200n8 "
    "console=ttyGS0 ignore_loglevel loglevel=8 initcall_debug printk.time=1 "
    "clk_ignore_unused pd_ignore_unused nokaslr "
    "panic_on_no_udc=1 oops=panic panic=5 lemonadep_watchdog=600"
)


def align_up(size: int, page_size: int) -> int:
    return ((size + page_size - 1) // page_size) * page_size


def extract_dtb0_from_vendor_boot_v3(vboot_path: str) -> bytes:
    raw = open(vboot_path, "rb").read()
    fields = HEADER_V3_STRUCT.unpack_from(raw, 0)
    if fields[0] != VENDOR_BOOT_MAGIC:
        raise ValueError(f"{vboot_path}: bad VNDRBOOT magic")
    if fields[1] != 3:
        raise ValueError(f"{vboot_path}: expected header version 3, got {fields[1]}")
    page_size = fields[2]
    vramdisk_size = fields[5]
    header_size = fields[9]
    dtb_size = fields[10]
    vramdisk_off = align_up(header_size, page_size)
    dtb_off = vramdisk_off + align_up(vramdisk_size, page_size)
    dtb_region = raw[dtb_off:dtb_off + dtb_size]
    if dtb_region[:4] != FDT_MAGIC_BYTES:
        raise ValueError(f"{vboot_path}: DTB #0 missing FDT magic")
    sz = struct.unpack(">I", dtb_region[4:8])[0]
    return dtb_region[:sz]


def find_matching_brace(text: str, open_idx: int) -> int:
    depth = 0
    i = open_idx
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if ch == '"' and (i == 0 or text[i - 1] != "\\"):
            in_str = not in_str
        elif not in_str:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    raise ValueError(f"Unmatched '{{' at offset {open_idx}")


def find_node_span(text: str, path: str) -> tuple[int, int]:
    if path == "/":
        m = re.search(r'(?m)^/\s*\{', text)
        if not m:
            raise KeyError("root node / not found")
        brace = text.find("{", m.start())
        close = find_matching_brace(text, brace)
        semi = text.find(";", close)
        return m.start(), (semi + 1 if semi != -1 else close + 1)

    parts = [p for p in path.split("/") if p]
    cur_start, cur_end = find_node_span(text, "/")
    for depth_idx, part in enumerate(parts, start=1):
        sub = text[cur_start:cur_end]
        indent = "\t" * depth_idx
        pat = re.compile(rf'(?m)^{indent}{re.escape(part)}\s*\{{')
        m = pat.search(sub)
        if not m:
            raise KeyError(f"Node '{part}' not found while resolving '{path}'")
        abs_start = cur_start + m.start()
        brace = text.find("{", abs_start)
        close = find_matching_brace(text, brace)
        semi = text.find(";", close)
        cur_start = abs_start
        cur_end = (semi + 1) if semi != -1 else (close + 1)
    return cur_start, cur_end


def replace_node(text: str, path: str, new_block: str) -> str:
    s, e = find_node_span(text, path)
    return text[:s] + new_block + text[e:]


def replace_node_body(text: str, path: str, fn) -> str:
    s, e = find_node_span(text, path)
    return text[:s] + fn(text[s:e]) + text[e:]


def insert_before_node(text: str, target_path: str, snippet: str) -> str:
    s, _ = find_node_span(text, target_path)
    return text[:s] + snippet + text[s:]


def node_prop_indent(block: str) -> str:
    m = re.match(r'^(\t*)', block)
    return (m.group(1) if m else "") + "\t"


def set_prop(block: str, prop: str, new_line: str) -> str:
    indent = node_prop_indent(block)
    pat = re.compile(rf'(?m)^{indent}{re.escape(prop)}(?:\s*=.*?)?;\s*$')
    if pat.search(block):
        return pat.sub(new_line, block, count=1)
    open_nl = block.find("\n", block.find("{"))
    return block[:open_nl + 1] + new_line + "\n" + block[open_nl + 1:]


def del_prop(block: str, prop: str) -> str:
    indent = node_prop_indent(block)
    pat = re.compile(rf'(?m)^{indent}{re.escape(prop)}(?:\s*=.*?)?;\n?')
    return pat.sub("", block)


def build_hybrid_dts(stock_dtb0: bytes, bootargs: str) -> str:
    with tempfile.TemporaryDirectory() as td:
        in_dtb = os.path.join(td, "stock0.dtb")
        open(in_dtb, "wb").write(stock_dtb0)
        dts = subprocess.check_output(
            ["dtc", "-I", "dtb", "-O", "dts", in_dtb],
            stderr=subprocess.DEVNULL,
        ).decode("utf-8")

    # 1. /chosen: simple-framebuffer at stock splash_region (0xe4d00000, 1080x2412) + bootargs
    chosen_new = f"""\tchosen {{
\t\t#address-cells = <0x02>;
\t\t#size-cells = <0x02>;
\t\tranges;
\t\tstdout-path = "framebuffer0";
\t\tbootargs = "{bootargs}";

\t\tframebuffer@e4d00000 {{
\t\t\tcompatible = "simple-framebuffer";
\t\t\treg = <0x00 0xe4d00000 0x00 0x2300000>;
\t\t\twidth = <1080>;
\t\t\theight = <2412>;
\t\t\tstride = <4320>;
\t\t\tformat = "a8r8g8b8";
\t\t}};
\t}};"""
    dts = replace_node(dts, "/chosen", chosen_new)

    # 1b. /reserved-memory/splash_region: add no-map so simpledrm can ioremap_wc it
    dts = replace_node_body(
        dts,
        "/reserved-memory/splash_region",
        lambda b: set_prop(b, "no-map", "\t\t\tno-map;"),
    )

    # 2. /cpus: drop downstream power-domains that conflict with mainline PSCI idle
    def _clean_cpus(blk: str) -> str:
        blk = re.sub(r'(?m)^\t{3}power-domains = <[^>]+>;\n', "", blk)
        blk = re.sub(r'(?m)^\t{3}power-domain-names = "psci";\n', "", blk)
        return blk

    dts = replace_node_body(dts, "/cpus", _clean_cpus)

    # 3. /firmware/scm: use mainline SM8350 compatible, drop qcom,dload-mode
    def _scm(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,scm-sm8350", "qcom,scm";')
        blk = del_prop(blk, "qcom,dload-mode")
        return blk

    dts = replace_node_body(dts, "/firmware/scm", _scm)

    # 4. /soc/interrupt-controller@b220000 (PDC): add "qcom,pdc" compatible so
    #    mainline qcom-pdc probes and unblocks spmi@c440000 + nvmem-reboot-mode!
    dts = replace_node_body(
        dts,
        "/soc/interrupt-controller@b220000",
        lambda b: set_prop(b, "compatible", '\t\t\tcompatible = "qcom,sm8350-pdc", "qcom,pdc";'),
    )

    # 5. /soc/pinctrl@f000000 (TLMM): switch to mainline compatible, APPS TLMM tile base
    #    0x0f100000 (NOT stock 0x0f000000 which hits XPU-protected registers!), and reserve TZ GPIOs.
    def _tlmm(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-tlmm";')
        blk = set_prop(
            blk,
            "reg",
            "\t\t\treg = <0xf100000 0x300000>;\n"
            "\t\t\tgpio-ranges = <0x93 0x00 0x00 204>;\n"
            "\t\t\tgpio-reserved-ranges = <52 8>;",
        )
        return blk

    dts = replace_node_body(dts, "/soc/pinctrl@f000000", _tlmm)

    # 6. /soc/apps-smmu@15000000: switch to mainline arm,mmu-500 compatible
    def _smmu(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-smmu-500", "arm,mmu-500";')
        blk = set_prop(blk, "reg", "\t\t\treg = <0x15000000 0x100000>;")
        blk = del_prop(blk, "reg-names")
        blk = del_prop(blk, "interconnects")
        return blk

    dts = replace_node_body(dts, "/soc/apps-smmu@15000000", _smmu)

    # 7. /soc/qcom,gcc@100000 (phandle 0x31): switch to mainline qcom,gcc-sm8350
    #    Include UFS symbol clocks (0x731) and USB3 QMP PIPE clock (0x721)
    #    matching sm8350.dtsi so gcc_usb3_prim_phy_pipe_clk resolves its parent.
    gcc_new = """\t\tqcom,gcc@100000 {
\t\t\tcompatible = "qcom,gcc-sm8350";
\t\t\treg = <0x100000 0x1f0000>;
\t\t\tclocks = <0x701 0x00 0x3be 0x731 0x00 0x731 0x01 0x731 0x02 0x721 0x00>;
\t\t\tclock-names = "bi_tcxo", "sleep_clk", "ufs_phy_rx_symbol_0_clk", "ufs_phy_rx_symbol_1_clk", "ufs_phy_tx_symbol_0_clk", "usb3_phy_wrapper_gcc_usb30_pipe_clk";
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x31>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,gcc@100000", gcc_new)

    # 8. Add vph-pwr-regulator at root + mainline RPMh clock/power/regulator children
    #    inside /soc/rsc@18200000 (keeping stock children intact for phandle refs).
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
\t\t\t\tclocks = <0x3bd>;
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

\t\t\t\t\topp1 {
\t\t\t\t\t\topp-level = <16>;
\t\t\t\t\t};

\t\t\t\t\topp2 {
\t\t\t\t\t\topp-level = <48>;
\t\t\t\t\t};

\t\t\t\t\topp3 {
\t\t\t\t\t\topp-level = <64>;
\t\t\t\t\t};

\t\t\t\t\topp4 {
\t\t\t\t\t\topp-level = <128>;
\t\t\t\t\t};

\t\t\t\t\topp5 {
\t\t\t\t\t\topp-level = <192>;
\t\t\t\t\t};

\t\t\t\t\topp6 {
\t\t\t\t\t\topp-level = <256>;
\t\t\t\t\t};

\t\t\t\t\topp7 {
\t\t\t\t\t\topp-level = <320>;
\t\t\t\t\t};

\t\t\t\t\topp8 {
\t\t\t\t\t\topp-level = <384>;
\t\t\t\t\t};

\t\t\t\t\topp9 {
\t\t\t\t\t\topp-level = <416>;
\t\t\t\t\t};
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
\t\t\t\t\tregulator-max-microvolt = <1000000>;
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
\t\t\t\t\tregulator-min-microvolt = <2504000>;
\t\t\t\t\tregulator-max-microvolt = <2952000>;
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

    def _add_rpmh(blk: str) -> str:
        close = blk.rfind("}")
        return blk[:close] + rpmh_children + blk[close:]

    dts = replace_node_body(dts, "/soc/rsc@18200000", _add_rpmh)

    # 9. Replace disabled stock USB/UFS nodes with minimal disabled stubs
    #    (preserving their phandle so dtbo_b[0] fixups still resolve while
    #    keeping hybrid DTB <= stock dtb#0 size 476,689 B for in-place swap).
    def _stub_disabled(blk: str) -> str:
        header = blk.splitlines()[0]
        ph = re.search(r'^\t{3}phandle = <0x[0-9a-f]+>;', blk, re.M)
        ph_line = f"\n{ph.group(0)}" if ph else ""
        return f'{header}\n\t\t\tstatus = "disabled";{ph_line}\n\t\t}};'

    for disable_path in [
        "/soc/ssusb@a600000",
        "/soc/ssusb@a800000",
        "/soc/hsphy@88e3000",
        "/soc/ssphy@88e8000",
        "/soc/ufshc@1d84000",
        "/soc/ufsphy_mem@1d87000",
        "/soc/qcom,kgsl-3d0@3d00000",
    ]:
        try:
            dts = replace_node_body(dts, disable_path, _stub_disabled)
        except KeyError:
            pass

    # Disable display RSC (not used by mainline boot; avoids spurious bcm_voter)
    dts = replace_node_body(
        dts,
        "/soc/rsc@af20000",
        lambda b: set_prop(b, "status", '\t\t\tstatus = "disabled";'),
    )

    # Remove stock display/camera SMMU stream bindings so arm-smmu does not
    # hijack active bootloader MDSS splash SIDs (0x820/0xc20) into an empty
    # translated context bank.
    for iommu_stub in [
        "/soc/qcom,smmu_sde_unsec_cb",
        "/soc/qcom,smmu_sde_sec_cb",
        "/soc/qcom,cam_smmu/msm_cam_smmu_ife",
        "/soc/qcom,cam_smmu/msm_cam_smmu_jpeg",
        "/soc/qcom,cam_smmu/msm_cam_smmu_icp",
        "/soc/qcom,cam_smmu/msm_cam_smmu_cpas_cdm",
    ]:
        try:
            dts = replace_node_body(dts, iommu_stub, lambda b: del_prop(b, "iommus"))
        except KeyError:
            pass

    usb_ml_nodes = """\t\tphy-ml@88e3000 {
\t\t\tcompatible = "qcom,sm8350-usb-hs-phy", "qcom,usb-snps-hs-7nm-phy";
\t\t\treg = <0x88e3000 0x400>;
\t\t\tstatus = "okay";
\t\t\t#phy-cells = <0x00>;
\t\t\tclocks = <0x701 0x00>;
\t\t\tclock-names = "ref";
\t\t\tresets = <0x31 20>;
\t\t\tvdda-pll-supply = <0x715>;
\t\t\tvdda18-supply = <0x71d>;
\t\t\tvdda33-supply = <0x712>;
\t\t\tphandle = <0x720>;
\t\t};

\t\tphy-ml@88e8000 {
\t\t\tcompatible = "qcom,sm8350-qmp-usb3-dp-phy";
\t\t\treg = <0x88e8000 0x3000>;
\t\t\tstatus = "okay";
\t\t\tclocks = <0x31 187 0x701 0x00 0x31 189 0x31 190>;
\t\t\tclock-names = "aux", "ref", "com_aux", "usb3_pipe";
\t\t\tresets = <0x31 28 0x31 30>;
\t\t\treset-names = "phy", "common";
\t\t\tvdda-phy-supply = <0x711>;
\t\t\tvdda-pll-supply = <0x716>;
\t\t\t#clock-cells = <0x01>;
\t\t\t#phy-cells = <0x01>;
\t\t\torientation-switch;
\t\t\tphandle = <0x721>;
\t\t};

\t\tusb-ml@a6f8800 {
\t\t\tcompatible = "qcom,sm8350-dwc3", "qcom,dwc3";
\t\t\treg = <0xa6f8800 0x400>;
\t\t\tstatus = "okay";
\t\t\t#address-cells = <0x01>;
\t\t\t#size-cells = <0x01>;
\t\t\tranges;
\t\t\tclocks = <0x31 23 0x31 173 0x31 18 0x31 179 0x31 176>;
\t\t\tclock-names = "cfg_noc", "core", "iface", "sleep", "mock_utmi";
\t\t\tassigned-clocks = <0x31 176 0x31 173>;
\t\t\tassigned-clock-rates = <19200000 200000000>;
\t\t\tinterrupts-extended = <0x01 0 130 4 0x01 0 131 4 0x2a 14 3 0x2a 15 3 0x2a 17 4>;
\t\t\tinterrupt-names = "pwr_event", "hs_phy_irq", "dp_hs_phy_irq", "dm_hs_phy_irq", "ss_phy_irq";
\t\t\tpower-domains = <0x31 4>;
\t\t\tresets = <0x31 26>;

\t\t\tusb@a600000 {
\t\t\t\tcompatible = "snps,dwc3";
\t\t\t\treg = <0xa600000 0xe000>;
\t\t\t\tinterrupts = <0 133 4>;
\t\t\t\tiommus = <0x29 0 0>;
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
\t\t\t};
\t\t};

"""
    ufs_ml_nodes = """\t\tufsphy-ml@1d87000 {
\t\t\tcompatible = "qcom,sm8350-qmp-ufs-phy";
\t\t\treg = <0x1d87000 0x1000>;
\t\t\tclocks = <0x701 0x00 0x31 161 0x31 134>;
\t\t\tclock-names = "ref", "ref_aux", "qref";
\t\t\tpower-domains = <0x31 3>;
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
\t\t\tresets = <0x31 25>;
\t\t\treset-names = "rst";
\t\t\treset-gpios = <0x93 203 1>;
\t\t\tpower-domains = <0x31 3>;
\t\t\tiommus = <0x29 0xe0 0>;
\t\t\tdma-coherent;
\t\t\tclock-names = "core_clk", "bus_aggr_clk", "iface_clk", "core_clk_unipro", "ref_clk", "tx_lane0_sync_clk", "rx_lane0_sync_clk", "rx_lane1_sync_clk";
\t\t\tclocks = <0x31 155 0x31 16 0x31 154 0x31 170 0x701 0 0x31 168 0x31 164 0x31 166>;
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
        open(dts_path, "w").write(hybrid_dts)
        subprocess.check_call(
            ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", args.out_dtb, dts_path]
        )
    print(f"Generated hybrid DTB: {args.out_dtb} ({os.path.getsize(args.out_dtb)} B)")


if __name__ == "__main__":
    main()
