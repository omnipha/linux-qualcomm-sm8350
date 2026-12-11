#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-3-Clause
#
# Reproducible kernel, DTB, and Android Boot Image packaging script for the
# OnePlus 9 Pro 5G (LE2123, lemonadep, SM8350 / lahaina).
#
# Produces in OUT_DIR (default: ./out) and packages into DIST_DIR (default: ./out/dist):
#   - Image                          (uncompressed arm64 Linux kernel packed into boot.img)
#   - Image.gz                       (gzip-compressed arm64 kernel)
#   - sm8350-oneplus-lemonadep.dtb   (device tree blob packed into vendor_boot.img)
#   - initramfs.cpio.lz4             (generic ramdisk packed into boot.img)
#   - vendor_ramdisk.cpio.lz4        (vendor ramdisk packed into vendor_boot.img)
#   - boot.img                       (Android Boot Image, header v3 by default matching stock, or v4)
#   - vendor_boot.img                (Android Vendor Boot Image, header v3 by default, or v4)
#   - SHA256SUMS                     (reproducible SHA-256 manifest)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${SCRIPT_DIR}"

DEFCONFIG="omnipha_sm8350_defconfig"
DTB_REL="qcom/sm8350-oneplus-lemonadep.dtb"
DTB_BASENAME="sm8350-oneplus-lemonadep.dtb"

OUT_DIR="${OUT_DIR:-${REPO_ROOT}/out}"
DIST_DIR="${DIST_DIR:-}"
JOBS="${JOBS:-$(nproc)}"
INITRAMFS="${INITRAMFS:-}"
VENDOR_RAMDISK="${VENDOR_RAMDISK:-}"
KERNEL_IMAGE="${KERNEL_IMAGE:-Image}"
BUSYBOX="${BUSYBOX:-}"
DROPBEAR="${DROPBEAR:-}"
SSH_AUTHORIZED_KEYS="${SSH_AUTHORIZED_KEYS:-}"
DEFAULT_CMDLINE="earlycon=tty0,115200n8 console=tty0 console=ttyMSM0,115200n8 console=ttyGS0 ignore_loglevel loglevel=8 initcall_debug printk.time=1 clk_ignore_unused pd_ignore_unused nokaslr panic=5 oops=panic"
CMDLINE="${CMDLINE:-${DEFAULT_CMDLINE}}"
VENDOR_CMDLINE="${VENDOR_CMDLINE:-${DEFAULT_CMDLINE}}"

CLEAN_BUILD=0
SKIP_KERNEL=0
WITH_MODULES=1
SYNC_DEFCONFIG=0

# Measured on stock OxygenOS 14 boot_b.img / vendor_boot_b.img (LE2123_14.0.0.1902):
# header_version=3 (override with --header-version 4 if needed), pagesize=4096,
# base=0x0, kernel_offset=0x8000, ramdisk_offset=0x1000000, tags_offset=0x100, dtb_offset=0x1f00000.
BOOT_HEADER_VERSION="${BOOT_HEADER_VERSION:-3}"
BOOT_PAGE_SIZE=4096
BOOT_BASE="0x00000000"
BOOT_KERNEL_OFFSET="0x00008000"
BOOT_RAMDISK_OFFSET="0x01000000"
BOOT_TAGS_OFFSET="0x00000100"
BOOT_DTB_OFFSET="0x01f00000"

