#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-3-Clause
#
# Reproducible kernel, DTB, initramfs, and Android Boot Image packaging script
# for the Xiaomi Mi 11 (M2011K2G, venus, SM8350 / lahaina).
#
# Reuses shared SM8350 packaging helpers (tools/sm8350_build_common.sh) with
# boot/vendor_boot header defaults measured from stock venus MIUI 13 dumps
# (V13.0.8.0.SKBEUXM boot_b.img / vendor_boot_b.img).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${SCRIPT_DIR}"

DEVICE_NAME="venus"
GADGET_PRODUCT="Xiaomi Mi 11 (SM8350)"
WATCHDOG_PARAM="venus_watchdog"
SSH_KEY_ONLY=1
INSTALL_SUDO_SHIM=1
INCLUDE_LEMONADEP_HELPERS=0
REBOOT_FASTBOOT_SRC="${REPO_ROOT}/tools/sm8350-reboot-fastboot"
REBOOT_FASTBOOT_DST_NAME="venus-reboot-fastboot"

DEFCONFIG="omnipha_sm8350_defconfig"
DTB_REL="qcom/sm8350-xiaomi-venus.dtb"
DTB_BASENAME="sm8350-xiaomi-venus.dtb"

OUT_DIR="${OUT_DIR:-${REPO_ROOT}/out}"
DIST_DIR="${DIST_DIR:-}"
JOBS="${JOBS:-$(nproc)}"
INITRAMFS="${INITRAMFS:-}"
VENDOR_RAMDISK="${VENDOR_RAMDISK:-}"
STOCK_BOOT="${STOCK_BOOT:-}"
STOCK_VENDOR_BOOT="${STOCK_VENDOR_BOOT:-}"
INPLACE_STOCK_VBOOT=0
CUSTOM_DTB="${CUSTOM_DTB:-}"
KERNEL_IMAGE="${KERNEL_IMAGE:-Image}"
BUSYBOX="${BUSYBOX:-}"
BUSYBOX_DEB="${BUSYBOX_DEB:-${HOME}/sm7635-build/busybox-static_1.37.0-7ubuntu1_arm64.deb}"
DROPBEAR_BIN="${DROPBEAR_BIN:-}"
DROPBEAR_DIR="${DROPBEAR_DIR:-}"
DROPBEAR_TARBALL="${DROPBEAR_TARBALL:-${HOME}/sm7635-build/dropbear-2026.94.tar.bz2}"
SSH_AUTHORIZED_KEYS="${SSH_AUTHORIZED_KEYS:-}"
DEFAULT_CMDLINE="earlycon=tty0,115200n8 console=ttyGS0 console=ttyMSM0,115200n8 console=tty0 loglevel=7 printk.time=1 clk_ignore_unused pd_ignore_unused nokaslr qcom_scm.download_mode=0 ramoops.ecc=16 panic_on_no_udc=1 panic=5 oops=panic venus_watchdog=600"
CMDLINE="${CMDLINE:-${DEFAULT_CMDLINE}}"
VENDOR_CMDLINE="${VENDOR_CMDLINE:-}"

CLEAN_BUILD=0
SKIP_KERNEL=0
WITH_MODULES=1
SYNC_DEFCONFIG=0
DTC_SYMBOLS=0
INITRAMFS_ONLY=0
HYBRID_DTB=0

# Measured on stock MIUI 13 boot_b.img / vendor_boot_b.img (V13.0.8.0.SKBEUXM, Android 12):
# header_version=3, pagesize=4096, base=0x0, kernel_offset=0x8000,
# ramdisk_offset=0x1000000, tags_offset=0x100, dtb_offset=0x1f00000,
# os_version=11.0.0, os_patch_level=2022-10.
BOOT_HEADER_VERSION="${BOOT_HEADER_VERSION:-3}"
BOOT_PAGE_SIZE="${BOOT_PAGE_SIZE:-4096}"
BOOT_BASE="${BOOT_BASE:-0x00000000}"
BOOT_KERNEL_OFFSET="${BOOT_KERNEL_OFFSET:-0x00008000}"
BOOT_RAMDISK_OFFSET="${BOOT_RAMDISK_OFFSET:-0x01000000}"
BOOT_TAGS_OFFSET="${BOOT_TAGS_OFFSET:-0x00000100}"
BOOT_DTB_OFFSET="${BOOT_DTB_OFFSET:-0x01f00000}"
BOOT_OS_VERSION="${BOOT_OS_VERSION:-11.0.0}"
BOOT_OS_PATCH_LEVEL="${BOOT_OS_PATCH_LEVEL:-2022-10}"
BOOT_BOARD="${BOOT_BOARD:-}"

