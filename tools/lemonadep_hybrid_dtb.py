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
    "earlycon=tty0,115200n8 console=ttyMSM0,115200n8 console=tty0 "
    "loglevel=7 printk.time=1 "
    "clk_ignore_unused pd_ignore_unused nokaslr "
    "qcom_scm.download_mode=0 ramoops.ecc=16 panic_on_no_udc=1 "
    "oops=panic panic=5 lemonadep_watchdog=600 "
    "root=PARTLABEL=linux rootfstype=ext4 rw rootwait"
)


def align_up(size: int, page_size: int) -> int:
    return ((size + page_size - 1) // page_size) * page_size


def extract_dtb0_from_vendor_boot_v3(vboot_path: str) -> bytes:
    with open(vboot_path, "rb") as f:
        raw = f.read()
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
        pat = re.compile(rf'(?m)^{indent}(?:[A-Za-z0-9_]+:\s*)*{re.escape(part)}\s*\{{')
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
        with open(in_dtb, "wb") as f:
            f.write(stock_dtb0)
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

    # 1b. /reserved-memory/splash_region: add no-map so simpledrm can ioremap_wc it,
    #     and pre-declare ramoops@0xE9700000 with no-map + ecc-size=16 so dtbo_b[0]'s
    #     overlay merges cleanly with Reed-Solomon ECC and uncached writes.
    dts = replace_node_body(
        dts,
        "/reserved-memory/splash_region",
        lambda b: set_prop(b, "no-map", "\t\t\tno-map;"),
    )
    dts = insert_before_node(
        dts,
        "/reserved-memory/splash_region",
        "\t\tramoops@0xE9700000 {\n\t\t\tno-map;\n\t\t\tecc-size = <16>;\n\t\t};\n\n"
        "\t\tmemory@9b800000 {\n\t\t\tcompatible = \"qcom,rmtfs-mem\";\n"
        "\t\t\treg = <0x00 0x9b800000 0x00 0x280000>;\n\t\t\tno-map;\n"
        "\t\t\tqcom,client-id = <1>;\n\t\t\tqcom,vmid = <15>;\n\t\t};\n\n",
    )

    # 2. /cpus: drop downstream power-domains that conflict with mainline PSCI idle
    #    and convert 2-cell qcom,freq-domain = <0x04 domain 0x04> to 1-cell + clocks
    #    so mainline qcom-cpufreq-hw binds all 3 CPU clusters and thermal cooling.
    def _clean_cpus(blk: str) -> str:
        blk = re.sub(r'(?m)^\t{3}power-domains = <[^>]+>;\n', "", blk)
        blk = re.sub(r'(?m)^\t{3}power-domain-names = "psci";\n', "", blk)
        blk = re.sub(
            r'(?m)^(\t{3}qcom,freq-domain = <0x04 )(0x0[0-2]) 0x04>;\n',
            r'\1\2>;\n\t\t\tclocks = <0x04 \2>;\n',
            blk,
        )
        return blk

    dts = replace_node_body(dts, "/cpus", _clean_cpus)

    # 2b. /soc/qcom,cpufreq-hw (phandle 0x04): switch to mainline qcom,sm8350-cpufreq-epss
    #     while keeping qcom,cpu-isolation child nodes intact for dtbo_b[0] fixups.
    def _cpufreq(blk: str) -> str:
        blk = set_prop(
            blk,
            "compatible",
            '\t\t\tcompatible = "qcom,sm8350-cpufreq-epss", "qcom,cpufreq-epss";',
        )
        blk = set_prop(blk, "clocks", "\t\t\tclocks = <0x701 0x00 0x31 35>;")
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

    # 2c. /soc/tsens@c222000 (phandle 0x4a) & /soc/tsens@c223000 (phandle 0x42):
    #     switch to mainline qcom,sm8350-tsens with TM-first reg order and PDC uplow/critical IRQs.
    def _tsens0(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-tsens", "qcom,tsens-v2";')
        blk = set_prop(blk, "reg", "\t\t\treg = <0xc263000 0x1ff 0xc222000 0x08>;")
        blk = del_prop(blk, "reg-names")
        blk = set_prop(blk, "#qcom,sensors", "\t\t\t#qcom,sensors = <15>;")
        blk = set_prop(blk, "interrupts-extended", "\t\t\tinterrupts-extended = <0x2a 26 4 0x2a 28 4>;")
        blk = set_prop(blk, "interrupt-names", '\t\t\tinterrupt-names = "uplow", "critical";')
        return blk

    def _tsens1(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-tsens", "qcom,tsens-v2";')
        blk = set_prop(blk, "reg", "\t\t\treg = <0xc265000 0x1ff 0xc223000 0x08>;")
        blk = del_prop(blk, "reg-names")
        blk = set_prop(blk, "#qcom,sensors", "\t\t\t#qcom,sensors = <14>;")
        blk = set_prop(blk, "interrupts-extended", "\t\t\tinterrupts-extended = <0x2a 27 4 0x2a 29 4>;")
        blk = set_prop(blk, "interrupt-names", '\t\t\tinterrupt-names = "uplow", "critical";')
        return blk

    dts = replace_node_body(dts, "/soc/tsens@c222000", _tsens0)
    dts = replace_node_body(dts, "/soc/tsens@c223000", _tsens1)

    # 3. /firmware/scm: use mainline SM8350 compatible and preserve
    #    qcom,dload-mode (<0x03 0x13000> = TCSR 0x01fd3000) so qcom_scm_probe()
    #    explicitly clears download mode via SCM IO RMW when
    #    qcom_scm.download_mode=0 is active (issue #20).
    def _scm(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,scm-sm8350", "qcom,scm";')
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
    #    0x0f100000 (NOT stock 0x0f000000 which hits XPU-protected registers!), reserve TZ GPIOs,
    #    and add mainline pinctrl states for display TE (gpio82) and panel reset (gpio24).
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

\t\t\tqup-i2c4-ml-state {
\t\t\t\tpins = "gpio20", "gpio21";
\t\t\t\tfunction = "qup4";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x752>;
\t\t\t};

\t\t\tts-int-active-ml-state {
\t\t\t\tpins = "gpio23";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <8>;
\t\t\t\tbias-disable;
\t\t\t\tinput-enable;
\t\t\t\tphandle = <0x753>;
\t\t\t};

\t\t\tts-reset-active-ml-state {
\t\t\t\tpins = "gpio22";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <8>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x754>;
\t\t\t};

\t\t\tqup-i2c2-ml-state {
\t\t\t\tpins = "gpio12", "gpio13";
\t\t\t\tfunction = "qup2";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x756>;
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

\t\t\twcd-reset-ml-state {
\t\t\t\tpins = "gpio88";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <16>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x79f>;
\t\t\t};

\t\t\tqup-i2c19-ml-state {
\t\t\t\tpins = "gpio76", "gpio77";
\t\t\t\tfunction = "qup19";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7a0>;
\t\t\t};

\t\t\tqup-i2c15-ml-state {
\t\t\t\tpins = "gpio60", "gpio61";
\t\t\t\tfunction = "qup15";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7ab>;
\t\t\t};

\t\t\tqup-i2c17-ml-state {
\t\t\t\tpins = "gpio72", "gpio73";
\t\t\t\tfunction = "qup17";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7ac>;
\t\t\t};

\t\t\taw8697-irq-ml-state {
\t\t\t\tpins = "gpio14";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tinput-enable;
\t\t\t\tphandle = <0x7ad>;
\t\t\t};

\t\t\tnfc-ml-state {
\t\t\t\tpins = "gpio62", "gpio63", "gpio86", "gpio87";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7ae>;
\t\t\t};

\t\t\ttert-mi2s-active-ml-state {
\t\t\t\tphandle = <0x7a3>;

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
\t\t\t\tphandle = <0x7a4>;
\t\t\t};

\t\t\tqup-i2c13-ml-state {
\t\t\t\tpins = "gpio0", "gpio1";
\t\t\t\tfunction = "qup13";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7c0>;
\t\t\t};

\t\t\tcci0-default-ml-state {
\t\t\t\tpins = "gpio107", "gpio108", "gpio109", "gpio110";
\t\t\t\tfunction = "cci_i2c";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7c1>;
\t\t\t};

\t\t\tcci0-sleep-ml-state {
\t\t\t\tpins = "gpio107", "gpio108", "gpio109", "gpio110";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-down;
\t\t\t\tphandle = <0x7c2>;
\t\t\t};

\t\t\tcci1-default-ml-state {
\t\t\t\tpins = "gpio111", "gpio112", "gpio113", "gpio114";
\t\t\t\tfunction = "cci_i2c";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tphandle = <0x7c3>;
\t\t\t};

\t\t\tcci1-sleep-ml-state {
\t\t\t\tpins = "gpio111", "gpio112", "gpio113", "gpio114";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-down;
\t\t\t\tphandle = <0x7c4>;
\t\t\t};

\t\t\tcam-mclk3-default-ml-state {
\t\t\t\tpins = "gpio103";
\t\t\t\tfunction = "cam_mclk";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7c5>;
\t\t\t};

\t\t\tcam-mclk4-default-ml-state {
\t\t\t\tpins = "gpio104";
\t\t\t\tfunction = "cam_mclk";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7c6>;
\t\t\t};

\t\t\tcam-mclk1-default-ml-state {
\t\t\t\tpins = "gpio101";
\t\t\t\tfunction = "cam_mclk";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7dc>;
\t\t\t};

\t\t\tcam-mclk0-default-ml-state {
\t\t\t\tpins = "gpio100";
\t\t\t\tfunction = "cam_mclk";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7e4>;
\t\t\t};

\t\t\tcam-mclk2-default-ml-state {
\t\t\t\tpins = "gpio102";
\t\t\t\tfunction = "cam_mclk";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tphandle = <0x7eb>;
\t\t\t};

\t\t\tfp-int-default-ml-state {
\t\t\t\tpins = "gpio38";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-disable;
\t\t\t\tinput-enable;
\t\t\t\tphandle = <0x7d5>;
\t\t\t};

\t\t\thall-up-irq-ml-state {
\t\t\t\tpins = "gpio50";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tinput-enable;
\t\t\t\tphandle = <0x7d7>;
\t\t\t};

\t\t\thall-down-irq-ml-state {
\t\t\t\tpins = "gpio51";
\t\t\t\tfunction = "gpio";
\t\t\t\tdrive-strength = <2>;
\t\t\t\tbias-pull-up;
\t\t\t\tinput-enable;
\t\t\t\tphandle = <0x7d8>;
\t\t\t};"""

    def _tlmm(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-tlmm";')
        blk = set_prop(
            blk,
            "reg",
            "\t\t\treg = <0xf100000 0x300000>;\n"
            "\t\t\tgpio-ranges = <0x93 0x00 0x00 204>;\n"
            "\t\t\tgpio-reserved-ranges = <52 8>;",
        )
        blk = re.sub(
            r'(?m)^(\t\t\tphandle = <0x93>;\n)',
            r'\1' + tlmm_ml_children + "\n",
            blk,
            count=1,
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

    # Disable unused stock qcom,qsmmuv500-tbu child nodes under apps-smmu@15000000 (#75):
    # Upstream sm8350.dtsi defines no TBU nodes, CONFIG_ARM_SMMU_QCOM_DEBUG is unset,
    # and arm-smmu never populates child devices; leaving them enabled makes fw_devlink
    # misparse their 1-cell downstream interconnects under mainline #interconnect-cells = <2>
    # (even colliding slave IDs 0x200/0x211 with TLMM pinctrl phandles) and fail
    # device_link_add(..., 0x180) once 15000000.apps-smmu has already probed.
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

    # 7. /soc/qcom,gcc@100000 (phandle 0x31): switch to mainline qcom,gcc-sm8350
    #    Include UFS symbol clocks (0x731) and USB3 QMP PIPE clock (0x721)
    #    matching sm8350.dtsi so gcc_usb3_prim_phy_pipe_clk resolves its parent.
    gcc_new = """\t\tqcom,gcc@100000 {
\t\t\tcompatible = "qcom,gcc-sm8350";
\t\t\treg = <0x100000 0x1f0000>;
\t\t\tclocks = <0x701 0x00 0x3be 0x782 0x731 0x00 0x731 0x01 0x731 0x02 0x721 0x00>;
\t\t\tclock-names = "bi_tcxo", "sleep_clk", "pcie_0_pipe_clk", "ufs_phy_rx_symbol_0_clk", "ufs_phy_rx_symbol_1_clk", "ufs_phy_tx_symbol_0_clk", "usb3_phy_wrapper_gcc_usb30_pipe_clk";
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x31>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,gcc@100000", gcc_new)

    # 7b. /soc/qcom,dispcc@af00000 (phandle 0x33): mainline qcom,sm8350-dispcc
    dispcc_new = """\t\tqcom,dispcc@af00000 {
\t\t\tcompatible = "qcom,sm8350-dispcc";
\t\t\treg = <0xaf00000 0x10000>;
\t\t\tclocks = <0x701 0x00 0x742 0x00 0x742 0x01 0x00 0x00 0x721 0x01 0x721 0x02>;
\t\t\tclock-names = "bi_tcxo", "dsi0_phy_pll_out_byteclk", "dsi0_phy_pll_out_dsiclk", "dsi1_phy_pll_out_byteclk", "dsi1_phy_pll_out_dsiclk", "dp_phy_pll_link_clk", "dp_phy_pll_vco_div_clk";
\t\t\tpower-domains = <0x702 6>;
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x33>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,dispcc@af00000", dispcc_new)

    # 7b2. /soc/qcom,gpucc@3d90000 (phandle 0x35): mainline qcom,sm8350-gpucc
    gpucc_new = """\t\tqcom,gpucc@3d90000 {
\t\t\tcompatible = "qcom,sm8350-gpucc";
\t\t\treg = <0x3d90000 0x9000>;
\t\t\tclocks = <0x701 0x00 0x31 39 0x31 40>;
\t\t\tclock-names = "bi_tcxo", "gcc_gpu_gpll0_clk_src", "gcc_gpu_gpll0_div_clk_src";
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x35>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,gpucc@3d90000", gpucc_new)

    # 7b3. /soc/qcom,camcc@ad00000 (phandle 0x34): mainline qcom,sm8350-camcc
    camcc_new = """\t\tqcom,camcc@ad00000 {
\t\t\tcompatible = "qcom,sm8350-camcc";
\t\t\treg = <0xad00000 0x10000>;
\t\t\tclocks = <0x701 0x00 0x3be>;
\t\t\tclock-names = "bi_tcxo", "sleep_clk";
\t\t\tpower-domains = <0x702 6>;
\t\t\trequired-opps = <0x704>;
\t\t\t#clock-cells = <0x01>;
\t\t\t#reset-cells = <0x01>;
\t\t\t#power-domain-cells = <0x01>;
\t\t\tphandle = <0x34>;
\t\t};"""
    dts = replace_node(dts, "/soc/qcom,camcc@ad00000", camcc_new)

    # 7c. /soc/refgen-regulator@88e7000 (phandle 0xe2): mainline qcom,sm8350-refgen-regulator
    def _refgen(blk: str) -> str:
        blk = set_prop(
            blk,
            "compatible",
            '\t\t\tcompatible = "qcom,sm8350-refgen-regulator", "qcom,sm8250-refgen-regulator";',
        )
        blk = set_prop(blk, "reg", "\t\t\treg = <0x88e7000 0x84>;")
        return blk

    dts = replace_node_body(dts, "/soc/refgen-regulator@88e7000", _refgen)

    # 7d. Interconnects needed by MDSS/DPU & PCIe0 (aggre2_noc, mmss_noc, mc_virt, gem_noc, config_noc, system_noc, dc_noc)
    for icc_path, icc_compat in [
        ("/soc/interconnect@1500000", "qcom,sm8350-config-noc"),
        ("/soc/interconnect@1580000", "qcom,sm8350-mc-virt"),
        ("/soc/interconnect@1680000", "qcom,sm8350-system-noc"),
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
            blk = set_prop(blk, "qcom,bcm-voters", "\t\t\tqcom,bcm-voters = <0x8a>;")
            return blk

        dts = replace_node_body(dts, icc_path, _icc)

    # Drop unused 1-cell downstream interconnects on stock /soc/qcom,turing@0x98900000 (#76):
    # qcom,pil-tz-generic has no mainline driver (mainline CDSP uses qcom,sm8350-cdsp-pas
    # in qcom_q6v5_pas) and /soc/interconnect@a0c0000 (qcom,lahaina-nsp_noc) is unbound,
    # while /soc/interconnect@1580000 (0x8d) was switched above to #interconnect-cells = <2>,
    # causing fw_devlink's parse_interconnects() to fail parsing <0xc3 0x29 0x8d 0x200>
    # with "OF: /soc/qcom,turing@0x98900000: #interconnect-cells = 2 found 1".
    try:
        dts = replace_node_body(
            dts,
            "/soc/qcom,turing@0x98900000",
            lambda b: del_prop(b, "interconnects"),
        )
    except KeyError:
        pass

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

\tdisplay-panel-avdd-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "display_panel_avdd";
\t\tregulator-min-microvolt = <5500000>;
\t\tregulator-max-microvolt = <5500000>;
\t\tregulator-always-on;
\t\tregulator-boot-on;
\t\tphandle = <0x74c>;
\t};

\tdisplay-panel-vddr-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "display_panel_vddr";
\t\tregulator-min-microvolt = <1200000>;
\t\tregulator-max-microvolt = <1200000>;
\t\tgpio = <0x93 25 0>;
\t\tenable-active-high;
\t\tregulator-boot-on;
\t\tphandle = <0x74d>;
\t};

\ttouch-vcc-1p8-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "touch_vcc_1p8";
\t\tregulator-min-microvolt = <1800000>;
\t\tregulator-max-microvolt = <1800000>;
\t\tgpio = <0x93 197 0>;
\t\tenable-active-high;
\t\tphandle = <0x751>;
\t};

\tcam-vana-front-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vana_front";
\t\tregulator-min-microvolt = <2800000>;
\t\tregulator-max-microvolt = <2800000>;
\t\tvin-supply = <0x71c>;
\t\tgpio = <0x93 97 0>;
\t\tenable-active-high;
\t\tphandle = <0x7c7>;
\t};

\tcam-vana-mono-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vana_mono";
\t\tregulator-min-microvolt = <2800000>;
\t\tregulator-max-microvolt = <2800000>;
\t\tvin-supply = <0x71c>;
\t\tgpio = <0x93 66 0>;
\t\tenable-active-high;
\t\tphandle = <0x7c8>;
\t};

\tcam-vana-uw-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vana_uw";
\t\tregulator-min-microvolt = <1860000>;
\t\tregulator-max-microvolt = <1860000>;
\t\tvin-supply = <0x71a>;
\t\tgpio = <0x93 195 0>;
\t\tenable-active-high;
\t\tphandle = <0x7dd>;
\t};

\tcam-vdig-uw-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vdig_uw";
\t\tregulator-min-microvolt = <1050000>;
\t\tregulator-max-microvolt = <1050000>;
\t\tvin-supply = <0x71c>;
\t\tgpio = <0x7db 3 0>;
\t\tenable-active-high;
\t\tphandle = <0x7de>;
\t};

\tcam-vaf-uw-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vaf_uw";
\t\tregulator-min-microvolt = <3200000>;
\t\tregulator-max-microvolt = <3200000>;
\t\tvin-supply = <0x71c>;
\t\tgpio = <0x93 125 0>;
\t\tenable-active-high;
\t\tphandle = <0x7e2>;
\t};