usage() {
	cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Builds Image, Image.gz, modules, ${DTB_BASENAME}, boot.img, and vendor_boot.img
for the OnePlus 9 Pro 5G (LE2123, lemonadep, SM8350 / lahaina) into DIST_DIR.

Options:
  --clean                    Remove OUT_DIR and DIST_DIR before building
  --skip-kernel              Skip kernel/DTB make step (repackage existing OUT_DIR outputs)
  --sync-defconfig           Force re-applying DEFCONFIG before building kernel
  --no-modules               Skip building kernel modules
  --header-version 3|4       Android boot/vendor_boot header version (default: ${BOOT_HEADER_VERSION})
  --initramfs PATH           Use custom LZ4 cpio initramfs for boot.img
  --vendor-ramdisk PATH      Use custom LZ4 cpio vendor ramdisk for vendor_boot.img
  --kernel NAME              Kernel image to pack into boot.img: Image (default) or Image.gz
  --busybox PATH             Use an explicit aarch64 static busybox binary
  --dropbear PATH            Include a static aarch64 dropbear binary in initramfs for SSH
  --authorized-keys PATH     Install SSH authorized_keys into initramfs /root/.ssh/authorized_keys
  --out-dir PATH             Kbuild O= directory (default: ${REPO_ROOT}/out)
  --dist-dir PATH            Artifact output directory (default: <out-dir>/dist)
  -j, --jobs N               Parallel make jobs (default: nproc=${JOBS})
  -h, --help                 Show this help and exit

Environment overrides:
  OUT_DIR, DIST_DIR, JOBS, INITRAMFS, VENDOR_RAMDISK, BUSYBOX, DROPBEAR,
  SSH_AUTHORIZED_KEYS, CMDLINE, VENDOR_CMDLINE, BOOT_HEADER_VERSION,
  SOURCE_DATE_EPOCH, KBUILD_BUILD_TIMESTAMP, KBUILD_BUILD_VERSION,
  KBUILD_BUILD_USER, KBUILD_BUILD_HOST
EOF
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		--clean)
			CLEAN_BUILD=1
			shift
			;;
		--skip-kernel)
			SKIP_KERNEL=1
			shift
			;;
		--sync-defconfig)
			SYNC_DEFCONFIG=1
			shift
			;;
		--no-modules)
			WITH_MODULES=0
			shift
			;;
		--header-version)
			BOOT_HEADER_VERSION="$2"
			shift 2
			;;
		--initramfs)
			INITRAMFS="$2"
			shift 2
			;;
		--vendor-ramdisk)
			VENDOR_RAMDISK="$2"
			shift 2
			;;
		--kernel)
			KERNEL_IMAGE="$2"
			shift 2
			;;
		--busybox)
			BUSYBOX="$2"
			shift 2
			;;
		--dropbear)
			DROPBEAR="$2"
			shift 2
			;;
		--authorized-keys)
			SSH_AUTHORIZED_KEYS="$2"
			shift 2
			;;
		--out-dir)
			OUT_DIR="$2"
			shift 2
			;;
		--dist-dir)
			DIST_DIR="$2"
			shift 2
			;;
		-j|--jobs)
			JOBS="$2"
			shift 2
			;;
		-h|--help)
			usage
			exit 0
			;;
		*)
			echo "ERROR: unknown option: $1" >&2
			usage >&2
			exit 1
			;;
	esac
done

case "${BOOT_HEADER_VERSION}" in
	3|4) ;;
	*)
		echo "ERROR: --header-version must be 3 or 4 (got '${BOOT_HEADER_VERSION}')" >&2
		exit 1
		;;
esac

if [ -z "${DIST_DIR}" ]; then
	DIST_DIR="${OUT_DIR}/dist"
fi

require_tools() {
	local missing=0
	for tool in make clang ld.lld llvm-objcopy mkbootimg unpack_bootimg dtc python3 cpio gzip lz4 sha256sum find sort; do
		if ! command -v "${tool}" >/dev/null 2>&1; then
			echo "ERROR: required tool not found in PATH: ${tool}" >&2
			missing=1
		fi
	done
	if [ "${missing}" -ne 0 ]; then
		exit 1
	fi
}

setup_reproducibility_env() {
	export LC_ALL=C
	export TZ=UTC0

	if [ -z "${SOURCE_DATE_EPOCH:-}" ]; then
		SOURCE_DATE_EPOCH=1797000000
	fi
	export SOURCE_DATE_EPOCH

	if [ -z "${KBUILD_BUILD_TIMESTAMP:-}" ]; then
		KBUILD_BUILD_TIMESTAMP="$(date -u -d "@${SOURCE_DATE_EPOCH}" '+%a %b %d %H:%M:%S UTC %Y')"
	fi
	export KBUILD_BUILD_TIMESTAMP
	export KBUILD_BUILD_VERSION="${KBUILD_BUILD_VERSION:-1}"
	export KBUILD_BUILD_USER="${KBUILD_BUILD_USER:-omnipha}"
	export KBUILD_BUILD_HOST="${KBUILD_BUILD_HOST:-sm8350}"
}