usage() {
	cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Builds Image, Image.gz, modules, ${DTB_BASENAME}, initramfs.cpio.lz4, and
(when stock header layout is provided) header-matched boot.img and
vendor_boot.img for Xiaomi Mi 11 (M2011K2G, venus, SM8350) into DIST_DIR.

Options:
  --clean                    Remove OUT_DIR and DIST_DIR before building
  --skip-kernel              Skip kernel/DTB make step (repackage existing OUT_DIR outputs)
  --sync-defconfig           Force re-applying DEFCONFIG before building kernel
  --no-modules               Skip building kernel modules
  --dtc-symbols              Pass DTC_FLAGS=-@ when compiling DTBs
  --initramfs-only           Build kernel, DTB, initramfs, vendor_ramdisk, and SHA256SUMS only
  --header-version 2|3|4     Android boot/vendor_boot header version (default: ${BOOT_HEADER_VERSION})
  --dtb PATH                 Override DTB packed into vendor_boot.img (or v2 boot.img)
  --stock-boot PATH          Inspect stock venus boot_b.img for header parity checks
  --stock-vendor-boot PATH   Inspect stock venus vendor_boot_b.img for layout fields
  --inplace-vendor-boot      Replace dtb#0 in-place inside --stock-vendor-boot (if multi-DTB)
  --hybrid-dtb               Build hybrid DTB via tools/venus_hybrid_dtb.py and swap into --stock-vendor-boot
  --pagesize N               Boot image page size (e.g. 4096)
  --base ADDR                Boot image base address (e.g. 0x00000000)
  --kernel-offset ADDR       Kernel offset relative to --base
  --ramdisk-offset ADDR      Ramdisk offset relative to --base
  --tags-offset ADDR         Tags offset relative to --base
  --dtb-offset ADDR          DTB offset relative to --base
  --initramfs PATH           Use custom LZ4 cpio initramfs for boot.img
  --vendor-ramdisk PATH      Use custom LZ4 cpio vendor ramdisk for vendor_boot.img
  --kernel NAME              Kernel image to pack into boot.img: Image (default) or Image.gz
  --busybox PATH             Use an explicit aarch64 static busybox binary
  --busybox-deb PATH         Use an explicit busybox-static arm64 .deb package
  --dropbear-bin PATH        Use an explicit aarch64 static dropbear binary
  --dropbear-dir PATH        Copy an arm64 dropbear root overlay dir into initramfs for SSH
  --dropbear-tar PATH        Use an explicit dropbear source tarball
  --authorized-keys PATH     Install SSH authorized_keys into initramfs /root/.ssh/authorized_keys
  --cmdline STR              Override kernel command line
  --vendor-cmdline STR       Override vendor_boot command line
  --out-dir PATH             Kbuild O= directory (default: ${REPO_ROOT}/out)
  --dist-dir PATH            Artifact output directory (default: <out-dir>/dist-venus)
  -j, --jobs N               Parallel make jobs (default: nproc=${JOBS})
  -h, --help                 Show this help and exit
EOF
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		--clean) CLEAN_BUILD=1; shift ;;
		--skip-kernel) SKIP_KERNEL=1; shift ;;
		--sync-defconfig) SYNC_DEFCONFIG=1; shift ;;
		--no-modules) WITH_MODULES=0; shift ;;
		--dtc-symbols) DTC_SYMBOLS=1; shift ;;
		--initramfs-only) INITRAMFS_ONLY=1; shift ;;
		--header-version) BOOT_HEADER_VERSION="$2"; shift 2 ;;
		--dtb) CUSTOM_DTB="$2"; shift 2 ;;
		--stock-boot) STOCK_BOOT="$2"; shift 2 ;;
		--stock-vendor-boot) STOCK_VENDOR_BOOT="$2"; shift 2 ;;
		--inplace-vendor-boot) INPLACE_STOCK_VBOOT=1; shift ;;
		--hybrid-dtb) HYBRID_DTB=1; INPLACE_STOCK_VBOOT=1; shift ;;
		--pagesize) BOOT_PAGE_SIZE="$2"; shift 2 ;;
		--base) BOOT_BASE="$2"; shift 2 ;;
		--kernel-offset) BOOT_KERNEL_OFFSET="$2"; shift 2 ;;
		--ramdisk-offset) BOOT_RAMDISK_OFFSET="$2"; shift 2 ;;
		--tags-offset) BOOT_TAGS_OFFSET="$2"; shift 2 ;;
		--dtb-offset) BOOT_DTB_OFFSET="$2"; shift 2 ;;
		--initramfs) INITRAMFS="$2"; shift 2 ;;
		--vendor-ramdisk) VENDOR_RAMDISK="$2"; shift 2 ;;
		--kernel) KERNEL_IMAGE="$2"; shift 2 ;;
		--busybox) BUSYBOX="$2"; shift 2 ;;
		--busybox-deb) BUSYBOX_DEB="$2"; shift 2 ;;
		--dropbear-bin) DROPBEAR_BIN="$2"; shift 2 ;;
		--dropbear-dir) DROPBEAR_DIR="$2"; shift 2 ;;
		--dropbear-tar) DROPBEAR_TARBALL="$2"; shift 2 ;;
		--authorized-keys) SSH_AUTHORIZED_KEYS="$2"; shift 2 ;;
		--cmdline) CMDLINE="$2"; shift 2 ;;
		--vendor-cmdline) VENDOR_CMDLINE="$2"; shift 2 ;;
		--out-dir) OUT_DIR="$2"; shift 2 ;;
		--dist-dir) DIST_DIR="$2"; shift 2 ;;
		-j|--jobs) JOBS="$2"; shift 2 ;;
		-j[0-9]*) JOBS="${1#-j}"; shift ;;
		-h|--help) usage; exit 0 ;;
		*)
			echo "ERROR: unknown option: $1" >&2
			usage >&2
			exit 1
			;;
	esac
