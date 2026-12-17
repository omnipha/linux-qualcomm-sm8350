#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-3-Clause
# Build a persistent Debian 13 (trixie) arm64 rootfs image with the Omnipha
# UI stack (deck, keel, rudder) for Xiaomi Mi 11 (M2011K2G, venus, SM8350).
#
# Never installs upstream Debian phosh, phoc, squeekboard, or phosh-osk-stevia.

set -euo pipefail
umask 0022
export PATH="/usr/sbin:/sbin:/usr/bin:/bin:${PATH}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"

SUITE="${VENUS_DEBIAN_SUITE:-trixie}"
MIRROR="${VENUS_DEBIAN_MIRROR:-http://deb.debian.org/debian}"
HOSTNAME_VAL="${VENUS_HOSTNAME:-venus}"
TIMEZONE_VAL="${VENUS_TIMEZONE:-UTC}"
OMNIPHA_USER="${VENUS_USER:-user}"
DEBS_DIR="${VENUS_OMNIPHA_DEBS_DIR:-${HOME}/phone-second-life-data/mb011/build/omnipha-debs-v16}"
KERNEL_OUT="${OUT_DIR:-${REPO_ROOT}/out}"
SSC_DEBS_DIR="${VENUS_SSC_DEBS_DIR:-${KERNEL_OUT}/venus-ssc-debs}"
BUILD_DIR="${VENUS_ROOTFS_BUILD_DIR:-${KERNEL_OUT}/rootfs-venus}"
DIST_DIR="${DIST_DIR:-${KERNEL_OUT}/dist-venus}"
ROOTFS_SIZE="${VENUS_ROOTFS_SIZE:-4096M}"
AUTHKEYS_SRC="${VENUS_AUTHKEYS:-}"
INSTALL_MODULES=1
BUILD_TAR=0

usage() {
	cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Builds a persistent Debian ${SUITE} arm64 rootfs with deck, keel, and rudder
for Xiaomi Mi 11 (venus), producing ext4 + Android sparse (.simg) images in
BUILD_DIR (${BUILD_DIR}).

Options:
  --debs-dir PATH         Directory containing Omnipha .deb packages
  --ssc-debs-dir PATH     Directory containing libssc2 + iio-sensor-proxy .deb packages
  --authorized-keys PATH  SSH public key installed for root and ${OMNIPHA_USER}
  --out-dir PATH          Kernel Kbuild O= directory (default: ${KERNEL_OUT})
  --build-dir PATH        Rootfs output directory (default: ${BUILD_DIR})
  --dist-dir PATH         Optional boot.img/vendor_boot.img directory for /boot
  --size SIZE             ext4 image size before resize2fs (default: ${ROOTFS_SIZE})
  --no-modules            Skip installing kernel modules from --out-dir
  --tar                   Also emit venus-debian-${SUITE}-arm64.tar.gz
  -h, --help              Show this help and exit
EOF
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		--debs-dir) DEBS_DIR="$2"; shift 2 ;;
		--ssc-debs-dir) SSC_DEBS_DIR="$2"; shift 2 ;;
		--authorized-keys) AUTHKEYS_SRC="$2"; shift 2 ;;
		--out-dir) KERNEL_OUT="$2"; SSC_DEBS_DIR="${VENUS_SSC_DEBS_DIR:-${KERNEL_OUT}/venus-ssc-debs}"; BUILD_DIR="${KERNEL_OUT}/rootfs-venus"; DIST_DIR="${KERNEL_OUT}/dist-venus"; shift 2 ;;
		--build-dir) BUILD_DIR="$2"; shift 2 ;;
		--dist-dir) DIST_DIR="$2"; shift 2 ;;
		--size) ROOTFS_SIZE="$2"; shift 2 ;;
		--no-modules) INSTALL_MODULES=0; shift ;;
		--tar) BUILD_TAR=1; shift ;;
		-h|--help) usage; exit 0 ;;
		*) echo "ERROR: unknown option: $1" >&2; usage >&2; exit 1 ;;
	esac
done

LOG="${BUILD_DIR}/build-venus-rootfs.log"
OUT_EXT4="${BUILD_DIR}/venus-rootfs.ext4"
OUT_SIMG="${BUILD_DIR}/venus-rootfs.simg"
OUT_TAR="${BUILD_DIR}/venus-debian-${SUITE}-arm64.tar.gz"
PKG_LIST="${BUILD_DIR}/venus-debian-${SUITE}-arm64.packages.txt"