build_deterministic_cpio() {
	local src_dir="$1"
	local out_file="$2"
	local include_root="$3"
	local comp="${4:-lz4}"

	find "${src_dir}" -exec touch -h -d "@${SOURCE_DATE_EPOCH}" {} +
	if [ "${include_root}" = "1" ]; then
		(
			cd "${src_dir}"
			find . -print0 | LC_ALL=C sort -z | \
				cpio --null --reproducible -o -H newc --owner=0:0 --quiet
		)
	else
		(
			cd "${src_dir}"
			find . -mindepth 1 -print0 | LC_ALL=C sort -z | \
				cpio --null --reproducible -o -H newc --owner=0:0 --quiet
		)
	fi | case "${comp}" in
		lz4) lz4 -l -9 -c > "${out_file}" ;;
		gzip) gzip -n -9 > "${out_file}" ;;
		*) echo "ERROR: unsupported cpio compressor: ${comp}" >&2; return 1 ;;
	esac
}

verify_busybox_aarch64() {
	local bb_path="$1"
	[ -f "${bb_path}" ] || { echo "ERROR: BUSYBOX not found: ${bb_path}" >&2; exit 1; }
	if command -v file >/dev/null 2>&1; then
		local bb_desc
		bb_desc="$(file -b "${bb_path}")"
		case "${bb_desc}" in
			*aarch64*|*ARM\ aarch64*) ;;
			*)
				echo "ERROR: BUSYBOX does not appear to be an aarch64 binary: ${bb_desc}" >&2
				exit 1
				;;
		esac
		case "${bb_desc}" in
			*statically\ linked*) ;;
			*)
				echo "ERROR: BUSYBOX must be statically linked for initramfs: ${bb_desc}" >&2
				exit 1
				;;
		esac
	fi
}

resolve_busybox_aarch64() {
	if [ -n "${BUSYBOX}" ]; then
		verify_busybox_aarch64 "${BUSYBOX}"
		printf '%s\n' "${BUSYBOX}"
		return 0
	fi

	local cached_bb="${OUT_DIR}/tools/busybox-aarch64"
	if [ -x "${cached_bb}" ]; then
		verify_busybox_aarch64 "${cached_bb}"
		printf '%s\n' "${cached_bb}"
		return 0
	fi

	for tool in apt-get ar tar; do
		if ! command -v "${tool}" >/dev/null 2>&1; then
			echo "ERROR: ${tool} is required to fetch busybox-static:arm64 (or pass --busybox PATH)" >&2
			exit 1
		fi
	done

	local fetch_dir="${TMP_DIR}/busybox-fetch"
	mkdir -p "${fetch_dir}" "${OUT_DIR}/tools"
	echo "Fetching busybox-static:arm64 via apt-get download..." >&2
	(
		cd "${fetch_dir}"
		apt-get download busybox-static:arm64 >/dev/null
		local deb_file
		deb_file="$(find . -maxdepth 1 -name 'busybox-static_*_arm64.deb' | head -n 1)"
		[ -n "${deb_file}" ] || { echo "ERROR: busybox-static arm64 .deb not downloaded" >&2; exit 1; }
		ar x "${deb_file}"
		local data_tar
		data_tar="$(find . -maxdepth 1 -name 'data.tar.*' | head -n 1)"
		[ -n "${data_tar}" ] || { echo "ERROR: data.tar.* missing from ${deb_file}" >&2; exit 1; }
		tar -xf "${data_tar}" ./usr/bin/busybox
	)

	local extracted_bb="${fetch_dir}/usr/bin/busybox"
	verify_busybox_aarch64 "${extracted_bb}"
	install -m 0755 "${extracted_bb}" "${cached_bb}"
	printf '%s\n' "${cached_bb}"
}