done

case "${BOOT_HEADER_VERSION}" in
	2|3|4) ;;
	*)
		echo "ERROR: --header-version must be 2, 3, or 4 (got '${BOOT_HEADER_VERSION}')" >&2
		exit 1
		;;
esac

if [ -z "${DIST_DIR}" ]; then
	DIST_DIR="${OUT_DIR}/dist-venus"
fi

# shellcheck source=tools/sm8350_build_common.sh
. "${REPO_ROOT}/tools/sm8350_build_common.sh"

	stock_boot_check="${STOCK_BOOT}"
	stock_vboot_check="${STOCK_VENDOR_BOOT}"
	default_parts_dir="${HOME}/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts"
	if [ -z "${stock_boot_check}" ] && [ -f "${default_parts_dir}/boot_b.img" ]; then
		stock_boot_check="${default_parts_dir}/boot_b.img"
	fi
	if [ -z "${stock_vboot_check}" ] && [ -f "${default_parts_dir}/vendor_boot_b.img" ]; then
		stock_vboot_check="${default_parts_dir}/vendor_boot_b.img"
	fi
	STOCK_BOOT="${stock_boot_check}"
	STOCK_VENDOR_BOOT="${stock_vboot_check}"
	parse_stock_headers() {
	if [ -n "${STOCK_BOOT}" ]; then
		[ -f "${STOCK_BOOT}" ] || { echo "ERROR: STOCK_BOOT not found: ${STOCK_BOOT}" >&2; exit 1; }
		mkdir -p "${TMP_DIR}/stock_boot"
		unpack_bootimg --boot_img "${STOCK_BOOT}" --out "${TMP_DIR}/stock_boot" > "${TMP_DIR}/stock_boot/info.txt"
		eval "$(python3 - "${TMP_DIR}/stock_boot/info.txt" <<'PY'
import shlex, sys
info = {}
for line in open(sys.argv[1]):
    if ":" in line:
        k, v = line.split(":", 1)
        info[k.strip()] = v.strip()
hv = info.get("boot image header version", "")
osv = info.get("os version", "")
osp = info.get("os patch level", "")
if hv:
    print(f"STOCK_BOOT_HV={shlex.quote(hv)}")
if osv and osv != "None":
    print(f"STOCK_BOOT_OSV={shlex.quote(osv)}")
if osp and osp != "None":
    print(f"STOCK_BOOT_OSP={shlex.quote(osp)}")
PY
)"
		if [ -n "${STOCK_BOOT_HV:-}" ] && [ "${STOCK_BOOT_HV}" != "${BOOT_HEADER_VERSION}" ]; then
			echo "ERROR: stock boot header version (${STOCK_BOOT_HV}) != --header-version (${BOOT_HEADER_VERSION})" >&2
			exit 1
		fi
		BOOT_OS_VERSION="${BOOT_OS_VERSION:-${STOCK_BOOT_OSV:-}}"
		BOOT_OS_PATCH_LEVEL="${BOOT_OS_PATCH_LEVEL:-${STOCK_BOOT_OSP:-}}"
	fi

	if [ -n "${STOCK_VENDOR_BOOT}" ]; then
		[ -f "${STOCK_VENDOR_BOOT}" ] || { echo "ERROR: STOCK_VENDOR_BOOT not found: ${STOCK_VENDOR_BOOT}" >&2; exit 1; }
		mkdir -p "${TMP_DIR}/stock_vboot"
		unpack_bootimg --boot_img "${STOCK_VENDOR_BOOT}" --out "${TMP_DIR}/stock_vboot" > "${TMP_DIR}/stock_vboot/info.txt"
		eval "$(python3 - "${TMP_DIR}/stock_vboot/info.txt" "${BOOT_BASE}" <<'PY'