die() {
	echo "ERROR: $*" >&2
	exit 1
}

resolve_authkeys() {
	if [ -n "${AUTHKEYS_SRC}" ] && [ -s "${AUTHKEYS_SRC}" ]; then
		return 0
	fi
	for cand in "${HOME}/.ssh/id_ed25519.pub" "${HOME}/.ssh/id_rsa.pub" "${HOME}/.ssh/authorized_keys"; do
		if [ -s "${cand}" ]; then
			AUTHKEYS_SRC="${cand}"
			return 0
		fi
	done
	die "no SSH public key file found (pass --authorized-keys PATH)"
}

check_host_tools() {
	for cmd in mmdebstrap dpkg-deb chroot tar sha256sum mke2fs e2fsck img2simg clang ld.lld aarch64-linux-gnu-gcc readelf; do
		command -v "${cmd}" >/dev/null 2>&1 || die "missing host command: ${cmd}"
	done
	sudo -n true 2>/dev/null || die "passwordless sudo (sudo -n) is required for mmdebstrap chroot"
	[ -d "${DEBS_DIR}" ] || die "Omnipha deb directory not found: ${DEBS_DIR}"
}

collect_omnipha_debs() {
	OMNIPHA_DEBS=()
	for pkg in keel rudder rudder-common deck deck-common deck-mobile-tweaks deck-plugins; do
		local match
		match="$(find "${DEBS_DIR}" -maxdepth 1 -type f -name "${pkg}_*.deb" ! -name '*-dbgsym_*.deb' | sort -V | tail -n1 || true)"
		[ -n "${match}" ] && [ -r "${match}" ] || die "missing .deb for '${pkg}' in ${DEBS_DIR}"
		OMNIPHA_DEBS+=("${match}")
	done

	local libssc_deb iio_deb
	libssc_deb="$(find "${SSC_DEBS_DIR}" -maxdepth 1 -type f -name 'libssc2_*.deb' 2>/dev/null | sort -V | tail -n1 || true)"
	iio_deb="$(find "${SSC_DEBS_DIR}" -maxdepth 1 -type f -name 'iio-sensor-proxy_*.deb' 2>/dev/null | sort -V | tail -n1 || true)"
	if [ -z "${libssc_deb}" ] || [ -z "${iio_deb}" ]; then
		"${SCRIPT_DIR}/build-venus-ssc-debs.sh" --out-dir "${SSC_DEBS_DIR}" >>"${LOG}" 2>&1
		libssc_deb="$(find "${SSC_DEBS_DIR}" -maxdepth 1 -type f -name 'libssc2_*.deb' | sort -V | tail -n1 || true)"
		iio_deb="$(find "${SSC_DEBS_DIR}" -maxdepth 1 -type f -name 'iio-sensor-proxy_*.deb' | sort -V | tail -n1 || true)"
	fi
	[ -n "${libssc_deb}" ] && [ -r "${libssc_deb}" ] || die "missing libssc2 .deb in ${SSC_DEBS_DIR}"
	[ -n "${iio_deb}" ] && [ -r "${iio_deb}" ] || die "missing iio-sensor-proxy .deb in ${SSC_DEBS_DIR}"
	OMNIPHA_DEBS+=("${libssc_deb}" "${iio_deb}")
}

STAGE_ROOT=""
cleanup() {
	set +e
	if [ -n "${STAGE_ROOT}" ] && [ -d "${STAGE_ROOT}" ]; then
		sudo -n umount -R "${STAGE_ROOT}/dev" >/dev/null 2>&1 || true
		sudo -n umount "${STAGE_ROOT}/sys" >/dev/null 2>&1 || true
		sudo -n umount "${STAGE_ROOT}/proc" >/dev/null 2>&1 || true
		sudo -n rm -rf "${STAGE_ROOT}" >/dev/null 2>&1 || true
	fi
}
trap cleanup EXIT