prepare_initramfs() {
	local out_cpio_lz4="$1"
	if [ -n "${INITRAMFS}" ]; then
		[ -f "${INITRAMFS}" ] || { echo "ERROR: INITRAMFS not found: ${INITRAMFS}" >&2; exit 1; }
		cp "${INITRAMFS}" "${out_cpio_lz4}"
		return 0
	fi

	local busybox_bin
	busybox_bin="$(resolve_busybox_aarch64)"

	local stage="${TMP_DIR}/initramfs_root"
	mkdir -p "${stage}/bin" "${stage}/sbin" "${stage}/dev" "${stage}/dev/pts" \
		"${stage}/etc" "${stage}/proc" "${stage}/root" "${stage}/run" \
		"${stage}/sys" "${stage}/tmp"
	chmod 0755 "${stage}" "${stage}/bin" "${stage}/sbin" "${stage}/dev" \
		"${stage}/dev/pts" "${stage}/etc" "${stage}/proc" "${stage}/root" \
		"${stage}/run" "${stage}/sys"
	chmod 1777 "${stage}/tmp"

	local gadget_src="${REPO_ROOT}/Documentation/oneplus-lemonadep/gadget-setup.sh"
	[ -f "${gadget_src}" ] || { echo "ERROR: missing ${gadget_src}" >&2; exit 1; }
	install -m 0755 "${gadget_src}" "${stage}/sbin/gadget-setup.sh"

	if [ -n "${DROPBEAR}" ]; then
		[ -f "${DROPBEAR}" ] || { echo "ERROR: DROPBEAR not found: ${DROPBEAR}" >&2; exit 1; }
		install -m 0755 "${DROPBEAR}" "${stage}/sbin/dropbear"
		cat <<'EOF' > "${stage}/etc/passwd"
root:x:0:0:root:/root:/bin/sh
EOF
		cat <<'EOF' > "${stage}/etc/group"
root:x:0:
EOF
		cat <<'EOF' > "${stage}/etc/shells"
/bin/sh
EOF
		if [ -n "${SSH_AUTHORIZED_KEYS}" ]; then
			[ -f "${SSH_AUTHORIZED_KEYS}" ] || { echo "ERROR: SSH_AUTHORIZED_KEYS not found: ${SSH_AUTHORIZED_KEYS}" >&2; exit 1; }
			mkdir -p "${stage}/root/.ssh"
			chmod 0700 "${stage}/root/.ssh"
			install -m 0600 "${SSH_AUTHORIZED_KEYS}" "${stage}/root/.ssh/authorized_keys"
		fi
	fi

	cat <<'EOF' > "${stage}/init"
#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
#
# Minimal BusyBox initramfs /init for OnePlus 9 Pro 5G (LE2123, lemonadep, SM8350).

export PATH=/sbin:/bin:/usr/sbin:/usr/bin
export HOME=/root
export TERM=vt100

mkdir -p /proc /sys /dev /dev/pts /run /tmp /root
mount -t proc proc /proc 2>/dev/null || true
mount -t sysfs sysfs /sys 2>/dev/null || true
mount -t devtmpfs devtmpfs /dev 2>/dev/null || true
mkdir -p /dev/pts /sys/fs/pstore
mount -t devpts devpts /dev/pts 2>/dev/null || true
mount -t pstore pstore /sys/fs/pstore 2>/dev/null || true
mount -t tmpfs tmpfs /run 2>/dev/null || true

log_msg() {
	echo "$*" > /dev/kmsg 2>/dev/null || true
	if [ -c /dev/tty0 ]; then
		echo "$*" > /dev/tty0 2>/dev/null || true
	fi
}

log_msg "initramfs: mounted /proc /sys /dev /dev/pts"

mkdir -p /run/pstore
for f in /sys/fs/pstore/*; do
	[ -e "$f" ] || continue
	cp "$f" /run/pstore/ 2>/dev/null || true
	sz=$(wc -c < "$f" 2>/dev/null || echo 0)
	log_msg "initramfs: pstore file ${f##*/} (${sz} B)"
done

if /sbin/gadget-setup.sh; then
	log_msg "initramfs: usb gadget bound OK"
else
	log_msg "initramfs: gadget-setup failed (no UDC or configfs error)"
fi

if [ -x /sbin/dropbear ]; then
	mkdir -p /etc/dropbear
	/sbin/dropbear -R -B -E -p 172.16.42.1:22 >/run/dropbear.log 2>&1 || true
	log_msg "initramfs: dropbear started on 172.16.42.1:22"
fi

waited=0
while [ ! -c /dev/ttyGS0 ] && [ "${waited}" -lt 5 ]; do
	sleep 1
	waited=$((waited + 1))
done

if [ -c /dev/ttyGS0 ]; then
	log_msg "initramfs: starting shell on /dev/ttyGS0"
	while :; do
		setsid /bin/sh -c 'exec /bin/sh </dev/ttyGS0 >/dev/ttyGS0 2>&1' || sleep 1
	done
fi