import shlex, sys
info = {}
for line in open(sys.argv[1]):
    if ":" in line:
        k, v = line.split(":", 1)
        info[k.strip()] = v.strip()
base = int(sys.argv[2], 0) if sys.argv[2] else 0
def rel(key):
    val = info.get(key, "")
    if not val:
        return ""
    return hex(int(val, 0) - base)
print(f"STOCK_VB_HV={shlex.quote(info.get('vendor boot image header version', ''))}")
ps = info.get("page size", "")
print(f"STOCK_VB_PS={shlex.quote(str(int(ps, 0)) if ps else '')}")
print(f"STOCK_VB_BASE={shlex.quote(hex(base))}")
print(f"STOCK_VB_KO={shlex.quote(rel('kernel load address'))}")
print(f"STOCK_VB_RO={shlex.quote(rel('ramdisk load address'))}")
print(f"STOCK_VB_TO={shlex.quote(rel('kernel tags load address'))}")
print(f"STOCK_VB_DO={shlex.quote(rel('dtb address'))}")
print(f"STOCK_VB_BOARD={shlex.quote(info.get('product name', ''))}")
PY
)"
		if [ -n "${STOCK_VB_HV:-}" ] && [ "${STOCK_VB_HV}" != "${BOOT_HEADER_VERSION}" ]; then
			echo "ERROR: stock vendor_boot header version (${STOCK_VB_HV}) != --header-version (${BOOT_HEADER_VERSION})" >&2
			exit 1
		fi
		BOOT_PAGE_SIZE="${BOOT_PAGE_SIZE:-${STOCK_VB_PS:-}}"
		BOOT_BASE="${BOOT_BASE:-${STOCK_VB_BASE:-}}"
		BOOT_KERNEL_OFFSET="${BOOT_KERNEL_OFFSET:-${STOCK_VB_KO:-}}"
		BOOT_RAMDISK_OFFSET="${BOOT_RAMDISK_OFFSET:-${STOCK_VB_RO:-}}"
		BOOT_TAGS_OFFSET="${BOOT_TAGS_OFFSET:-${STOCK_VB_TO:-}}"
		BOOT_DTB_OFFSET="${BOOT_DTB_OFFSET:-${STOCK_VB_DO:-}}"
		BOOT_BOARD="${BOOT_BOARD:-${STOCK_VB_BOARD:-}}"
	fi
}

