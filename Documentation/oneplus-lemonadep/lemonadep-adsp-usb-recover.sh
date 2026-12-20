#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Recover USB-C composite gadget (a600000.usb / 88e3000.phy-ml) after stock
# ADSP charger_pd startup runs PM8350B BC1.2/APSD detection on USB D+/D-.
#
# Rebinding the dwc3 core (a600000.usb) runs dwc3_phy_exit() -> phy_exit()
# (asserting GCC_QUSB2PHY_PRIM_BCR) followed by phy_init() + dwc3_core_init(),
# restoring USB-C gadget enumeration (1d6b:0104) while preserving both
# typec/port0 suppliers (88e8000.phy-ml and a600000.usb).

set -eu

GADGET_NAME="${GADGET_NAME:-lemonadep}"
UDC_DEV="${UDC_DEV:-a600000.usb}"
GADGET_IP="${GADGET_IP:-172.16.42.1/24}"
ADSP_SETTLE_S="${ADSP_SETTLE_S:-5}"

if [ "${1:-}" = "--now" ]; then
	ADSP_SETTLE_S=0
fi

if [ "${ADSP_SETTLE_S}" -gt 0 ]; then
	sleep "${ADSP_SETTLE_S}"
fi

if [ ! -d /sys/kernel/config/usb_gadget ]; then
	mount -t configfs configfs /sys/kernel/config 2>/dev/null || true
fi

UDC_FILE="/sys/kernel/config/usb_gadget/${GADGET_NAME}/UDC"
ROLE_FILE="/sys/class/usb_role/${UDC_DEV}-role-switch/role"
DWC3_DRV="/sys/bus/platform/drivers/dwc3"
UCSI_DRV="/sys/bus/auxiliary/drivers/ucsi_glink.pmic_glink_ucsi"
UCSI_DEV="pmic_glink.ucsi.0"
UCSI_REBIND=0

if [ "${FORCE:-0}" -ne 1 ] && [ -r "${ROLE_FILE}" ] &&
   [ "$(cat "${ROLE_FILE}" 2>/dev/null || true)" = "host" ]; then
	echo "lemonadep-adsp-usb-recover: ${UDC_DEV} already in host role; skipping unbind"
	exit 0
fi

rebind_ucsi() {
	if [ "${UCSI_REBIND}" -eq 1 ] && [ ! -e "${UCSI_DRV}/${UCSI_DEV}" ]; then
		echo "${UCSI_DEV}" > "${UCSI_DRV}/bind" || true
	fi
}
trap rebind_ucsi EXIT

if [ ! -w "${UDC_FILE}" ]; then
	echo "lemonadep-adsp-usb-recover: ${UDC_FILE} not writable; refusing to unbind ${UDC_DEV}" >&2
	exit 1
fi

echo "" > "${UDC_FILE}" 2>/dev/null || true

if [ -e "${UCSI_DRV}/${UCSI_DEV}" ]; then
	echo "${UCSI_DEV}" > "${UCSI_DRV}/unbind"
	UCSI_REBIND=1
fi

if [ -e "${DWC3_DRV}/${UDC_DEV}" ]; then
	echo "${UDC_DEV}" > "${DWC3_DRV}/unbind"
fi
sleep 1
echo "${UDC_DEV}" > "${DWC3_DRV}/bind"

i=0
while [ ! -e "/sys/class/udc/${UDC_DEV}" ] && [ "${i}" -lt 20 ]; do
	sleep 1
	i=$((i + 1))
done

if [ ! -e "/sys/class/udc/${UDC_DEV}" ]; then
	echo "lemonadep-adsp-usb-recover: UDC ${UDC_DEV} did not reappear" >&2
	exit 1
fi

echo "${UDC_DEV}" > "${UDC_FILE}"

rebind_ucsi

sleep 1
if [ -d /sys/class/net/usb0 ]; then
	if command -v ip >/dev/null 2>&1; then
		ip addr replace "${GADGET_IP}" dev usb0 2>/dev/null || true
		ip link set usb0 up 2>/dev/null || true
	elif command -v ifconfig >/dev/null 2>&1; then
		ifconfig usb0 "${GADGET_IP%/*}" netmask 255.255.255.0 up 2>/dev/null || true
	fi
fi

STATE="$(cat "/sys/class/udc/${UDC_DEV}/state" 2>/dev/null || echo unknown)"
echo "lemonadep-adsp-usb-recover: ${UDC_DEV} state=${STATE}"
