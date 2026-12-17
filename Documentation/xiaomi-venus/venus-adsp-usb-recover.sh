#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
#
# Recover USB-C composite gadget (a600000.usb / 88e3000.phy-ml) after stock
# ADSP charger_pd startup runs PM8350B BC1.2/APSD detection on USB D+/D-.
#
# Rebinding the dwc3 core (a600000.usb) runs dwc3_phy_exit() -> phy_exit()
# (asserting GCC_QUSB2PHY_PRIM_BCR) followed by phy_init() + dwc3_core_init(),
# restoring USB-C gadget enumeration (1d6b:0104) on usb0 (172.16.42.1/24).

set -eu

PATH="${PATH}:/usr/sbin:/sbin"
GADGET_NAME="${GADGET_NAME:-venus}"
UDC_DEV="${UDC_DEV:-a600000.usb}"
GADGET_IP="${GADGET_IP:-172.16.42.1/24}"
ADSP_SETTLE_S="${ADSP_SETTLE_S:-5}"
SYSROOT="${VENUS_SYSROOT:-}"
REBIND_SLEEP_S="${VENUS_REBIND_SLEEP_S:-1}"

if [ "${1:-}" = "--now" ]; then
	ADSP_SETTLE_S=0
fi

kmsg() {
	if [ -z "${SYSROOT}" ] && [ -w /dev/kmsg ]; then
		echo "$*" > /dev/kmsg 2>/dev/null || true
	fi
}

if [ "${ADSP_SETTLE_S}" -gt 0 ]; then
	sleep "${ADSP_SETTLE_S}"
fi

if [ -z "${SYSROOT}" ] && [ ! -d /sys/kernel/config/usb_gadget ]; then
	mount -t configfs configfs /sys/kernel/config 2>/dev/null || true
fi

GADGET_DIR="${SYSROOT}/sys/kernel/config/usb_gadget/${GADGET_NAME}"
UDC_FILE="${GADGET_DIR}/UDC"
DWC3_DRV="${SYSROOT}/sys/bus/platform/drivers/dwc3"
PRE_STATE="$(cat "${SYSROOT}/sys/class/udc/${UDC_DEV}/state" 2>/dev/null || echo absent)"
kmsg "venus-adsp-usb-recover: start udc=${UDC_DEV} pre_state=${PRE_STATE} settle=${ADSP_SETTLE_S}s"

if [ -w "${UDC_FILE}" ]; then
	echo "" > "${UDC_FILE}" 2>/dev/null || true
fi

if [ -e "${DWC3_DRV}/${UDC_DEV}" ]; then
	echo "${UDC_DEV}" > "${DWC3_DRV}/unbind"
fi
if [ "${REBIND_SLEEP_S}" -gt 0 ]; then
	sleep "${REBIND_SLEEP_S}"
fi
if [ ! -e "${DWC3_DRV}/${UDC_DEV}" ]; then
	echo "${UDC_DEV}" > "${DWC3_DRV}/bind"
fi

i=0
while [ ! -e "${SYSROOT}/sys/class/udc/${UDC_DEV}" ] && [ "${i}" -lt 20 ]; do
	sleep 1
	i=$((i + 1))
done

if [ ! -e "${SYSROOT}/sys/class/udc/${UDC_DEV}" ]; then
	kmsg "venus-adsp-usb-recover: error udc=${UDC_DEV} did not reappear"
	echo "venus-adsp-usb-recover: UDC ${UDC_DEV} did not reappear" >&2
	exit 1
fi

if [ -w "${UDC_FILE}" ]; then
	echo "${UDC_DEV}" > "${UDC_FILE}"
fi

NET_IFACE="usb0"
for fn_if in "${GADGET_DIR}"/functions/*/ifname; do
	[ -r "${fn_if}" ] || continue
	cand="$(cat "${fn_if}" 2>/dev/null || true)"
	if [ -n "${cand}" ]; then
		NET_IFACE="${cand}"
		break
	fi
done

j=0
while [ ! -d "${SYSROOT}/sys/class/net/${NET_IFACE}" ] && [ "${j}" -lt 10 ]; do
	sleep 0.5
	j=$((j + 1))
done

if [ -d "${SYSROOT}/sys/class/net/${NET_IFACE}" ]; then
	if command -v ip >/dev/null 2>&1; then
		ip addr replace "${GADGET_IP}" dev "${NET_IFACE}" 2>/dev/null || true
		ip link set "${NET_IFACE}" up 2>/dev/null || true
	elif command -v ifconfig >/dev/null 2>&1; then
		ifconfig "${NET_IFACE}" "${GADGET_IP%/*}" netmask 255.255.255.0 up 2>/dev/null || true
	fi
fi

STATE="$(cat "${SYSROOT}/sys/class/udc/${UDC_DEV}/state" 2>/dev/null || echo unknown)"
kmsg "venus-adsp-usb-recover: done udc=${UDC_DEV} state=${STATE}"
echo "venus-adsp-usb-recover: ${UDC_DEV} state=${STATE}"