\tcam-vana-main-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vana_main";
\t\tregulator-min-microvolt = <1860000>;
\t\tregulator-max-microvolt = <1860000>;
\t\tvin-supply = <0x71a>;
\t\tgpio = <0x93 196 0>;
\t\tenable-active-high;
\t\tphandle = <0x7e5>;
\t};

\tcam-vana1-main-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vana1_main";
\t\tregulator-min-microvolt = <2800000>;
\t\tregulator-max-microvolt = <2800000>;
\t\tvin-supply = <0x71c>;
\t\tgpio = <0x93 105 0>;
\t\tenable-active-high;
\t\tphandle = <0x7e6>;
\t};

\tcam-vdig-main-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vdig_main";
\t\tregulator-min-microvolt = <1100000>;
\t\tregulator-max-microvolt = <1100000>;
\t\tvin-supply = <0x71c>;
\t\tgpio = <0x93 34 0>;
\t\tenable-active-high;
\t\tphandle = <0x7e7>;
\t};

\tcam-vana-tele-regulator {
\t\tcompatible = "regulator-fixed";
\t\tregulator-name = "cam_vana_tele";
\t\tregulator-min-microvolt = <2800000>;
\t\tregulator-max-microvolt = <2800000>;
\t\tvin-supply = <0x71c>;
\t\tgpio = <0x93 93 0>;
\t\tenable-active-high;
\t\tphandle = <0x7ec>;
\t};

\tfingerprint {
\t\tcompatible = "goodix,gf3626";
\t\tinterrupt-parent = <0x93>;
\t\tinterrupts = <38 1>;
\t\treset-gpios = <0x93 28 1>;
\t\tvdd-supply = <0x7d4>;
\t\tfirmware-name = "goodixfp";
\t\tpinctrl-names = "default";
\t\tpinctrl-0 = <0x7d5>;
\t};