log_msg "initramfs: /dev/ttyGS0 unavailable; falling back to /dev/tty0 shell"
if [ -c /dev/tty0 ]; then
	while :; do
		setsid /bin/sh -c 'exec /bin/sh </dev/tty0 >/dev/tty0 2>&1' || sleep 5
	done
fi

while :; do
	sleep 60
done
EOF
	chmod 0755 "${stage}/init"

	install -m 0755 "${busybox_bin}" "${stage}/bin/busybox"
	for applet in \
		sh ash \
		mount umount mountpoint mkdir rmdir mdev switch_root chroot losetup \
		setsid cttyhack stty tty \
		cat ls cp mv rm ln chmod chown touch stat readlink realpath \
		grep sed awk cut tr sort uniq head tail tee wc find xargs \
		echo printf true false test '[' \
		sleep usleep date uname id env pwd basename dirname seq \
		dmesg ps top kill df du free sync hexdump strings vi less more \
		ip ifconfig ping route netstat httpd wget nc dd sha256sum \
		tar gzip gunzip zcat reboot poweroff halt
	do
		ln -s busybox "${stage}/bin/${applet}"
	done

	build_deterministic_cpio "${stage}" "${out_cpio_lz4}" 1 lz4
}

prepare_vendor_ramdisk() {
	local out_cpio_lz4="$1"
	if [ -n "${VENDOR_RAMDISK}" ]; then
		[ -f "${VENDOR_RAMDISK}" ] || { echo "ERROR: VENDOR_RAMDISK not found: ${VENDOR_RAMDISK}" >&2; exit 1; }
		cp "${VENDOR_RAMDISK}" "${out_cpio_lz4}"
		return 0
	fi

	local stage="${TMP_DIR}/vendor_ramdisk_root"
	mkdir -p "${stage}"
	build_deterministic_cpio "${stage}" "${out_cpio_lz4}" 0 lz4
}

verify_images() {
	local boot_img="$1"
	local vendor_boot_img="$2"
	local expected_kernel="$3"
	local expected_dtb="$4"

	local v_boot="${TMP_DIR}/verify_boot"
	local v_vboot="${TMP_DIR}/verify_vendor_boot"
	mkdir -p "${v_boot}" "${v_vboot}"

	unpack_bootimg --boot_img "${boot_img}" --out "${v_boot}" > "${v_boot}/info.txt"
	grep -qx "boot magic: ANDROID!" "${v_boot}/info.txt" || {
		echo "ERROR: boot.img missing ANDROID! magic" >&2; exit 1;
	}
	grep -qx "boot image header version: ${BOOT_HEADER_VERSION}" "${v_boot}/info.txt" || {
		echo "ERROR: boot.img header version is not ${BOOT_HEADER_VERSION}" >&2; exit 1;
	}
	cmp -s "${expected_kernel}" "${v_boot}/kernel" || {
		echo "ERROR: unpacked boot.img kernel does not match ${expected_kernel}" >&2; exit 1;
	}

	unpack_bootimg --boot_img "${vendor_boot_img}" --out "${v_vboot}" > "${v_vboot}/info.txt"
	grep -qx "boot magic: VNDRBOOT" "${v_vboot}/info.txt" || {
		echo "ERROR: vendor_boot.img missing VNDRBOOT magic" >&2; exit 1;
	}
	grep -qx "vendor boot image header version: ${BOOT_HEADER_VERSION}" "${v_vboot}/info.txt" || {
		echo "ERROR: vendor_boot.img header version is not ${BOOT_HEADER_VERSION}" >&2; exit 1;
	}
	cmp -s "${expected_dtb}" "${v_vboot}/dtb" || {
		echo "ERROR: unpacked vendor_boot.img dtb does not match ${expected_dtb}" >&2; exit 1;
	}
}

require_tools
setup_reproducibility_env

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/build-lemonadep.XXXXXX")"
trap 'rm -rf "${TMP_DIR}"' EXIT

if [ "${CLEAN_BUILD}" -eq 1 ]; then
	rm -rf "${OUT_DIR}" "${DIST_DIR}"
fi