verify_stock_header_parity() {
	python3 - "${TMP_DIR}/verify_boot/info.txt" "${TMP_DIR}/verify_vendor_boot/info.txt" \
		"${TMP_DIR}/stock_boot/info.txt" "${TMP_DIR}/stock_vboot/info.txt" \
		"${STOCK_BOOT:+1}" "${STOCK_VENDOR_BOOT:+1}" <<'PY'
import sys

def parse(path):
    d = {}
    with open(path) as f:
        for line in f:
            if ":" in line:
                k, v = line.split(":", 1)
                d[k.strip()] = v.strip()
    return d

gen_b = parse(sys.argv[1])
gen_vb = parse(sys.argv[2])
has_sb = bool(sys.argv[5])
has_svb = bool(sys.argv[6])

if has_sb:
    stk_b = parse(sys.argv[3])
    for key in ("boot magic", "boot image header version", "os version", "os patch level"):
        if gen_b.get(key) != stk_b.get(key):
            raise SystemExit(f"boot.img header mismatch for {key!r}: got {gen_b.get(key)!r}, stock {stk_b.get(key)!r}")

if has_svb:
    stk_vb = parse(sys.argv[4])
    for key in (
        "boot magic",
        "vendor boot image header version",
        "page size",
        "kernel load address",
        "ramdisk load address",
        "kernel tags load address",
        "dtb address",
        "product name",
    ):
        if gen_vb.get(key) != stk_vb.get(key):
            raise SystemExit(f"vendor_boot.img header mismatch for {key!r}: got {gen_vb.get(key)!r}, stock {stk_vb.get(key)!r}")
PY
}

sm8350_require_tools
sm8350_setup_reproducibility_env

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/build-venus.XXXXXX")"
trap 'rm -rf "${TMP_DIR}"' EXIT

if [ "${CLEAN_BUILD}" -eq 1 ]; then
	rm -rf "${OUT_DIR}" "${DIST_DIR}"
fi

if [ "${SKIP_KERNEL}" -eq 0 ]; then
	sm8350_build_kernel_and_dtbs
fi

IMAGE_RAW="${OUT_DIR}/arch/arm64/boot/Image"
IMAGE_GZ="${OUT_DIR}/arch/arm64/boot/Image.gz"
DTB_IMG="${CUSTOM_DTB:-${OUT_DIR}/arch/arm64/boot/dts/${DTB_REL}}"

for f in "${IMAGE_RAW}" "${IMAGE_GZ}" "${DTB_IMG}"; do
	[ -f "${f}" ] || { echo "ERROR: expected build output missing: ${f}" >&2; exit 1; }
done

mkdir -p "${DIST_DIR}"
cp "${IMAGE_RAW}" "${DIST_DIR}/Image"
cp "${IMAGE_GZ}" "${DIST_DIR}/Image.gz"
cp "${DTB_IMG}" "${DIST_DIR}/${DTB_BASENAME}"

sm8350_prepare_initramfs "${DIST_DIR}/initramfs.cpio.lz4"
sm8350_prepare_vendor_ramdisk "${DIST_DIR}/vendor_ramdisk.cpio.lz4"

if [ "${INITRAMFS_ONLY}" -eq 1 ]; then
	MANIFEST_FILES=(
		Image
		Image.gz
		"${DTB_BASENAME}"
		initramfs.cpio.lz4
		vendor_ramdisk.cpio.lz4
	)
	sm8350_write_manifest "${MANIFEST_FILES[@]}"
	echo "Venus kernel, DTB, and initramfs (--initramfs-only) verification succeeded."
	echo "Note: boot.img and vendor_boot.img skipped (stock venus layout check requires --stock-vendor-boot or offset flags)."
	echo "Artifacts in: ${DIST_DIR}"
	cat "${DIST_DIR}/SHA256SUMS"
	exit 0