configure_base_system() {
	local root="$1"

	echo "${HOSTNAME_VAL}" | sudo -n tee "${root}/etc/hostname" >/dev/null
	if [ -e "${root}/usr/share/zoneinfo/${TIMEZONE_VAL}" ]; then
		sudo -n ln -sf "/usr/share/zoneinfo/${TIMEZONE_VAL}" "${root}/etc/localtime"
		echo "${TIMEZONE_VAL}" | sudo -n tee "${root}/etc/timezone" >/dev/null
	fi
	sudo -n tee "${root}/etc/hosts" >/dev/null <<EOF
127.0.0.1	localhost
127.0.1.1	${HOSTNAME_VAL}
::1		localhost ip6-localhost ip6-loopback
EOF
	sudo -n tee "${root}/etc/fstab" >/dev/null <<'EOF'
PARTLABEL=userdata	/	ext4	defaults,noatime	0	1
EOF
	if [ ! -s "${root}/etc/machine-id" ]; then
		tr -d '-' </proc/sys/kernel/random/uuid | sudo -n tee "${root}/etc/machine-id" >/dev/null
		sudo -n chmod 0444 "${root}/etc/machine-id"
	fi

	if ! sudo -n chroot "${root}" id -u "${OMNIPHA_USER}" >/dev/null 2>&1; then
		sudo -n chroot "${root}" useradd -m -u 1000 -s /bin/bash \
			-G tty,dialout,sudo,audio,video,plugdev,systemd-journal,input,render,netdev,bluetooth \
			"${OMNIPHA_USER}" >>"${LOG}" 2>&1
	fi
	sudo -n chroot "${root}" passwd -l root >>"${LOG}" 2>&1 || true
	sudo -n chroot "${root}" passwd -d "${OMNIPHA_USER}" >>"${LOG}" 2>&1 || true

	sudo -n mkdir -p "${root}/etc/sudoers.d"
	echo "${OMNIPHA_USER} ALL=(ALL:ALL) NOPASSWD: ALL" | sudo -n tee "${root}/etc/sudoers.d/90-${OMNIPHA_USER}" >/dev/null
	sudo -n chmod 0440 "${root}/etc/sudoers.d/90-${OMNIPHA_USER}"

	sudo -n mkdir -p "${root}/root/.ssh" "${root}/home/${OMNIPHA_USER}/.ssh"
	sudo -n cp "${AUTHKEYS_SRC}" "${root}/root/.ssh/authorized_keys"
	sudo -n cp "${AUTHKEYS_SRC}" "${root}/home/${OMNIPHA_USER}/.ssh/authorized_keys"
	sudo -n chmod 0700 "${root}/root/.ssh" "${root}/home/${OMNIPHA_USER}/.ssh"
	sudo -n chmod 0600 "${root}/root/.ssh/authorized_keys" "${root}/home/${OMNIPHA_USER}/.ssh/authorized_keys"
	sudo -n chown -R 0:0 "${root}/root/.ssh"
	sudo -n chown -R 1000:1000 "${root}/home/${OMNIPHA_USER}/.ssh"
}