\twcn6855-pmu {
\t\tcompatible = "qcom,wcn6855-pmu";
\t\tpinctrl-names = "default";
\t\tpinctrl-0 = <0x77e 0x77f>;
\t\twlan-enable-gpios = <0x93 64 0>;
\t\tbt-enable-gpios = <0x93 65 0>;
\t\tswctrl-gpios = <0x93 153 0>;
\t\tvddio-supply = <0x70a>;
\t\tvddaon-supply = <0x770>;
\t\tvddpmu-supply = <0x70b>;
\t\tvddpmumx-supply = <0x770>;
\t\tvddpmucx-supply = <0x70b>;
\t\tvddrfa0p95-supply = <0x70b>;
\t\tvddrfa1p3-supply = <0x70c>;
\t\tvddrfa1p9-supply = <0x71a>;
\t\tvddpcie1p3-supply = <0x70c>;
\t\tvddpcie1p9-supply = <0x71a>;
\t\tphandle = <0x772>;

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

\topp-table-qup100mhz {
\t\tcompatible = "operating-points-v2";
\t\tphandle = <0x785>;

\t\topp-50000000 {
\t\t\topp-hz = /bits/ 64 <50000000>;
\t\t\trequired-opps = <0x704>;
\t\t};

\t\topp-75000000 {
\t\t\topp-hz = /bits/ 64 <75000000>;
\t\t\trequired-opps = <0x705>;
\t\t};

\t\topp-100000000 {
\t\t\topp-hz = /bits/ 64 <100000000>;
\t\t\trequired-opps = <0x706>;
\t\t};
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
\t\t\t\t\t\tphandle = <0x704>;
\t\t\t\t\t};

\t\t\t\t\topp5 {
\t\t\t\t\t\topp-level = <192>;
\t\t\t\t\t\tphandle = <0x705>;
\t\t\t\t\t};

\t\t\t\t\topp6 {
\t\t\t\t\t\topp-level = <256>;
\t\t\t\t\t\tphandle = <0x706>;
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
\t\t\t\t\tregulator-min-microvolt = <952000>;
\t\t\t\t\tregulator-max-microvolt = <1000000>;
\t\t\t\t\tphandle = <0x70b>;
\t\t\t\t};

\t\t\t\tsmps12 {
\t\t\t\t\tregulator-name = "vreg_s12b_1p25";
\t\t\t\t\tregulator-min-microvolt = <1352000>;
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
\t\t\t\t\tregulator-min-microvolt = <1880000>;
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

\t\t\t\tldo3 {
\t\t\t\t\tregulator-name = "vreg_l3c_3p0";
\t\t\t\t\tregulator-min-microvolt = <3008000>;
\t\t\t\t\tregulator-max-microvolt = <3008000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x750>;
\t\t\t\t};

\t\t\t\tldo7 {
\t\t\t\t\tregulator-name = "vreg_l7c_3p0";
\t\t\t\t\tregulator-min-microvolt = <3008000>;
\t\t\t\t\tregulator-max-microvolt = <3008000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x7d6>;
\t\t\t\t};

\t\t\t\tldo8 {
\t\t\t\t\tregulator-name = "vreg_l8c_1p8";
\t\t\t\t\tregulator-min-microvolt = <1800000>;
\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tregulator-boot-on;
\t\t\t\t\tregulator-always-on;
\t\t\t\t};

\t\t\t\tldo9 {
\t\t\t\t\tregulator-name = "vreg_l9c_2p96";
\t\t\t\t\tregulator-min-microvolt = <2800000>;
\t\t\t\t\tregulator-max-microvolt = <3008000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x7e1>;
\t\t\t\t};

\t\t\t\tldo11 {
\t\t\t\t\tregulator-name = "vreg_l11c_2p96";
\t\t\t\t\tregulator-min-microvolt = <3000000>;
\t\t\t\t\tregulator-max-microvolt = <3008000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x7d4>;
\t\t\t\t};

\t\t\t\tldo12 {
\t\t\t\t\tregulator-name = "vreg_l12c_1p8";
\t\t\t\t\tregulator-min-microvolt = <1800000>;
\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tphandle = <0x74a>;
\t\t\t\t};

\t\t\t\tldo13 {
\t\t\t\t\tregulator-name = "vreg_l13c_3p0";
\t\t\t\t\tregulator-min-microvolt = <3008000>;
\t\t\t\t\tregulator-max-microvolt = <3008000>;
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
\t\t\t\t\tregulator-min-microvolt = <952000>;
\t\t\t\t\tregulator-max-microvolt = <976000>;
\t\t\t\t\tphandle = <0x770>;
\t\t\t\t};

\t\t\t\tldo7 {
\t\t\t\t\tregulator-name = "vreg_l7e_2p8";
\t\t\t\t\tregulator-min-microvolt = <2800000>;
\t\t\t\t\tregulator-max-microvolt = <2800000>;
\t\t\t\t\tregulator-initial-mode = <3>;
\t\t\t\t\tregulator-boot-on;
\t\t\t\t\tregulator-always-on;
\t\t\t\t\tphandle = <0x771>;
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
        "/soc/qcom,kgsl-iommu@3da0000",
        "/soc/qcom,gmu@3d69000",
        "/soc/qcom,mdss_mdp@ae00000",
        "/soc/qcom,mdss_dsi_ctrl0@ae94000",
        "/soc/qcom,mdss_dsi_ctrl1@ae96000",
        "/soc/qcom,mdss_dsi_phy0@ae94900",
        "/soc/qcom,mdss_dsi_phy1@ae96900",
        "/soc/qcom,gpi-dma@900000",
        "/soc/qcom,qupv3_0_geni_se@9c0000",
        "/soc/qcom,qup_uart@988000",
        "/soc/i2c@988000",
        "/soc/i2c@990000",
        "/soc/qcom,pcie@1c00000",
        "/soc/qcom,cnss-qca6490@b0000000",
        "/soc/bt_qca6490",
        "/soc/qcom,qupv3_2_geni_se@8c0000",
        "/soc/i2c@884000",
        "/soc/i2c@88c000",
        "/soc/qcom,qup_uart@890000",
        "/soc/i2c@894000",
        "/soc/qcom,lpass@17300000",
        "/soc/qcom,mss@8a800000",
        "/soc/qcom,ipa@1e00000",
        "/soc/qcom,ssc@5c00000",
        "/soc/qcom,qupv3_1_geni_se@ac0000",
        "/soc/spi@a94000",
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

    # Disable stock i2c@a94000 and stock cci0/cci1 without dropping their child
    # nodes (fsa4480@42, qcom,i2c_*_mode) referenced by dtbo_b overlays, and strip
    # compatible from stock cci0/cci1 so i2c-qcom-cci binds only to cci-ml@*.
    for p in ("/soc/i2c@a94000", "/soc/qcom,cci0", "/soc/qcom,cci1"):
        dts = replace_node_body(
            dts,
            p,
            lambda b: del_prop(set_prop(b, "status", '\t\t\tstatus = "disabled";'), "compatible"),
        )

    # Disable unused stock dp_display@ae90000 (replaced by mainline
    # displayport-controller@ae90000 inside display-subsystem-ml@ae00000) while
    # keeping its node path and phandle 0x2a8 intact for /__symbols__ and dtbo_b.
    try:
        dts = replace_node(
            dts,
            "/soc/qcom,dp_display@ae90000",
            '\t\tqcom,dp_display@ae90000 {\n'
            '\t\t\tstatus = "disabled";\n'
            '\t\t\tphandle = <0x2a8>;\n'
            '\t\t};',
        )
    except KeyError:
        pass

    # Disable display RSC (not used by mainline boot; avoids spurious bcm_voter)
    dts = replace_node_body(
        dts,
        "/soc/rsc@af20000",
        lambda b: set_prop(b, "status", '\t\t\tstatus = "disabled";'),
    )

    # Disable downstream ADSP PMIC log node (duplicates compatible="qcom,pmic-glink"
    # with /soc/qcom,pmic_glink and causes duplicate pmic_glink.ucsi.0 sysfs warn).
    dts = replace_node_body(
        dts,
        "/soc/qcom,pmic_glink_log",
        lambda b: set_prop(b, "status", '\t\t\tstatus = "disabled";'),
    )

    # Disable genuinely unused stock CoreSight replicator/sink graph (#60):
    # CONFIG_CORESIGHT is disabled and upstream sm8350.dtsi defines no CoreSight
    # nodes, while replicator@6046000 and replicator@6b06000 lack
    # arm,primecell-periphid and defer forever in amba_read_periphid() waiting
    # on the unbacked stock qcom,aopclk node (clocks = <0x2f 0>). Preserve
    # endpoint phandles so remaining CoreSight nodes have no dangling references.
    for cs_path in (
        "/soc/replicator@6046000",
        "/soc/replicator@6b06000",
        "/soc/tmc@6048000",
        "/soc/tmc@6b05000",
        "/soc/dummy_sink",
    ):
        try:
            dts = replace_node_body(
                dts,
                cs_path,
                lambda b: set_prop(b, "status", '\t\t\tstatus = "disabled";'),
            )
        except KeyError:
            pass

    # Replace downstream /soc/qcom,pmic_glink with mainline SM8350 pmic-glink +
    # usb-c-connector wired to usb@a600000 (role-switch) and phy-ml@88e8000
    # (orientation-switch). Keep legacy child phandles (0xf3/0xf6/0x2a6) under a
    # disabled sibling and repoint /__symbols__ so ABL dtbo_b overlays do not
    # pollute the mainline pmic-glink node.
    pmic_glink_ml = """\t\tqcom,pmic_glink {
\t\t\tcompatible = "qcom,sm8350-pmic-glink", "qcom,pmic-glink";
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <0>;
\t\t\torientation-gpios = <0x93 81 0>;
\t\t\totg-en-gpios = <0x93 8 0>;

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
\t\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\t\tendpoint@0 {
\t\t\t\t\t\t\treg = <0>;
\t\t\t\t\t\t\tremote-endpoint = <0x7f0>;
\t\t\t\t\t\t\tphandle = <0x7f1>;
\t\t\t\t\t\t};

\t\t\t\t\t\tendpoint@1 {
\t\t\t\t\t\t\treg = <1>;
\t\t\t\t\t\t\tremote-endpoint = <0x7f2>;
\t\t\t\t\t\t\tphandle = <0x7f3>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tqcom,pmic_glink_legacy_stubs {
\t\t\tstatus = "disabled";

\t\t\tqcom,battery_charger {
\t\t\t\tstatus = "disabled";
\t\t\t\tphandle = <0xf3>;
\t\t\t};

\t\t\tqcom,ucsi {
\t\t\t\tstatus = "disabled";

\t\t\t\tport {
\t\t\t\t\tendpoint {
\t\t\t\t\t\tphandle = <0xf6>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};

\t\t\tqcom,altmode {
\t\t\t\tstatus = "disabled";
\t\t\t\t#altmode-cells = <0x01>;
\t\t\t\tphandle = <0x2a6>;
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
            .replace(
                '"/soc/qcom,kgsl-3d0@3d00000"',
                '"/soc/gpu@3d00000"',
            )
            .replace(
                '"/soc/kgsl-smmu@3da0000"',
                '"/soc/iommu@3da0000"',
            )
        )

    dts = replace_node_body(dts, "/__symbols__", _pmic_glink_syms)

    # Adreno 660 GPU, GMU, and Adreno SMMU (issue #25)
    adreno_smmu_ml = """\t\tiommu@3da0000 {
\t\t\tcompatible = "qcom,sm8350-smmu-500", "qcom,adreno-smmu", "qcom,smmu-500", "arm,mmu-500";
\t\t\treg = <0x3da0000 0x20000>;
\t\t\t#iommu-cells = <2>;
\t\t\t#global-interrupts = <2>;
\t\t\tinterrupts = <0 672 4 0 673 4 0 678 4 0 679 4 0 680 4 0 681 4 0 682 4 0 683 4 0 684 4 0 685 4 0 686 4 0 687 4>;
\t\t\tclocks = <0x31 42 0x31 43 0x35 0 0x35 16 0x35 4 0x35 20 0x35 18>;
\t\t\tclock-names = "bus", "iface", "ahb", "hlos1_vote_gpu_smmu", "cx_gmu", "hub_cx_int", "hub_aon";
\t\t\tpower-domains = <0x35 0>;
\t\t\tdma-coherent;
\t\t\tphandle = <0xf0>;
\t\t};"""
    dts = replace_node(dts, "/soc/kgsl-smmu@3da0000", adreno_smmu_ml)

    gpu_ml = """\t\tgmu@3d6a000 {
\t\t\tcompatible = "qcom,adreno-gmu-660.1", "qcom,adreno-gmu";
\t\t\treg = <0x3d6a000 0x34000 0x3de0000 0x10000 0xb290000 0x10000>;
\t\t\treg-names = "gmu", "rscc", "gmu_pdc";
\t\t\tinterrupts = <0 304 4 0 305 4>;
\t\t\tinterrupt-names = "hfi", "gmu";
\t\t\tclocks = <0x35 4 0x35 10 0x31 25 0x31 42 0x35 0 0x35 20 0x35 16>;
\t\t\tclock-names = "gmu", "cxo", "axi", "memnoc", "ahb", "hub", "smmu_vote";
\t\t\tpower-domains = <0x35 0 0x35 1>;
\t\t\tpower-domain-names = "cx", "gx";
\t\t\tiommus = <0xf0 5 0x400>;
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
\t\t\tiommus = <0xf0 0 0x400 0xf0 1 0x400>;
\t\t\toperating-points-v2 = <0x7b2>;
\t\t\tqcom,gmu = <0x7b0>;
\t\t\t#cooling-cells = <2>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x74>;

\t\t\tzap-shader {
\t\t\t\tmemory-region = <0x29f>;
\t\t\t\tfirmware-name = "qcom/sm8350/a660_zap.mdt";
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

    # Convert /soc/qcom,qmp-aop@c300000 (phandle 0x02) to mainline qcom,sm8350-aoss-qmp
    # so ADSP remoteproc (qcom_q6v5_pas) can signal load-state via AOSS QMP.
    def _aoss_qmp(blk: str) -> str:
        blk = set_prop(blk, "compatible", '\t\t\tcompatible = "qcom,sm8350-aoss-qmp", "qcom,aoss-qmp";')
        blk = set_prop(blk, "#clock-cells", "\t\t\t#clock-cells = <0>;")
        for p in ("mbox-names", "reg-names", "label", "qcom,early-boot", "priority", "mbox-desc-offset", "#mbox-cells"):
            blk = del_prop(blk, p)
        return blk

    dts = replace_node_body(dts, "/soc/qcom,qmp-aop@c300000", _aoss_qmp)

    # Drop stale mboxes/mbox-names on the 9 stock downstream QMP-mailbox
    # consumer nodes (#77). None of them have a bound mainline driver or
    # request a mailbox channel, whereas qcom_aoss_qmp exposes qcom,qmp and
    # #clock-cells = <0> without #mbox-cells, causing fw_devlink's
    # parse_mboxes() to log "could not get #mbox-cells for /soc/qcom,qmp-aop@c300000".
    # Preserve the nodes and their phandles (e.g. 0x2f, 0xb3, 0xb4, 0x519).
    for qmp_consumer in (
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
        try:
            dts = replace_node_body(
                dts,
                qmp_consumer,
                lambda b: del_prop(del_prop(b, "mboxes"), "mbox-names"),
            )
        except KeyError:
            pass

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
\t\t\tqcom,hs-disconnect-bp = <1743>;
\t\t\tqcom,squelch-detector-bp = <(-2090)>;
\t\t\tqcom,hs-amplitude-bp = <2670>;
\t\t\tqcom,hs-rise-fall-time-bp = <(-4100)>;
\t\t\tqcom,hs-crossover-voltage-microvolt = <(-31000)>;
\t\t\tqcom,hs-output-impedance-micro-ohms = <2600000>;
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
\t\t\tmode-switch;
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

\t\t\t\tport@2 {
\t\t\t\t\treg = <2>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tremote-endpoint = <0x7f6>;
\t\t\t\t\t\tphandle = <0x7f7>;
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
    mdss_ml_nodes = """\t\tdisplay-subsystem-ml@ae00000 {
\t\t\tcompatible = "qcom,sm8350-mdss";
\t\t\treg = <0xae00000 0x1000>;
\t\t\treg-names = "mdss";
\t\t\tinterconnects = <0xc7 7 0 0x8d 1 0>,
\t\t\t\t\t<0xc7 8 0 0x8d 1 0>,
\t\t\t\t\t<0x91 2 2 0x92 16 2>;
\t\t\tinterconnect-names = "mdp0-mem", "mdp1-mem", "cpu-cfg";
\t\t\tpower-domains = <0x33 0>;
\t\t\tresets = <0x33 0>;
\t\t\tclocks = <0x33 0 0x31 27 0x31 28 0x33 32>;
\t\t\tclock-names = "iface", "bus", "nrt_bus", "core";
\t\t\tinterrupts = <0 83 4>;
\t\t\tinterrupt-controller;
\t\t\t#interrupt-cells = <1>;
\t\t\tiommus = <0x29 0x820 0x402>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x740>;

\t\t\tdisplay-controller@ae01000 {
\t\t\t\tcompatible = "qcom,sm8350-dpu";
\t\t\t\treg = <0xae01000 0x8f000 0xaeb0000 0x3000>;
\t\t\t\treg-names = "mdp", "vbif";
\t\t\t\tclocks = <0x31 27 0x31 28 0x33 0 0x33 34 0x33 32 0x33 44>;
\t\t\t\tclock-names = "bus", "nrt_bus", "iface", "lut", "core", "vsync";
\t\t\t\tassigned-clocks = <0x33 44>;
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

\t\t\t\t\tport@2 {
\t\t\t\t\t\treg = <2>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x7f5>;
\t\t\t\t\t\t\tphandle = <0x7f4>;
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

\t\t\tdisplayport-controller@ae90000 {
\t\t\t\tcompatible = "qcom,sm8350-dp";
\t\t\t\treg = <0xae90000 0x200 0xae90200 0x200 0xae90400 0x600 0xae91000 0x400 0xae91400 0x400>;
\t\t\t\tinterrupt-parent = <0x740>;
\t\t\t\tinterrupts = <12>;
\t\t\t\tclocks = <0x33 0 0x33 12 0x33 18 0x33 21 0x33 26 0x33 22>;
\t\t\t\tclock-names = "core_iface", "core_aux", "ctrl_link", "ctrl_link_iface", "stream_pixel", "stream_1_pixel";
\t\t\t\tassigned-clocks = <0x33 19 0x33 27 0x33 23>;
\t\t\t\tassigned-clock-parents = <0x721 1 0x721 2 0x721 2>;
\t\t\t\tphys = <0x721 1>;
\t\t\t\tphy-names = "dp";
\t\t\t\t#sound-dai-cells = <0>;
\t\t\t\toperating-points-v2 = <0x7f8>;
\t\t\t\tpower-domains = <0x702 6>;
\t\t\t\tstatus = "okay";

\t\t\t\tports {
\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\tport@0 {
\t\t\t\t\t\treg = <0>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x7f4>;
\t\t\t\t\t\t\tphandle = <0x7f5>;
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tport@1 {
\t\t\t\t\t\treg = <1>;

\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x7f7>;
\t\t\t\t\t\t\tdata-lanes = <0 1 2 3>;
\t\t\t\t\t\t\tphandle = <0x7f6>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\topp-table {
\t\t\t\t\tcompatible = "operating-points-v2";
\t\t\t\t\tphandle = <0x7f8>;

\t\t\t\t\topp-162000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <162000000>;
\t\t\t\t\t\trequired-opps = <0x704>;
\t\t\t\t\t};

\t\t\t\t\topp-270000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <270000000>;
\t\t\t\t\t\trequired-opps = <0x704>;
\t\t\t\t\t};

\t\t\t\t\topp-540000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <540000000>;
\t\t\t\t\t\trequired-opps = <0x705>;
\t\t\t\t\t};

\t\t\t\t\topp-810000000 {
\t\t\t\t\t\topp-hz = /bits/ 64 <810000000>;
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
\t\t\t\tclocks = <0x33 2 0x33 5 0x33 36 0x33 28 0x33 0 0x31 27>;
\t\t\t\tclock-names = "byte", "byte_intf", "pixel", "core", "iface", "bus";
\t\t\t\tassigned-clocks = <0x33 3 0x33 37>;
\t\t\t\tassigned-clock-parents = <0x742 0 0x742 1>;
\t\t\t\toperating-points-v2 = <0x747>;
\t\t\t\tpower-domains = <0x702 6>;
\t\t\t\trefgen-supply = <0xe2>;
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
\t\t\t\t\tcompatible = "samsung,s6e3hc3-amb670yf01";
\t\t\t\t\treg = <0>;
\t\t\t\t\tvddio-supply = <0x74a>;
\t\t\t\t\tvci-supply = <0x74b>;
\t\t\t\t\textvdd-supply = <0x74d>;
\t\t\t\t\tavdd-supply = <0x74c>;
\t\t\t\t\treset-gpios = <0x93 24 1>;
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
\t\t\t\tclocks = <0x33 0 0x701 0>;
\t\t\t\tclock-names = "iface", "ref";
\t\t\t\tvdds-supply = <0x715>;
\t\t\t\tstatus = "okay";
\t\t\t\tphandle = <0x742>;
\t\t\t};
\t\t};

"""
    qup0_ml_nodes = """\t\tdma-controller-ml@900000 {
\t\t\tcompatible = "qcom,sm8350-gpi-dma", "qcom,sm6350-gpi-dma";
\t\t\t#dma-cells = <3>;
\t\t\treg = <0x900000 0x60000>;
\t\t\tinterrupts = <0 244 4 0 245 4 0 246 4 0 247 4 0 248 4 0 249 4 0 250 4 0 251 4 0 252 4 0 253 4 0 254 4 0 255 4>;
\t\t\tdma-channels = <12>;
\t\t\tdma-channel-mask = <0x7e>;
\t\t\tiommus = <0x29 0x5b6 0>;
\t\t\tstatus = "okay";
\t\t\tphandle = <0x755>;
\t\t};

\t\tgeniqup-ml@9c0000 {
\t\t\tcompatible = "qcom,geni-se-qup";
\t\t\treg = <0x9c0000 0x6000>;
\t\t\tclock-names = "m-ahb", "s-ahb";
\t\t\tclocks = <0x31 121 0x31 122>;
\t\t\tiommus = <0x29 0x5a3 0>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;
\t\t\tstatus = "okay";

\t\t\ti2c-ml@988000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0x988000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x31 81>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x756>;
\t\t\t\tinterrupts = <0 603 4>;
\t\t\t\tdmas = <0x755 0 2 3 0x755 1 2 3>;
\t\t\t\tdma-names = "tx", "rx";
\t\t\t\tclock-frequency = <100000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\tfuel-gauge@55 {
\t\t\t\t\tcompatible = "ti,bq28z610";
\t\t\t\t\treg = <0x55>;
\t\t\t\t};
\t\t\t};

\t\t\ti2c-ml@990000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0x990000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x31 85>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x752>;
\t\t\t\tinterrupts = <0 605 4>;
\t\t\t\tdmas = <0x755 0 4 3 0x755 1 4 3>;
\t\t\t\tdma-names = "tx", "rx";
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\ttouchscreen@4b {
\t\t\t\t\tcompatible = "syna,s3908";
\t\t\t\t\treg = <0x4b>;
\t\t\t\t\tinterrupt-parent = <0x93>;
\t\t\t\t\tinterrupts = <23 0x08>;
\t\t\t\t\treset-gpios = <0x93 22 1>;
\t\t\t\t\tenable-gpios = <0x93 31 0>;
\t\t\t\t\tvdd-supply = <0x750>;
\t\t\t\t\tvcc-supply = <0x751>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x753 0x754>;
\t\t\t\t};
\t\t\t};
\t\t};

"""
    dts = insert_before_node(dts, "/soc/qcom,qupv3_0_geni_se@9c0000", qup0_ml_nodes)

    camera_ml_nodes = """\t\tgeniqup-ml@ac0000 {
\t\t\tcompatible = "qcom,geni-se-qup";
\t\t\treg = <0xac0000 0x6000>;
\t\t\tclock-names = "m-ahb", "s-ahb";
\t\t\tclocks = <0x31 123 0x31 124>;
\t\t\tiommus = <0x29 0x43 0>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;
\t\t\tstatus = "okay";

\t\t\ti2c-ml@a94000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0xa94000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x31 105>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x7c0>;
\t\t\t\tinterrupts = <0 358 4>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\ttypec-mux@42 {
\t\t\t\t\tcompatible = "fcs,fsa4480";
\t\t\t\t\treg = <0x42>;
\t\t\t\t\tvcc-supply = <0x71c>;
\t\t\t\t\tmode-switch;
\t\t\t\t\torientation-switch;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tremote-endpoint = <0x7f1>;
\t\t\t\t\t\t\tphandle = <0x7f0>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tpmic@8 {
\t\t\t\t\tcompatible = "qcom,pm8008";
\t\t\t\t\treg = <0x08>;
\t\t\t\t\treset-gpios = <0x93 33 1>;
\t\t\t\t\tvdd-l1-l2-supply = <0x70c>;
\t\t\t\t\tvdd-l3-l4-supply = <0x71c>;
\t\t\t\t\tvdd-l5-supply = <0x71a>;
\t\t\t\t\tvdd-l6-supply = <0x71c>;
\t\t\t\t\tvdd-l7-supply = <0x71c>;

\t\t\t\t\tregulators {
\t\t\t\t\t\tldo1 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l1";
\t\t\t\t\t\t\tregulator-min-microvolt = <1200000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1200000>;
\t\t\t\t\t\t\tphandle = <0x7c9>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo2 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l2";
\t\t\t\t\t\t\tregulator-min-microvolt = <944000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1152000>;
\t\t\t\t\t\t\tphandle = <0x7ca>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo3 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l3";
\t\t\t\t\t\t\tregulator-min-microvolt = <2696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <3000000>;
\t\t\t\t\t\t\tphandle = <0x7cb>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo4 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l4";
\t\t\t\t\t\t\tregulator-min-microvolt = <2696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <2904000>;
\t\t\t\t\t\t\tphandle = <0x7cc>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo5 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l5";
\t\t\t\t\t\t\tregulator-min-microvolt = <1700000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <1800000>;
\t\t\t\t\t\t\tphandle = <0x7cd>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo6 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l6";
\t\t\t\t\t\t\tregulator-min-microvolt = <2696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <2904000>;
\t\t\t\t\t\t\tphandle = <0x7ce>;
\t\t\t\t\t\t};

\t\t\t\t\t\tldo7 {
\t\t\t\t\t\t\tregulator-name = "pm8008i_l7";
\t\t\t\t\t\t\tregulator-min-microvolt = <2696000>;
\t\t\t\t\t\t\tregulator-max-microvolt = <3000000>;
\t\t\t\t\t\t\tphandle = <0x7cf>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tcci-ml@ac4f000 {
\t\t\tcompatible = "qcom,sm8350-cci", "qcom,msm8996-cci";
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <0>;
\t\t\treg = <0xac4f000 0x1000>;
\t\t\tinterrupts = <0 460 1>;
\t\t\tclocks = <0x34 12 0x34 13 0x34 8>;
\t\t\tclock-names = "camss_top_ahb", "cci_ahb", "cci";
\t\t\tpower-domains = <0x34 6>;
\t\t\tpinctrl-names = "default", "sleep";
\t\t\tpinctrl-0 = <0x7c1>;
\t\t\tpinctrl-1 = <0x7c2>;
\t\t\tstatus = "okay";

\t\t\ti2c-bus@0 {
\t\t\t\treg = <0>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tcamera@1a {
\t\t\t\t\tcompatible = "sony,imx789";
\t\t\t\t\treg = <0x1a>;
\t\t\t\t\tclocks = <0x34 78>;
\t\t\t\t\tassigned-clocks = <0x34 78>;
\t\t\t\t\tassigned-clock-rates = <19200000>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7e4>;
\t\t\t\t\treset-gpios = <0x93 16 1>;
\t\t\t\t\tvio-supply = <0x7cd>;
\t\t\t\t\tvana-supply = <0x7e5>;
\t\t\t\t\tvana1-supply = <0x7e6>;
\t\t\t\t\tvdig-supply = <0x7e7>;
\t\t\t\t\tlens-focus = <0x7e8>;
\t\t\t\t\torientation = <1>;
\t\t\t\t\trotation = <90>;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tbus-type = <1>;
\t\t\t\t\t\t\tdata-lanes = <0 1 2>;
\t\t\t\t\t\t\tlink-frequencies = /bits/ 64 <480000000 1092000000>;
\t\t\t\t\t\t\tremote-endpoint = <0x7ea>;
\t\t\t\t\t\t\tphandle = <0x7e9>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tcamera-lens@c {
\t\t\t\t\tcompatible = "asahi-kasei,ak7377";
\t\t\t\t\treg = <0x0c>;
\t\t\t\t\tvdd-supply = <0x7e1>;
\t\t\t\t\tvio-supply = <0x7cd>;
\t\t\t\t\tphandle = <0x7e8>;
\t\t\t\t};
\t\t\t};

\t\t\ti2c-bus@1 {
\t\t\t\treg = <1>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tcamera@37 {
\t\t\t\t\tcompatible = "galaxycore,gc02m1b";
\t\t\t\t\treg = <0x37>;
\t\t\t\t\tclocks = <0x34 86>;
\t\t\t\t\tassigned-clocks = <0x34 86>;
\t\t\t\t\tassigned-clock-rates = <19200000>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7c6>;
\t\t\t\t\treset-gpios = <0x93 117 1>;
\t\t\t\t\tdovdd-supply = <0x7cd>;
\t\t\t\t\tavdd-supply = <0x7c8>;
\t\t\t\t\torientation = <1>;
\t\t\t\t\trotation = <90>;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tdata-lanes = <1>;
\t\t\t\t\t\t\tlink-frequencies = /bits/ 64 <336000000>;
\t\t\t\t\t\t\tremote-endpoint = <0x7d2>;
\t\t\t\t\t\t\tphandle = <0x7d0>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tcamera@1a {
\t\t\t\t\tcompatible = "sony,imx766";
\t\t\t\t\treg = <0x1a>;
\t\t\t\t\tclocks = <0x34 80>;
\t\t\t\t\tassigned-clocks = <0x34 80>;
\t\t\t\t\tassigned-clock-rates = <19200000>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7dc>;
\t\t\t\t\treset-gpios = <0x93 106 1>;
\t\t\t\t\tvio-supply = <0x7cd>;
\t\t\t\t\tvana-supply = <0x7dd>;
\t\t\t\t\tvana1-supply = <0x7cf>;
\t\t\t\t\tvdig-supply = <0x7de>;
\t\t\t\t\tlens-focus = <0x7e3>;
\t\t\t\t\torientation = <1>;
\t\t\t\t\trotation = <90>;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tbus-type = <1>;
\t\t\t\t\t\t\tdata-lanes = <0 1 2>;
\t\t\t\t\t\t\tlink-frequencies = /bits/ 64 <537600000>;
\t\t\t\t\t\t\tremote-endpoint = <0x7e0>;
\t\t\t\t\t\t\tphandle = <0x7df>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tcamera-lens@72 {
\t\t\t\t\tcompatible = "onnn,lc898229";
\t\t\t\t\treg = <0x72>;
\t\t\t\t\tvdd-supply = <0x7e2>;
\t\t\t\t\tvio-supply = <0x7cd>;
\t\t\t\t\tphandle = <0x7e3>;
\t\t\t\t};
\t\t\t};
\t\t};

\t\tcci-ml@ac50000 {
\t\t\tcompatible = "qcom,sm8350-cci", "qcom,msm8996-cci";
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <0>;
\t\t\treg = <0xac50000 0x1000>;
\t\t\tinterrupts = <0 271 1>;
\t\t\tclocks = <0x34 12 0x34 13 0x34 10>;
\t\t\tclock-names = "camss_top_ahb", "cci_ahb", "cci";
\t\t\tpower-domains = <0x34 6>;
\t\t\tpinctrl-names = "default", "sleep";
\t\t\tpinctrl-0 = <0x7c3>;
\t\t\tpinctrl-1 = <0x7c4>;
\t\t\tstatus = "okay";

\t\t\ti2c-bus@0 {
\t\t\t\treg = <0>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tcamera@36 {
\t\t\t\t\tcompatible = "ovti,ov08a10";
\t\t\t\t\treg = <0x36>;
\t\t\t\t\tclocks = <0x34 82>;
\t\t\t\t\tassigned-clocks = <0x34 82>;
\t\t\t\t\tassigned-clock-rates = <19200000>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7eb>;
\t\t\t\t\treset-gpios = <0x93 17 1>;
\t\t\t\t\tdovdd-supply = <0x7cd>;
\t\t\t\t\tavdd-supply = <0x7ec>;
\t\t\t\t\tdvdd-supply = <0x7c9>;
\t\t\t\t\tlens-focus = <0x7ed>;
\t\t\t\t\torientation = <1>;
\t\t\t\t\trotation = <270>;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tbus-type = <4>;
\t\t\t\t\t\t\tdata-lanes = <1 2>;
\t\t\t\t\t\t\tlink-frequencies = /bits/ 64 <800000000>;
\t\t\t\t\t\t\tremote-endpoint = <0x7ef>;
\t\t\t\t\t\t\tphandle = <0x7ee>;
\t\t\t\t\t\t};
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tcamera-lens@f {
\t\t\t\t\tcompatible = "asahi-kasei,ak7377";
\t\t\t\t\treg = <0x0f>;
\t\t\t\t\tvdd-supply = <0x7cc>;
\t\t\t\t\tvio-supply = <0x7cd>;
\t\t\t\t\tphandle = <0x7ed>;
\t\t\t\t};
\t\t\t};

\t\t\ti2c-bus@1 {
\t\t\t\treg = <1>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tcamera@10 {
\t\t\t\t\tcompatible = "sony,imx471";
\t\t\t\t\treg = <0x10>;
\t\t\t\t\tclocks = <0x34 84>;
\t\t\t\t\tassigned-clocks = <0x34 84>;
\t\t\t\t\tassigned-clock-rates = <19200000>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7c5>;
\t\t\t\t\treset-gpios = <0x93 115 1>;
\t\t\t\t\tvana-supply = <0x7c7>;
\t\t\t\t\tvdig-supply = <0x7ca>;
\t\t\t\t\tvio-supply = <0x7cd>;
\t\t\t\t\torientation = <0>;
\t\t\t\t\trotation = <270>;

\t\t\t\t\tport {
\t\t\t\t\t\tendpoint {
\t\t\t\t\t\t\tdata-lanes = <1 2 3 4>;
\t\t\t\t\t\t\tlink-frequencies = /bits/ 64 <200000000>;
\t\t\t\t\t\t\tremote-endpoint = <0x7d3>;
\t\t\t\t\t\t\tphandle = <0x7d1>;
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
\t\t\tpower-domains = <0x34 3>, <0x34 4>, <0x34 5>, <0x34 6>;
\t\t\tpower-domain-names = "ife0", "ife1", "ife2", "top";
\t\t\tclocks = <0x31 21>, <0x31 22>,
\t\t\t\t <0x34 5>, <0x34 6>, <0x34 12>, <0x34 13>,
\t\t\t\t <0x34 27>, <0x34 15>, <0x34 28>, <0x34 17>,
\t\t\t\t <0x34 29>, <0x34 19>, <0x34 30>, <0x34 21>,
\t\t\t\t <0x34 31>, <0x34 23>, <0x34 32>, <0x34 25>,
\t\t\t\t <0x34 118>,
\t\t\t\t <0x34 38>, <0x34 40>, <0x34 41>, <0x34 43>, <0x34 44>, <0x34 39>,
\t\t\t\t <0x34 47>, <0x34 49>, <0x34 50>, <0x34 52>, <0x34 53>, <0x34 48>,
\t\t\t\t <0x34 56>, <0x34 58>, <0x34 59>, <0x34 61>, <0x34 62>, <0x34 57>,
\t\t\t\t <0x34 64>, <0x34 65>, <0x34 66>, <0x34 68>, <0x34 69>;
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
\t\t\tiommus = <0x29 0x800 0x440>, <0x29 0x840 0x440>,
\t\t\t\t <0x29 0xc00 0x440>, <0x29 0xc40 0x440>;
\t\t\tinterconnects = <0x91 2 0 0x92 7 0>,
\t\t\t\t\t<0xc7 0 0 0x8d 1 0>,
\t\t\t\t\t<0xc7 2 0 0x8d 1 0>,
\t\t\t\t\t<0xc7 1 0 0x8d 1 0>;
\t\t\tinterconnect-names = "cam_ahb", "cam_hf_0_mnoc", "cam_sf_0_mnoc", "cam_sf_icp_mnoc";
\t\t\tvdda-phy-supply = <0x715>;
\t\t\tvdda-pll-supply = <0x716>;

\t\t\tports {
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;

\t\t\t\tport@0 {
\t\t\t\t\treg = <0>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tbus-type = <4>;
\t\t\t\t\t\tclock-lanes = <7>;
\t\t\t\t\t\tdata-lanes = <0 1>;
\t\t\t\t\t\tremote-endpoint = <0x7ee>;
\t\t\t\t\t\tphandle = <0x7ef>;
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tport@1 {
\t\t\t\t\treg = <1>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tbus-type = <1>;
\t\t\t\t\t\tdata-lanes = <0 1 2>;
\t\t\t\t\t\tremote-endpoint = <0x7e9>;
\t\t\t\t\t\tphandle = <0x7ea>;
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tport@2 {
\t\t\t\t\treg = <2>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tbus-type = <1>;
\t\t\t\t\t\tdata-lanes = <0 1 2>;
\t\t\t\t\t\tremote-endpoint = <0x7df>;
\t\t\t\t\t\tphandle = <0x7e0>;
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tport@3 {
\t\t\t\t\treg = <3>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tclock-lanes = <7>;
\t\t\t\t\t\tdata-lanes = <0>;
\t\t\t\t\t\tremote-endpoint = <0x7d0>;
\t\t\t\t\t\tphandle = <0x7d2>;
\t\t\t\t\t};
\t\t\t\t};

\t\t\t\tport@5 {
\t\t\t\t\treg = <5>;

\t\t\t\t\tendpoint {
\t\t\t\t\t\tclock-lanes = <7>;
\t\t\t\t\t\tdata-lanes = <0 1 2 3>;
\t\t\t\t\t\tremote-endpoint = <0x7d1>;
\t\t\t\t\t\tphandle = <0x7d3>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

"""
    dts = insert_before_node(dts, "/soc/qcom,qupv3_1_geni_se@ac0000", camera_ml_nodes)

    wlan_bt_ml_nodes = """\t\tgeniqup-ml@8c0000 {
\t\t\tcompatible = "qcom,geni-se-qup";
\t\t\treg = <0x8c0000 0x6000>;
\t\t\tclock-names = "m-ahb", "s-ahb";
\t\t\tclocks = <0x31 125 0x31 126>;
\t\t\tiommus = <0x29 0x5e3 0>;
\t\t\t#address-cells = <1>;
\t\t\t#size-cells = <1>;
\t\t\tranges;
\t\t\tstatus = "okay";

\t\t\tserial@890000 {
\t\t\t\tcompatible = "qcom,geni-uart";
\t\t\t\treg = <0x890000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x31 117>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x781>;
\t\t\t\tinterrupts = <0 586 4>;
\t\t\t\tpower-domains = <0x702 0>;
\t\t\t\toperating-points-v2 = <0x785>;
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

\t\t\ti2c@884000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0x884000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x31 111>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x7ab>;
\t\t\t\tinterrupts = <0 583 4>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\tnfc@28 {
\t\t\t\t\tcompatible = "nxp,nxp-nci-i2c";
\t\t\t\t\treg = <0x28>;
\t\t\t\t\tinterrupt-parent = <0x93>;
\t\t\t\t\tinterrupts = <87 1>;
\t\t\t\t\tenable-gpios = <0x93 62 0>;
\t\t\t\t\tfirmware-gpios = <0x93 86 0>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7ae>;
\t\t\t\t};

\t\t\t\thall@19 {
\t\t\t\t\tcompatible = "isentek,ist8801";
\t\t\t\t\treg = <0x19>;
\t\t\t\t\tlabel = "hall-up";
\t\t\t\t\tvdd-supply = <0x7d6>;
\t\t\t\t\tvio-supply = <0x70a>;
\t\t\t\t\tinterrupt-parent = <0x93>;
\t\t\t\t\tinterrupts = <51 2>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7d8>;
\t\t\t\t};

\t\t\t\thall@18 {
\t\t\t\t\tcompatible = "isentek,ist8801";
\t\t\t\t\treg = <0x18>;
\t\t\t\t\tlabel = "hall-down";
\t\t\t\t\tvdd-supply = <0x7d6>;
\t\t\t\t\tvio-supply = <0x70a>;
\t\t\t\t\tinterrupt-parent = <0x93>;
\t\t\t\t\tinterrupts = <50 2>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7d7>;
\t\t\t\t};

\t\t\t\thall@d {
\t\t\t\t\tcompatible = "magnachip,mxm1120";
\t\t\t\t\treg = <0x0d>;
\t\t\t\t\tlabel = "hall-up";
\t\t\t\t\tvdd-supply = <0x7d6>;
\t\t\t\t\tvio-supply = <0x70a>;
\t\t\t\t\tinterrupt-parent = <0x93>;
\t\t\t\t\tinterrupts = <50 2>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7d7>;
\t\t\t\t};

\t\t\t\thall@c {
\t\t\t\t\tcompatible = "magnachip,mxm1120";
\t\t\t\t\treg = <0x0c>;
\t\t\t\t\tlabel = "hall-down";
\t\t\t\t\tvdd-supply = <0x7d6>;
\t\t\t\t\tvio-supply = <0x70a>;
\t\t\t\t\tinterrupt-parent = <0x93>;
\t\t\t\t\tinterrupts = <51 2>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7d8>;
\t\t\t\t};
\t\t\t};

\t\t\ti2c@88c000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0x88c000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x31 115>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x7ac>;
\t\t\t\tinterrupts = <0 585 4>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\thaptics@5a {
\t\t\t\t\tcompatible = "awinic,aw8697";
\t\t\t\t\treg = <0x5a>;
\t\t\t\t\tinterrupts-extended = <0x93 14 2>;
\t\t\t\t\treset-gpios = <0x93 75 0>;
\t\t\t\t\tpinctrl-names = "default";
\t\t\t\t\tpinctrl-0 = <0x7ad>;
\t\t\t\t\tawinic,f0-preset = <1700>;
\t\t\t\t\tawinic,f0-coefficient = <260>;
\t\t\t\t\tawinic,f0-calibration-percent = <7>;
\t\t\t\t\tawinic,drive-level = <105>;
\t\t\t\t\tawinic,f0-detection-play-time = <5>;
\t\t\t\t\tawinic,f0-detection-wait-time = <3>;
\t\t\t\t\tawinic,f0-detection-repeat = <2>;
\t\t\t\t\tawinic,f0-detection-trace = <15>;
\t\t\t\t\tawinic,boost-debug = [30 eb d4];
\t\t\t\t\tawinic,tset = [12];
\t\t\t\t\tawinic,r-spare = [68];
\t\t\t\t\tawinic,bemf-upper-threshold = <4104>;
\t\t\t\t\tawinic,bemf-lower-threshold = <1016>;
\t\t\t\t};
\t\t\t};

\t\t\ti2c@894000 {
\t\t\t\tcompatible = "qcom,geni-i2c";
\t\t\t\treg = <0x894000 0x4000>;
\t\t\t\tclock-names = "se";
\t\t\t\tclocks = <0x31 119>;
\t\t\t\tpinctrl-names = "default";
\t\t\t\tpinctrl-0 = <0x7a0>;
\t\t\t\tinterrupts = <0 587 4>;
\t\t\t\tclock-frequency = <400000>;
\t\t\t\t#address-cells = <1>;
\t\t\t\t#size-cells = <0>;
\t\t\t\tstatus = "okay";

\t\t\t\ttfa9874@34 {
\t\t\t\t\tcompatible = "nxp,tfa9874";
\t\t\t\t\treg = <0x34>;
\t\t\t\t\treset-gpios = <0x93 15 0>;
\t\t\t\t\tvddd-supply = <0x70a>;
\t\t\t\t\tsound-channel = <0>;
\t\t\t\t\tsound-name-prefix = "Top Speaker";
\t\t\t\t\t#sound-dai-cells = <0>;
\t\t\t\t\tphandle = <0x7a1>;
\t\t\t\t};

\t\t\t\ttfa9874@35 {
\t\t\t\t\tcompatible = "nxp,tfa9874";
\t\t\t\t\treg = <0x35>;
\t\t\t\t\treset-gpios = <0x93 42 0>;
\t\t\t\t\tvddd-supply = <0x70a>;
\t\t\t\t\tsound-channel = <1>;
\t\t\t\t\tsound-name-prefix = "Bottom Speaker";
\t\t\t\t\t#sound-dai-cells = <0>;
\t\t\t\t\tphandle = <0x7a2>;
\t\t\t\t};
\t\t\t};
\t\t};

\t\tremoteproc-ml@3000000 {
\t\t\tcompatible = "qcom,sm8350-adsp-pas";
\t\t\treg = <0x3000000 0x10000>;
\t\t\tinterrupts-extended = <0x2a 6 1 0xc0 0 1 0xc0 1 1 0xc0 2 1 0xc0 3 1>;
\t\t\tinterrupt-names = "wdog", "fatal", "ready", "handover", "stop-ack";
\t\t\tclocks = <0x701 0>;
\t\t\tclock-names = "xo";
\t\t\tpower-domains = <0x702 4 0x702 5>;
\t\t\tpower-domain-names = "lcx", "lmx";
\t\t\tmemory-region = <0xbf>;
\t\t\tqcom,qmp = <0x02>;
\t\t\tqcom,smem-states = <0xc1 0>;
\t\t\tqcom,smem-state-names = "stop";
\t\t\tfirmware-name = "qcom/sm8350/adsp.mdt";
\t\t\tstatus = "okay";

\t\t\tglink-edge {
\t\t\t\tinterrupts-extended = <0x2d 3 0 1>;
\t\t\t\tmboxes = <0x2d 3 0>;
\t\t\t\tlabel = "lpass";
\t\t\t\tqcom,remote-pid = <2>;

\t\t\t\tapr {
\t\t\t\t\tcompatible = "qcom,apr-v2";
\t\t\t\t\tqcom,glink-channels = "apr_audio_svc";
\t\t\t\t\tqcom,domain = <4>;
\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t#size-cells = <0>;

\t\t\t\t\tservice@3 {
\t\t\t\t\t\treg = <3>;
\t\t\t\t\t\tcompatible = "qcom,q6core";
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
\t\t\t\t\t\t\tphandle = <0x790>;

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
\t\t\t\t\t\t\tphandle = <0x791>;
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
\t\t\t\t\t\t\tiommus = <0x29 0x1801 0>;
\t\t\t\t\t\t\tphandle = <0x792>;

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
\t\t\t\t\t\t\tphandle = <0x793>;
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tservice@9 {
\t\t\t\t\t\tcompatible = "qcom,q6mvm";
\t\t\t\t\t\treg = <9>;
\t\t\t\t\t\tqcom,protection-domain = "avs/audio", "msm/adsp/audio_pd";

\t\t\t\t\t\tdais {
\t\t\t\t\t\t\tcompatible = "qcom,q6voice-dais";
\t\t\t\t\t\t\t#address-cells = <1>;
\t\t\t\t\t\t\t#size-cells = <0>;
\t\t\t\t\t\t\t#sound-dai-cells = <1>;
\t\t\t\t\t\t\tphandle = <0x7f9>;

\t\t\t\t\t\t\tdai@1 {
\t\t\t\t\t\t\t\treg = <1>;
\t\t\t\t\t\t\t};
\t\t\t\t\t\t};
\t\t\t\t\t};

\t\t\t\t\tservice@a {
\t\t\t\t\t\tcompatible = "qcom,q6cvs";
\t\t\t\t\t\treg = <10>;
\t\t\t\t\t\tqcom,protection-domain = "avs/audio", "msm/adsp/audio_pd";
\t\t\t\t\t};

\t\t\t\t\tservice@b {
\t\t\t\t\t\tcompatible = "qcom,q6cvp";
\t\t\t\t\t\treg = <11>;
\t\t\t\t\t\tqcom,protection-domain = "avs/audio", "msm/adsp/audio_pd";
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
\t\t\t\tphandle = <0x7aa>;
\t\t\t};
\t\t};

\t\tipa-ml@1e40000 {
\t\t\tcompatible = "qcom,sm8350-ipa";
\t\t\tiommus = <0x29 0x5c0 0 0x29 0x5c2 0>;
\t\t\treg = <0x1e40000 0x8000 0x1e50000 0x4b20 0x1e04000 0x23000>;
\t\t\treg-names = "ipa-reg", "ipa-shared", "gsi";
\t\t\tinterrupts-extended = <0x01 0 654 1 0x01 0 432 4 0xcb 0 1 0xcb 1 1>;
\t\t\tinterrupt-names = "ipa", "gsi", "ipa-clock-query", "ipa-setup-ready";
\t\t\tclocks = <0x701 12>;
\t\t\tclock-names = "core";
\t\t\tinterconnects = <0x8c 5 0 0x8d 1 0 0x91 2 0 0x92 20 0>;
\t\t\tinterconnect-names = "memory", "config";
\t\t\tqcom,qmp = <0x02>;
\t\t\tqcom,smem-states = <0xca 0 0xca 1>;
\t\t\tqcom,smem-state-names = "ipa-clock-enabled-valid", "ipa-clock-enabled";
\t\t\tqcom,gsi-loader = "self";
\t\t\tmemory-region = <0x2d3>;
\t\t\tsram = <0x7aa>;
\t\t\tfirmware-name = "qcom/sm8350/ipa_fws.mdt";
\t\t\tstatus = "okay";
\t\t};

\t\tremoteproc-ml@4080000 {
\t\t\tcompatible = "qcom,sm8350-mpss-pas";
\t\t\treg = <0x4080000 0x10000>;
\t\t\tinterrupts-extended = <0x01 0 264 1 0xbb 0 1 0xbb 1 1 0xbb 2 1 0xbb 3 1 0xbb 7 1>;
\t\t\tinterrupt-names = "wdog", "fatal", "ready", "handover", "stop-ack", "shutdown-ack";
\t\t\tclocks = <0x701 0>;
\t\t\tclock-names = "xo";
\t\t\tpower-domains = <0x702 0 0x702 12>;
\t\t\tpower-domain-names = "cx", "mss";
\t\t\tinterconnects = <0x8d 0 0 0x8d 1 0>;
\t\t\tmemory-region = <0xba>;
\t\t\tqcom,qmp = <0x02>;
\t\t\tqcom,smem-states = <0xbc 0>;
\t\t\tqcom,smem-state-names = "stop";
\t\t\tfirmware-name = "qcom/sm8350/modem.mdt";
\t\t\tstatus = "okay";

\t\t\tglink-edge {
\t\t\t\tinterrupts-extended = <0x2d 2 0 1>;
\t\t\t\tmboxes = <0x2d 2 0>;
\t\t\t\tlabel = "modem";
\t\t\t\tqcom,remote-pid = <1>;
\t\t\t};
\t\t};

\t\tremoteproc-ml@5c00000 {
\t\t\tcompatible = "qcom,sm8350-slpi-pas";
\t\t\treg = <0x5c00000 0x4000>;
\t\t\tinterrupts-extended = <0x2a 9 1 0xcf 0 1 0xcf 1 1 0xcf 2 1 0xcf 3 1>;
\t\t\tinterrupt-names = "wdog", "fatal", "ready", "handover", "stop-ack";
\t\t\tclocks = <0x701 0>;
\t\t\tclock-names = "xo";
\t\t\tpower-domains = <0x702 4 0x702 5>;
\t\t\tpower-domain-names = "lcx", "lmx";
\t\t\tmemory-region = <0xce>;
\t\t\tqcom,qmp = <0x02>;
\t\t\tqcom,smem-states = <0xd0 0>;
\t\t\tqcom,smem-state-names = "stop";
\t\t\tfirmware-name = "qcom/sm8350/slpi.mdt";
\t\t\tstatus = "okay";

\t\t\tglink-edge {
\t\t\t\tinterrupts-extended = <0x2d 4 0 1>;
\t\t\t\tmboxes = <0x2d 4 0>;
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
\t\t\t\t\t\tiommus = <0x29 0x0541 0>;
\t\t\t\t\t};

\t\t\t\t\tcompute-cb@2 {
\t\t\t\t\t\tcompatible = "qcom,fastrpc-compute-cb";
\t\t\t\t\t\treg = <2>;
\t\t\t\t\t\tiommus = <0x29 0x0542 0>;
\t\t\t\t\t};

\t\t\t\t\tcompute-cb@3 {
\t\t\t\t\t\tcompatible = "qcom,fastrpc-compute-cb";
\t\t\t\t\t\treg = <3>;
\t\t\t\t\t\tiommus = <0x29 0x0543 0>;
\t\t\t\t\t};
\t\t\t\t};
\t\t\t};
\t\t};

\t\tpinctrl-ml@33c0000 {
\t\t\tcompatible = "qcom,sm8350-lpass-lpi-pinctrl";
\t\t\treg = <0x33c0000 0x20000 0x3550000 0x10000>;
\t\t\tclocks = <0x791 102 1 0x791 103 1>;
\t\t\tclock-names = "core", "audio";
\t\t\tgpio-controller;
\t\t\t#gpio-cells = <2>;
\t\t\tgpio-ranges = <0x794 0 0 15>;
\t\t\tphandle = <0x794>;

\t\t\ttx-swr-active-state {
\t\t\t\tphandle = <0x796>;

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

\t\t\trx-swr-active-state {
\t\t\t\tphandle = <0x795>;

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

\t\t\tdmic01-active-state {
\t\t\t\tphandle = <0x7d9>;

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

\t\t\tdmic23-active-state {
\t\t\t\tphandle = <0x7da>;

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
\t\t};

\t\tclock-controller-ml@3300000 {
\t\t\tcompatible = "qcom,qcm6490-lpassaudiocc";
\t\t\treg = <0x3300000 0x30000 0x32a9000 0x1000>;
\t\t\t#reset-cells = <1>;
\t\t\tphandle = <0x7a5>;
\t\t};

\t\tcodec-ml@3370000 {
\t\t\tcompatible = "qcom,sc7280-lpass-va-macro";
\t\t\treg = <0x3370000 0x1000>;
\t\t\tpinctrl-names = "default";
\t\t\tpinctrl-0 = <0x7d9 0x7da>;
\t\t\tclocks = <0x791 56 1 0x791 102 1 0x791 103 1>;
\t\t\tclock-names = "mclk", "macro", "dcodec";
\t\t\tqcom,dmic-sample-rate = <600000>;
\t\t\tvdd-micb-supply = <0x70a>;
\t\t\t#clock-cells = <0>;
\t\t\tclock-output-names = "fsgen";
\t\t\t#sound-dai-cells = <1>;
\t\t\tphandle = <0x797>;
\t\t};

\t\tcodec-ml@3200000 {
\t\t\tcompatible = "qcom,sc7280-lpass-rx-macro";
\t\t\treg = <0x3200000 0x1000>;
\t\t\tpinctrl-names = "default";
\t\t\tpinctrl-0 = <0x795>;
\t\t\tclocks = <0x791 59 1 0x791 60 1 0x791 102 1 0x791 103 1 0x797>;
\t\t\tclock-names = "mclk", "npl", "macro", "dcodec", "fsgen";
\t\t\t#clock-cells = <0>;
\t\t\tclock-output-names = "mclk";
\t\t\t#sound-dai-cells = <1>;
\t\t\tphandle = <0x798>;
\t\t};

\t\tsoundwire-ml@3210000 {
\t\t\tcompatible = "qcom,soundwire-v1.6.0";
\t\t\treg = <0x3210000 0x2000>;
\t\t\tinterrupts = <0 155 4>;
\t\t\tclocks = <0x798>;
\t\t\tclock-names = "iface";
\t\t\tresets = <0x7a5 0>;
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
\t\t\tphandle = <0x799>;

\t\t\tcodec@0,4 {
\t\t\t\tcompatible = "sdw20217010d00";
\t\t\t\treg = <0 4>;
\t\t\t\tqcom,rx-port-mapping = <1 2 3 4 5>;
\t\t\t\tphandle = <0x79a>;
\t\t\t};
\t\t};

\t\tcodec-ml@3220000 {
\t\t\tcompatible = "qcom,sc7280-lpass-tx-macro";
\t\t\treg = <0x3220000 0x1000>;
\t\t\tpinctrl-names = "default";
\t\t\tpinctrl-0 = <0x796>;
\t\t\tclocks = <0x791 57 1 0x791 58 1 0x791 102 1 0x791 103 1 0x797>;
\t\t\tclock-names = "mclk", "npl", "macro", "dcodec", "fsgen";
\t\t\t#clock-cells = <0>;
\t\t\tclock-output-names = "mclk";
\t\t\t#sound-dai-cells = <1>;
\t\t\tphandle = <0x79b>;
\t\t};

\t\tsoundwire-ml@3230000 {
\t\t\tcompatible = "qcom,soundwire-v1.6.0";
\t\t\treg = <0x3230000 0x2000>;
\t\t\tinterrupts-extended = <0x01 0 166 4 0x2a 130 4>;
\t\t\tinterrupt-names = "core", "wakeup";
\t\t\tclocks = <0x79b>;
\t\t\tclock-names = "iface";
\t\t\tresets = <0x7a5 1>;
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
\t\t\tphandle = <0x79c>;

\t\t\tcodec@0,3 {
\t\t\t\tcompatible = "sdw20217010d00";
\t\t\t\treg = <0 3>;
\t\t\t\tqcom,tx-port-mapping = <1 1 2 3>;
\t\t\t\tphandle = <0x79d>;
\t\t\t};
\t\t};

\t\tphy-ml@1c06000 {
\t\t\tcompatible = "qcom,sm8350-qmp-gen3x1-pcie-phy";
\t\t\treg = <0x1c06000 0x2000>;
\t\t\tclocks = <0x31 46 0x31 48 0x31 49 0x31 44 0x31 52>;
\t\t\tclock-names = "aux", "cfg_ahb", "ref", "rchng", "pipe";
\t\t\tresets = <0x31 7>;
\t\t\treset-names = "phy";
\t\t\tassigned-clocks = <0x31 44>;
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
\t\t\tinterconnects = <0x8c 6 0 0x8d 1 0>,
\t\t\t\t\t<0x91 2 0 0x92 25 0>;
\t\t\tinterconnect-names = "pcie-mem", "cpu-pcie";
\t\t\tclocks = <0x31 46 0x31 48 0x31 50 0x31 54 0x31 55 0x31 13 0x31 26 0x31 12 0x31 11>;
\t\t\tclock-names = "aux", "cfg", "bus_master", "bus_slave", "slave_q2a", "tbu", "ddrss_sf_tbu", "aggre1", "aggre0";
\t\t\tiommu-map = <0x0 0x29 0x1c00 0x0 0x1>,
\t\t\t\t    <0x100 0x29 0x1c01 0x0 0x1>;
\t\t\tresets = <0x31 4>;
\t\t\treset-names = "pci";
\t\t\tpower-domains = <0x31 0>;
\t\t\tphys = <0x782>;
\t\t\tphy-names = "pciephy";
\t\t\tpinctrl-names = "default";
\t\t\tpinctrl-0 = <0x780>;
\t\t\tperst-gpios = <0x93 94 1>;
\t\t\twake-gpios = <0x93 96 0>;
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

    # 10. Add clean mainline PMK8350 ADC7 node and PMIC temp-alarm nodes under
    #     /soc/qcom,spmi@c440000, and pre-disable the conflicting stock DTBO
    #     vadc@3100 (dual pinconf bias flags / disallowed PM8350B GPIO2 write /
    #     invalid <32 100> pre-scaling) and stock qcom,temp-alarm@a00 nodes
    #     (which lack status in dtbo_b[0], so fdt_overlay_apply preserves
    #     status = "disabled" when merging).
    pmk8350_adc_ml = """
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
\t\t\t\t\t\tlinux,code = <115>;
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

\t\t\t\t\tchannel@103 {
\t\t\t\t\t\treg = <0x103>;
\t\t\t\t\t\tlabel = "pm8350_die_temp";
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

\t\t\t\t\tchannel@503 {
\t\t\t\t\t\treg = <0x503>;
\t\t\t\t\t\tlabel = "pmr735b_die_temp";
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

\t\t\t\tgpio-ml@8800 {
\t\t\t\t\tcompatible = "qcom,pm8350c-gpio", "qcom,spmi-gpio";
\t\t\t\t\treg = <0x8800>;
\t\t\t\t\tgpio-controller;
\t\t\t\t\tgpio-ranges = <0x7db 0 0 9>;
\t\t\t\t\t#gpio-cells = <2>;
\t\t\t\t\tinterrupt-controller;
\t\t\t\t\t#interrupt-cells = <2>;
\t\t\t\t\tphandle = <0x7db>;
\t\t\t\t};

\t\t\t\tled-controller-ml@ee00 {
\t\t\t\t\tcompatible = "qcom,pm8350c-flash-led", "qcom,spmi-flash-led";
\t\t\t\t\treg = <0xee00>;

\t\t\t\t\tled-0 {
\t\t\t\t\t\tfunction = "flash";
\t\t\t\t\t\tcolor = <0>;
\t\t\t\t\t\tfunction-enumerator = <0>;
\t\t\t\t\t\tled-sources = <1>;
\t\t\t\t\t\tled-max-microamp = <500000>;
\t\t\t\t\t\tflash-max-microamp = <1500000>;
\t\t\t\t\t\tflash-max-timeout-us = <1280000>;
\t\t\t\t\t};

\t\t\t\t\tled-1 {
\t\t\t\t\t\tfunction = "flash";
\t\t\t\t\t\tcolor = <0>;
\t\t\t\t\t\tfunction-enumerator = <1>;
\t\t\t\t\t\tled-sources = <2>;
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
\t\t\t\tcompatible = "qcom,spmi-pmic";
\t\t\t\treg = <0x05 0x00>;
\t\t\t\t#address-cells = <0x01>;
\t\t\t\t#size-cells = <0x00>;

\t\t\t\tqcom,temp-alarm@a00 {
\t\t\t\t\tstatus = "disabled";
\t\t\t\t};

\t\t\t\ttemp-alarm-ml@a00 {
\t\t\t\t\tcompatible = "qcom,spmi-temp-alarm";
\t\t\t\t\treg = <0xa00>;
\t\t\t\t\tinterrupts = <0x05 0x0a 0x00 0x03>;
\t\t\t\t\t#thermal-sensor-cells = <0x00>;
\t\t\t\t\tio-channels = <0x757 0x503>;
\t\t\t\t\tio-channel-names = "thermal";
\t\t\t\t\tphandle = <0x75c>;
\t\t\t\t};
\t\t\t};
"""

    def _add_pmk8350_adc(blk: str) -> str:
        close = blk.rfind("}")
        return blk[:close] + pmk8350_adc_ml + blk[close:]

    dts = replace_node_body(dts, "/soc/qcom,spmi@c440000", _add_pmk8350_adc)

    # 11. Root /thermal-zones matching upstream sm8350.dtsi (TSENS0 0..14, TSENS1 0..13,
    #     PM8350 & PM8350B die temp-alarm) with CPU frequency cooling maps bound to
    #     Silver (cpu0..3: 0x10..0x13), Gold (cpu4..6: 0x14..0x16), and Prime (cpu7: 0x17).
    tz_lines = ["\tthermal-zones {"]
    next_ph = 0x760

    def _add_cpu_tz(name: str, sensor_ph: int, ch: int, cpus: list[int]) -> None:
        nonlocal next_ph
        t0 = next_ph
        next_ph += 1
        cdevs = ", ".join(f"<{hex(c)} 0xffffffff 0xffffffff>" for c in cpus)
        tz_lines.append(f"""\t\t{name} {{
\t\t\tpolling-delay-passive = <250>;
\t\t\tthermal-sensors = <{hex(sensor_ph)} {ch}>;
\t\t\ttrips {{
\t\t\t\ttrip-point0 {{
\t\t\t\t\ttemperature = <90000>;
\t\t\t\t\thysteresis = <2000>;
\t\t\t\t\ttype = "passive";
\t\t\t\t\tphandle = <{hex(t0)}>;
\t\t\t\t}};
\t\t\t\tcpu-crit {{
\t\t\t\t\ttemperature = <110000>;
\t\t\t\t\thysteresis = <1000>;
\t\t\t\t\ttype = "critical";
\t\t\t\t}};
\t\t\t}};
\t\t\tcooling-maps {{
\t\t\t\tmap0 {{
\t\t\t\t\ttrip = <{hex(t0)}>;
\t\t\t\t\tcooling-device = {cdevs};
\t\t\t\t}};
\t\t\t}};
\t\t}};""")

    def _add_simple_tz(name: str, sensor_spec: str, crit_mc: int = 115000) -> None:
        tz_lines.append(f"""\t\t{name} {{
\t\t\tpolling-delay-passive = <250>;
\t\t\tthermal-sensors = <{sensor_spec}>;
\t\t\ttrips {{
\t\t\t\ttrip-crit {{
\t\t\t\t\ttemperature = <{crit_mc}>;
\t\t\t\t\thysteresis = <1000>;
\t\t\t\t\ttype = "critical";
\t\t\t\t}};
\t\t\t}};
\t\t}};""")

    silver = [0x10, 0x11, 0x12, 0x13]
    gold = [0x14, 0x15, 0x16]
    prime = [0x17]

    _add_simple_tz("aoss0-thermal", "0x4a 0")
    for i, ch in enumerate([1, 2, 3, 4]):
        _add_cpu_tz(f"cpu{i}-thermal", 0x4a, ch, silver)
    _add_simple_tz("cluster0-thermal", "0x4a 5", 110000)
    _add_simple_tz("cluster1-thermal", "0x4a 6", 110000)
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
        _add_cpu_tz(name, 0x4a, ch, grp)

    for name, ch in [
        ("aoss1-thermal", 0),
        ("gpu-top-thermal", 1),
        ("gpu-bottom-thermal", 2),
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
        _add_simple_tz(name, f"0x42 {ch}")

    def _add_pmic_alarm_tz(name: str, sensor_ph: int) -> None:
        tz_lines.append(f"""\t\t{name} {{
\t\t\tpolling-delay-passive = <100>;
\t\t\tthermal-sensors = <{hex(sensor_ph)}>;
\t\t\ttrips {{
\t\t\t\ttrip0 {{
\t\t\t\t\ttemperature = <95000>;
\t\t\t\t\thysteresis = <0>;
\t\t\t\t\ttype = "passive";
\t\t\t\t}};
\t\t\t\ttrip-crit {{
\t\t\t\t\ttemperature = <115000>;
\t\t\t\t\thysteresis = <0>;
\t\t\t\t\ttype = "critical";
\t\t\t\t}};
\t\t\t}};
\t\t}};""")

    _add_simple_tz("pm8350-thermal", "0x758", 115000)
    _add_simple_tz("pm8350b-thermal", "0x759", 115000)
    _add_pmic_alarm_tz("pm8350c-thermal", 0x75a)
    _add_pmic_alarm_tz("pmr735a-thermal", 0x75b)
    _add_pmic_alarm_tz("pmr735b-thermal", 0x75c)
    tz_lines.append("\t};\n\n")
    dts = insert_before_node(dts, "/soc", "\n".join(tz_lines))

    audio_root_ml = """\taudio-codec-ml {
\t\tcompatible = "qcom,wcd9385-codec";
\t\tpinctrl-0 = <0x79f>;
\t\tpinctrl-names = "default";
\t\tqcom,mbhc-buttons-vthreshold-microvolt = <75000 150000 237000 500000 500000 500000 500000 500000>;
\t\tqcom,mbhc-headset-vthreshold-microvolt = <2600000>;
\t\tqcom,mbhc-headphone-vthreshold-microvolt = <75000>;
\t\tqcom,micbias1-microvolt = <1800000>;
\t\tqcom,micbias2-microvolt = <2700000>;
\t\tqcom,micbias3-microvolt = <1800000>;
\t\tqcom,micbias4-microvolt = <1800000>;
\t\tqcom,rx-device = <0x79a>;
\t\tqcom,tx-device = <0x79d>;
\t\treset-gpios = <0x93 88 1>;
\t\tvdd-buck-supply = <0x70a>;
\t\tvdd-rxtx-supply = <0x70a>;
\t\tvdd-io-supply = <0x70a>;
\t\tvdd-mic-bias-supply = <0x71c>;
\t\tmode-switch;
\t\torientation-switch;
\t\t#sound-dai-cells = <1>;
\t\tphandle = <0x79e>;

\t\tport {
\t\t\tendpoint {
\t\t\t\tremote-endpoint = <0x7f3>;
\t\t\t\tphandle = <0x7f2>;
\t\t\t};
\t\t};
\t};

\tsound-ml {
\t\tcompatible = "qcom,sm8250-sndcard";
\t\tmodel = "OnePlus 9 Pro";
\t\tpinctrl-names = "default", "sleep";
\t\tpinctrl-0 = <0x7a3>;
\t\tpinctrl-1 = <0x7a4>;
\t\taudio-routing =
\t\t\t"AMIC2", "MIC BIAS2",
\t\t\t"TX DMIC0", "MIC BIAS3",
\t\t\t"TX DMIC1", "MIC BIAS1",
\t\t\t"TX DMIC2", "MIC BIAS1",
\t\t\t"TX DMIC3", "MIC BIAS3",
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
\t\t\t"VA DMIC1", "MIC BIAS1",
\t\t\t"VA DMIC2", "MIC BIAS1",
\t\t\t"VA DMIC3", "MIC BIAS3",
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
\t\t\t"VA DMIC1", "VA MIC BIAS1",
\t\t\t"VA DMIC2", "VA MIC BIAS1",
\t\t\t"VA DMIC3", "VA MIC BIAS3",
\t\t\t"VA DMIC4", "VA MIC BIAS4",
\t\t\t"VA DMIC5", "VA MIC BIAS4";

\t\tmm1-dai-link {
\t\t\tlink-name = "MultiMedia1";
\t\t\tcpu { sound-dai = <0x792 0>; };
\t\t};

\t\tmm2-dai-link {
\t\t\tlink-name = "MultiMedia2";
\t\t\tcpu { sound-dai = <0x792 1>; };
\t\t};

\t\tmm3-dai-link {
\t\t\tlink-name = "MultiMedia3";
\t\t\tcpu { sound-dai = <0x792 2>; };
\t\t};

\t\tspeaker-dai-link {
\t\t\tlink-name = "Speaker Playback";
\t\t\tcodec { sound-dai = <0x7a1 0x7a2>; };
\t\t\tcpu { sound-dai = <0x790 20>; };
\t\t\tplatform { sound-dai = <0x793>; };
\t\t};

\t\tva-dai-link {
\t\t\tlink-name = "VA Capture";
\t\t\tcodec { sound-dai = <0x797 0>; };
\t\t\tcpu { sound-dai = <0x790 110>; };
\t\t\tplatform { sound-dai = <0x793>; };
\t\t};

\t\twcd-playback-dai-link {
\t\t\tlink-name = "WCD Playback";
\t\t\tcodec { sound-dai = <0x79e 0 0x799 0 0x798 0>; };
\t\t\tcpu { sound-dai = <0x790 113>; };
\t\t\tplatform { sound-dai = <0x793>; };
\t\t};

\t\twcd-capture-dai-link {
\t\t\tlink-name = "WCD Capture";
\t\t\tcodec { sound-dai = <0x79e 1 0x79c 0 0x79b 0>; };
\t\t\tcpu { sound-dai = <0x790 120>; };
\t\t\tplatform { sound-dai = <0x793>; };
\t\t};

\t\tvoicemmode1-dai-link {
\t\t\tlink-name = "VoiceMMode1";
\t\t\tcpu { sound-dai = <0x7f9 1>; };
\t\t};
\t};

"""
    dts = insert_before_node(dts, "/soc", audio_root_ml)

    dts = insert_before_node(dts, "/soc/qcom,mdss_mdp@ae00000", mdss_ml_nodes)

    dts = insert_before_node(dts, "/soc/ufshc@1d84000", ufs_ml_nodes)

    dts = insert_before_node(dts, "/soc/ssusb@a600000", usb_ml_nodes)

    return dts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stock-vendor-boot", required=True, help="stock v3 vendor_boot_b.img")
    ap.add_argument("--bootargs", default=DEFAULT_BOOTARGS, help="kernel bootargs")
    ap.add_argument("--out-dtb", required=True, help="output compiled hybrid DTB")
    ap.add_argument("--out-dts", help="optional output hybrid DTS")
    ap.add_argument(
        "--allow-no-root",
        action="store_true",
        help="allow --bootargs lacking root=PARTLABEL=linux rootfstype=ext4 rootwait",
    )
    args = ap.parse_args()

    if not args.allow_no_root:
        from lemonadep_cmdline_gate import check_effective_cmdline

        errors = check_effective_cmdline("", args.bootargs)
        if errors:
            ap.error(
                "bootargs failed effective-cmdline check ("
                + "; ".join(errors)
                + "); pass --allow-no-root to override"
            )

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