fi

	stock_boot_check="${STOCK_BOOT}"
	stock_vboot_check="${STOCK_VENDOR_BOOT}"
	default_parts_dir="${HOME}/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts"
	if [ -z "${stock_boot_check}" ] && [ -f "${default_parts_dir}/boot_b.img" ]; then
		stock_boot_check="${default_parts_dir}/boot_b.img"
	fi
	if [ -z "${stock_vboot_check}" ] && [ -f "${default_parts_dir}/vendor_boot_b.img" ]; then
		stock_vboot_check="${default_parts_dir}/vendor_boot_b.img"
	fi
	STOCK_BOOT="${stock_boot_check}"
	STOCK_VENDOR_BOOT="${stock_vboot_check}"
	if [ "${HYBRID_DTB}" -eq 1 ]; then
		[ -f "${STOCK_VENDOR_BOOT}" ] || {
			echo "ERROR: --hybrid-dtb requires --stock-vendor-boot PATH (or default backup under ~/phone-second-life-data)." >&2
			exit 1
		}
		HYBRID_DTB_OUT="${TMP_DIR}/venus-hybrid.dtb"
		python3 "${REPO_ROOT}/tools/venus_hybrid_dtb.py" \
			--stock-vendor-boot "${STOCK_VENDOR_BOOT}" \
			--bootargs "${CMDLINE}" \
			--out-dtb "${HYBRID_DTB_OUT}"
		DTB_IMG="${HYBRID_DTB_OUT}"
		cp "${DTB_IMG}" "${DIST_DIR}/${DTB_BASENAME}"
	fi
	parse_stock_headers

missing_hdr=0
for var_name in BOOT_PAGE_SIZE BOOT_BASE BOOT_KERNEL_OFFSET BOOT_RAMDISK_OFFSET BOOT_TAGS_OFFSET BOOT_DTB_OFFSET; do
	if [ -z "${!var_name}" ]; then
		echo "ERROR: ${var_name} is unset (stock venus boot_b/vendor_boot_b header fields are not yet verified in-tree)." >&2
		missing_hdr=1
	fi
done
if [ "${missing_hdr}" -ne 0 ]; then
	echo "HINT: pass --stock-vendor-boot PATH (and --stock-boot PATH) or explicit offset flags, or run --initramfs-only." >&2
	exit 2
fi

if [ -z "${VENDOR_CMDLINE}" ]; then
	VENDOR_CMDLINE="${CMDLINE}"
fi

case "${KERNEL_IMAGE}" in
	Image|Image.gz) ;;
	*)
		echo "ERROR: --kernel must be 'Image' or 'Image.gz' (got '${KERNEL_IMAGE}')" >&2
		exit 1
		;;
esac

sm8350_pack_android_images

# Verify required initramfs contents (ttyGS0 gadget, key-only SSH, sudo, fastboot return).
cpio_list="${TMP_DIR}/initramfs.list"
lz4 -d -c "${DIST_DIR}/initramfs.cpio.lz4" | cpio -t --quiet > "${cpio_list}"
for req in \
	"init" \
	"bin/busybox" \
	"sbin/gadget-setup.sh" \
	"sbin/venus-reboot-fastboot" \
	"sbin/reboot-bootloader" \
	"usr/bin/sudo" \
	"usr/sbin/dropbear" \
	"root/.ssh/authorized_keys" \
	"etc/sudoers"
do
	grep -qxE "(\./)?${req}" "${cpio_list}" || {
		echo "ERROR: initramfs missing required entry: ${req}" >&2
		exit 1
	}
done

if [ -n "${STOCK_BOOT}" ] || [ -n "${STOCK_VENDOR_BOOT}" ]; then
	verify_stock_header_parity
	echo "Stock boot/vendor_boot header parity check succeeded."
fi

MANIFEST_FILES=(
	Image
	Image.gz
	"${DTB_BASENAME}"
	initramfs.cpio.lz4
	boot.img
)
if [ "${BOOT_HEADER_VERSION}" -ge 3 ]; then
	MANIFEST_FILES+=(vendor_ramdisk.cpio.lz4 vendor_boot.img)
fi

sm8350_write_manifest "${MANIFEST_FILES[@]}"

echo "Venus build and Boot Image v${BOOT_HEADER_VERSION} verification succeeded."
echo "Artifacts in: ${DIST_DIR}"
cat "${DIST_DIR}/SHA256SUMS"