if [ "${SKIP_KERNEL}" -eq 0 ]; then
	defconfig_path="${REPO_ROOT}/arch/arm64/configs/${DEFCONFIG}"
	defconfig_sha="$(sha256sum "${defconfig_path}" | awk '{print $1}')"
	stamp_file="${OUT_DIR}/.${DEFCONFIG}.sha256"

	if [ "${SYNC_DEFCONFIG}" -eq 1 ] || [ ! -f "${OUT_DIR}/.config" ] || [ ! -f "${stamp_file}" ] || [ "$(cat "${stamp_file}")" != "${defconfig_sha}" ]; then
		make -j"${JOBS}" -C "${REPO_ROOT}" O="${OUT_DIR}" ARCH=arm64 LLVM=1 "${DEFCONFIG}"
		make -C "${REPO_ROOT}" O="${OUT_DIR}" ARCH=arm64 LLVM=1 olddefconfig
		printf '%s\n' "${defconfig_sha}" > "${stamp_file}"
	fi

	targets=(Image Image.gz dtbs)
	if [ "${WITH_MODULES}" -eq 1 ]; then
		targets+=(modules)
	fi
	make -j"${JOBS}" -C "${REPO_ROOT}" O="${OUT_DIR}" ARCH=arm64 LLVM=1 "${targets[@]}"
fi

IMAGE_RAW="${OUT_DIR}/arch/arm64/boot/Image"
IMAGE_GZ="${OUT_DIR}/arch/arm64/boot/Image.gz"
DTB_IMG="${OUT_DIR}/arch/arm64/boot/dts/${DTB_REL}"

for f in "${IMAGE_RAW}" "${IMAGE_GZ}" "${DTB_IMG}"; do
	[ -f "${f}" ] || { echo "ERROR: expected build output missing: ${f}" >&2; exit 1; }
done

mkdir -p "${DIST_DIR}"
cp "${IMAGE_RAW}" "${DIST_DIR}/Image"
cp "${IMAGE_GZ}" "${DIST_DIR}/Image.gz"
cp "${DTB_IMG}" "${DIST_DIR}/${DTB_BASENAME}"

prepare_initramfs "${DIST_DIR}/initramfs.cpio.lz4"
prepare_vendor_ramdisk "${DIST_DIR}/vendor_ramdisk.cpio.lz4"

case "${KERNEL_IMAGE}" in
	Image|Image.gz) ;;
	*)
		echo "ERROR: --kernel must be 'Image' or 'Image.gz' (got '${KERNEL_IMAGE}')" >&2
		exit 1
		;;
esac

mkbootimg \
	--header_version "${BOOT_HEADER_VERSION}" \
	--kernel "${DIST_DIR}/${KERNEL_IMAGE}" \
	--ramdisk "${DIST_DIR}/initramfs.cpio.lz4" \
	--cmdline "${CMDLINE}" \
	--output "${DIST_DIR}/boot.img"

mkbootimg \
	--header_version "${BOOT_HEADER_VERSION}" \
	--pagesize "${BOOT_PAGE_SIZE}" \
	--base "${BOOT_BASE}" \
	--kernel_offset "${BOOT_KERNEL_OFFSET}" \
	--ramdisk_offset "${BOOT_RAMDISK_OFFSET}" \
	--tags_offset "${BOOT_TAGS_OFFSET}" \
	--dtb_offset "${BOOT_DTB_OFFSET}" \
	--dtb "${DIST_DIR}/${DTB_BASENAME}" \
	--vendor_cmdline "${VENDOR_CMDLINE}" \
	--vendor_ramdisk "${DIST_DIR}/vendor_ramdisk.cpio.lz4" \
	--vendor_boot "${DIST_DIR}/vendor_boot.img"

verify_images "${DIST_DIR}/boot.img" "${DIST_DIR}/vendor_boot.img" \
	"${DIST_DIR}/${KERNEL_IMAGE}" "${DIST_DIR}/${DTB_BASENAME}"

MANIFEST_FILES=(
	Image
	Image.gz
	"${DTB_BASENAME}"
	initramfs.cpio.lz4
	vendor_ramdisk.cpio.lz4
	boot.img
	vendor_boot.img
)

(
	cd "${DIST_DIR}"
	sha256sum "${MANIFEST_FILES[@]}" > SHA256SUMS
	sha256sum -c SHA256SUMS >/dev/null
)

echo "Build and Boot Image v${BOOT_HEADER_VERSION} verification succeeded."
echo "Artifacts in: ${DIST_DIR}"
cat "${DIST_DIR}/SHA256SUMS"