install_omnipha_stack() {
	local root="$1"
	local restore_resolv=0

	sudo -n rm -rf "${root}/tmp/omnipha-debs"
	sudo -n mkdir -p "${root}/tmp/omnipha-debs"
	sudo -n cp "${OMNIPHA_DEBS[@]}" "${root}/tmp/omnipha-debs/"
	sudo -n chmod 0644 "${root}/tmp/omnipha-debs"/*.deb

	if [ ! -s "${root}/etc/resolv.conf" ] && [ -r /etc/resolv.conf ]; then
		sudo -n cp -L /etc/resolv.conf "${root}/etc/resolv.conf"
		restore_resolv=1
	fi

	sudo -n mount -t proc proc "${root}/proc"
	sudo -n mount -t sysfs sys "${root}/sys"
	sudo -n mount --bind /dev "${root}/dev"

	sudo -n chroot "${root}" apt-get update >>"${LOG}" 2>&1
	sudo -n chroot "${root}" /bin/sh -c \
		'DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends /tmp/omnipha-debs/*.deb' >>"${LOG}" 2>&1
	sudo -n chroot "${root}" apt-get clean >>"${LOG}" 2>&1 || true

	sudo -n umount -R "${root}/dev"
	sudo -n umount "${root}/sys"
	sudo -n umount "${root}/proc"
	if [ "${restore_resolv}" -eq 1 ]; then
		sudo -n rm -f "${root}/etc/resolv.conf"
	fi
	sudo -n rm -rf "${root}/tmp/omnipha-debs"
}

install_venus_overlays_and_modules() {
	local root="$1"
	local rb_tmp ssc_tmp

	sudo -n "${SCRIPT_DIR}/venus-rootfs-sync" --root "${root}" --src "${SCRIPT_DIR}"
	sudo -n "${SCRIPT_DIR}/build-venus-sensors.sh" --root "${root}" >>"${LOG}" 2>&1
	sudo -n touch "${root}/var/lib/systemd/linger/${OMNIPHA_USER}"
	sudo -n chroot "${root}" dconf update >>"${LOG}" 2>&1
	sudo -n chroot "${root}" systemctl disable getty@tty1.service >>"${LOG}" 2>&1 || true

	rb_tmp="$(mktemp "${BUILD_DIR}/reboot-bootloader.XXXXXX")"
	clang --target=aarch64-linux-gnu -fuse-ld=lld -nostdlib -static -Os \
		-Wl,--build-id=none "${REPO_ROOT}/tools/lemonadep_reboot_bootloader.c" -o "${rb_tmp}"
	sudo -n install -m 0755 "${rb_tmp}" "${root}/sbin/reboot-bootloader"
	rm -f "${rb_tmp}"

	ssc_tmp="$(mktemp "${BUILD_DIR}/venus-ssc-probe.XXXXXX")"
	aarch64-linux-gnu-gcc -static -O2 -Wall -Wextra -Werror \
		"${REPO_ROOT}/tools/venus_ssc_probe.c" -o "${ssc_tmp}"
	sudo -n install -d -m 0755 "${root}/usr/local/bin"
	sudo -n install -m 0755 "${ssc_tmp}" "${root}/usr/local/bin/venus-ssc-probe"
	rm -f "${ssc_tmp}"

	if [ "${INSTALL_MODULES}" -eq 1 ] && [ -f "${KERNEL_OUT}/.config" ]; then
		local krel
		krel="$(make -s -C "${REPO_ROOT}" O="${KERNEL_OUT}" ARCH=arm64 LLVM=1 kernelrelease)"
		sudo -n make -C "${REPO_ROOT}" O="${KERNEL_OUT}" ARCH=arm64 LLVM=1 \
			INSTALL_MOD_PATH="${root}" modules_install >>"${LOG}" 2>&1
		sudo -n rm -f "${root}/lib/modules/${krel}/build" "${root}/lib/modules/${krel}/source"
		sudo -n chroot "${root}" depmod -a "${krel}" >>"${LOG}" 2>&1
		# Ensure /usr/lib and /usr/lib/modules keep strict 0755 root:root ownership.
		sudo -n chown 0:0 "${root}/usr/lib" "${root}/usr/lib/modules"
		sudo -n chmod 0755 "${root}/usr/lib" "${root}/usr/lib/modules"
	fi

	if [ -f "${DIST_DIR}/boot.img" ]; then
		sudo -n mkdir -p "${root}/boot"
		sudo -n install -m 0644 "${DIST_DIR}/boot.img" "${root}/boot/boot.img"
		if [ -f "${DIST_DIR}/vendor_boot.img" ]; then
			sudo -n install -m 0644 "${DIST_DIR}/vendor_boot.img" "${root}/boot/vendor_boot.img"
		fi
		(
			cd "${root}/boot"
			sudo -n sh -c 'sha256sum boot.img vendor_boot.img 2>/dev/null > SHA256SUMS' || true
		)
	fi
}

verify_rootfs_contract() {
	local root="$1"

	sudo -n chroot "${root}" dpkg-query -W -f='${Package}\t${Version}\n' | sort > "${PKG_LIST}"
	for forbidden in phosh phoc squeekboard phosh-osk-stevia; do
		if grep -q "^${forbidden}	" "${PKG_LIST}"; then
			die "forbidden upstream package installed: ${forbidden}"
		fi
	done
	for required in \
		keel deck deck-common deck-mobile-tweaks deck-plugins rudder rudder-common \
		openssh-server systemd seatd sudo kbd \
		mesa-vulkan-drivers vulkan-tools hexagonrpcd libssc2 iio-sensor-proxy; do
		grep -q "^${required}	" "${PKG_LIST}" || die "required package missing: ${required}"
	done
	for bin in \
		usr/bin/keel \
		usr/bin/deck-session \
		usr/libexec/deck \
		usr/bin/rudder \
		usr/bin/chvt \
		usr/bin/sudo \
		usr/bin/vulkaninfo \
		usr/bin/hexagonrpcd \
		usr/libexec/hexagonrpc/hexagonrpcd \
		usr/bin/monitor-sensor \
		usr/bin/ssccli \
		usr/libexec/iio-sensor-proxy \
		sbin/init \
		sbin/reboot-bootloader \
		usr/local/sbin/venus-early-setup \
		usr/local/sbin/venus-watchdog \
		usr/local/sbin/venus-boot-ok \
		usr/local/sbin/venus-reboot-fastboot \
		usr/local/sbin/venus-kernel-update \
		usr/local/sbin/venus-ufs-verify \
		usr/local/sbin/venus-rootfs-sync \
		usr/local/sbin/gadget-setup.sh \
		usr/local/bin/venus-ssc-probe; do
		sudo -n test -x "${root}/${bin}" || die "missing executable in rootfs: /${bin}"
	done
	if command -v qemu-aarch64 >/dev/null 2>&1; then
		qemu-aarch64 "${root}/usr/local/bin/venus-ssc-probe" --self-test >>"${LOG}" 2>&1 || die "venus-ssc-probe self-test failed"
	fi
	sudo -n test -s "${root}/usr/share/vulkan/icd.d/freedreno_icd.json" || die "missing freedreno Vulkan ICD JSON"
	sudo -n test -s "${root}/usr/lib/aarch64-linux-gnu/libvulkan_freedreno.so" || die "missing freedreno Vulkan ICD library"
	sudo -n test -f "${root}/usr/lib/systemd/system/hexagonrpcd.service" || die "missing hexagonrpcd.service"
	sudo -n test -f "${root}/usr/lib/systemd/system/iio-sensor-proxy.service" || die "missing iio-sensor-proxy.service"
	sudo -n grep -q 'AF_QIPCRTR' "${root}/usr/lib/systemd/system/iio-sensor-proxy.service" || die "iio-sensor-proxy.service missing AF_QIPCRTR"
	sudo -n readelf -d "${root}/usr/libexec/iio-sensor-proxy" | grep -q 'libssc\.so\.2' || die "iio-sensor-proxy is not linked against libssc.so.2"
	sudo -n test -s "${root}/etc/systemd/system/iio-sensor-proxy.service.d/10-venus-ssc.conf" || die "missing iio-sensor-proxy.service.d/10-venus-ssc.conf"
	sudo -n grep -q 'AF_QIPCRTR' "${root}/etc/systemd/system/iio-sensor-proxy.service.d/10-venus-ssc.conf" || die "10-venus-ssc.conf missing AF_QIPCRTR"
	sudo -n grep -q 'ssc-accel' "${root}/etc/udev/rules.d/81-venus-iio-sensor-proxy.rules" || die "81-venus-iio-sensor-proxy.rules missing ssc-accel"
	sudo -n test -f "${root}/etc/systemd/system/hexagonrpcd.service.d/override.conf" || die "missing hexagonrpcd.service.d/override.conf"
	sudo -n test -L "${root}/etc/systemd/system/default.target.wants/hexagonrpcd.service" || die "hexagonrpcd.service not enabled in default.target.wants"
	sudo -n test -d "${root}/var/lib/venus/sensors" || die "missing /var/lib/venus/sensors"
	sudo -n test -s "${root}/var/lib/venus/sensors/sensors/sns_reg.conf" || die "missing /var/lib/venus/sensors/sensors/sns_reg.conf"
	sudo -n test -d "${root}/var/lib/venus/sensors/sensors/config" || die "missing /var/lib/venus/sensors/sensors/config"
	sudo -n test -d "${root}/var/lib/venus/sensors/sensors/registry" || die "missing /var/lib/venus/sensors/sensors/registry"
	sudo -n test -d "${root}/var/lib/venus/sensors/socinfo" || die "missing /var/lib/venus/sensors/socinfo"
	while IFS= read -r link; do
		local target
		target="$(sudo -n readlink "${link}")"
		case "${target}" in
			/dev/null) ;;
			/*) sudo -n test -e "${root}${target}" || die "broken systemd wants symlink: ${link#${root}} -> ${target}" ;;
			*) sudo -n test -e "$(dirname "${link}")/${target}" || die "broken systemd wants symlink: ${link#${root}} -> ${target}" ;;
		esac
	done < <(sudo -n find "${root}/etc/systemd/system" -path '*.wants/*' -type l)
	sudo -n test -s "${root}/root/.ssh/authorized_keys" || die "missing /root/.ssh/authorized_keys"
	sudo -n test -s "${root}/home/${OMNIPHA_USER}/.ssh/authorized_keys" || die "missing /home/${OMNIPHA_USER}/.ssh/authorized_keys"
	sudo -n test -f "${root}/etc/sudoers.d/90-${OMNIPHA_USER}" || die "missing sudoers drop-in"
	[ "$(sudo -n stat -c '%a %u:%g' "${root}/usr/lib")" = "755 0:0" ] || die "/usr/lib permissions corrupted"
	if sudo -n test -d "${root}/usr/lib/modules"; then
		[ "$(sudo -n stat -c '%a %u:%g' "${root}/usr/lib/modules")" = "755 0:0" ] || die "/usr/lib/modules permissions corrupted"
	fi
}

main() {
	if ! command -v clang >/dev/null 2>&1 && [ -x /usr/lib/llvm-17/bin/clang ]; then
		PATH="/usr/lib/llvm-17/bin:${PATH}"
		export PATH
	fi

	mkdir -p "${BUILD_DIR}"
	: > "${LOG}"
	resolve_authkeys
	check_host_tools
	collect_omnipha_debs

	STAGE_ROOT="$(sudo -n mktemp -d "${BUILD_DIR}/stage-debian.XXXXXX")"

	local pkgs=(
		systemd systemd-sysv udev dbus-broker dbus-user-session dconf-cli
		sudo openssh-server ca-certificates curl nano less procps psmisc iproute2 e2fsprogs gdisk dosfstools parted python3 libglib2.0-bin libcap2-bin kmod kbd
		seatd polkitd upower gnome-session-bin gnome-session-common gnome-settings-daemon librsvg2-common gnome-backgrounds desktop-file-utils
		libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 gstreamer1.0-plugins-base gsettings-desktop-schemas mutter-common feedbackd
		gnome-console libgl1-mesa-dri libegl-mesa0 libgbm1 libgles2 mesa-utils-bin mesa-vulkan-drivers vulkan-tools libinput-bin libinput-tools evtest grim slurp wlr-randr
		network-manager wpasupplicant iw wireless-regdb bluez rfkill systemd-timesyncd
		rmtfs tqftpserv qrtr-tools libqmi-utils libprotobuf-c1 libqrtr-glib0 modemmanager gnss-share hexagonrpcd iio-sensor-proxy
		alsa-utils alsa-ucm-conf i2c-tools v4l-utils
		fonts-dejavu-core fonts-lato fonts-noto-core adwaita-icon-theme hunspell-en-us
	)
	local pkg_csv
	pkg_csv="$(IFS=,; echo "${pkgs[*]}")"

	echo "=== mmdebstrap ${SUITE} arm64 ===" | tee -a "${LOG}"
	sudo -n mmdebstrap --mode=sudo --architectures=arm64 --variant=minbase \
		--components="main,non-free-firmware" --include="${pkg_csv}" \
		"${SUITE}" "${STAGE_ROOT}" "${MIRROR}" >>"${LOG}" 2>&1

	echo "=== configure base system + install Omnipha .debs ===" | tee -a "${LOG}"
	configure_base_system "${STAGE_ROOT}"
	install_omnipha_stack "${STAGE_ROOT}"
	install_venus_overlays_and_modules "${STAGE_ROOT}"
	verify_rootfs_contract "${STAGE_ROOT}"

	if [ "${BUILD_TAR}" -eq 1 ]; then
		echo "=== pack tarball ${OUT_TAR} ===" | tee -a "${LOG}"
		sudo -n tar --numeric-owner -czf "${OUT_TAR}" -C "${STAGE_ROOT}" .
		sudo -n chown "$(id -u):$(id -g)" "${OUT_TAR}"
	fi

	echo "=== build ext4 image ${OUT_EXT4} (${ROOTFS_SIZE}) ===" | tee -a "${LOG}"
	rm -f "${OUT_EXT4}" "${OUT_SIMG}"
	truncate -s "${ROOTFS_SIZE}" "${OUT_EXT4}"
	sudo -n /sbin/mke2fs -t ext4 -L venus-root -d "${STAGE_ROOT}" "${OUT_EXT4}" >>"${LOG}" 2>&1
	/sbin/e2fsck -fy "${OUT_EXT4}" >>"${LOG}" 2>&1 || [ "$?" -le 1 ]
	img2simg "${OUT_EXT4}" "${OUT_SIMG}"

	local sum_targets=("$(basename "${OUT_EXT4}")" "$(basename "${OUT_SIMG}")" "$(basename "${PKG_LIST}")")
	[ -f "${OUT_TAR}" ] && sum_targets+=("$(basename "${OUT_TAR}")")
	(
		cd "${BUILD_DIR}"
		sha256sum "${sum_targets[@]}" > SHA256SUMS
	)
	echo "Venus rootfs build succeeded:"
	cat "${BUILD_DIR}/SHA256SUMS"
}

main "$@"
