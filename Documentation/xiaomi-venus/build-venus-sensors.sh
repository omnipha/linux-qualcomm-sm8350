#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-3-Clause
#
# Deterministic host-side scaffolding and staging helper for Xiaomi Mi 11 (venus)
# SLPI sensor config/registry files served by hexagonrpcd (-R /var/lib/venus/sensors/).
#
# Never copies stock blobs unless the owner explicitly places them in --stock-dir
# (or the gitignored Documentation/xiaomi-venus/sensors-local/sensors/ directory).
# Without stock blobs, writes a clear placeholder tree so rootfs builds remain
# deterministic and hexagonrpcd.service skips cleanly instead of crash-looping SLPI.

set -euo pipefail
umask 0022

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"

STOCK_DIR="${VENUS_SENSORS_SRC:-}"
TARGET_ROOT=""
OUT_DIR="${REPO_ROOT}/out/venus-sensors"
MODE="stage"
STRICT=0

usage() {
	cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Prepares the deterministic /var/lib/venus/sensors/ layout expected by:
  hexagonrpcd -f /dev/fastrpc-sdsp -d sdsp -s -R /var/lib/venus/sensors/

Options:
  --stock-dir PATH   Owner-staged stock sensors dir containing sns_reg.conf (or
                     sns_reg_config), config/, and registry/
                     (default search: Documentation/xiaomi-venus/sensors-local/sensors,
                     then ~/phone-second-life-data/mb015/sensors/sensors)
  --root PATH        Install into <PATH>/var/lib/venus/sensors/ instead of --out-dir
  --out-dir PATH     Standalone host staging directory (default: ${OUT_DIR})
  --check            Verify staged directory structure (use --strict to fail on placeholders)
  --strict           With --check, exit non-zero if placeholder files are present
  --checklist        Print owner extraction checklist and exit
  -h, --help         Show this help and exit
EOF
}

print_checklist() {
	cat <<'EOF'
Xiaomi Mi 11 (venus) Stock Sensor Files Checklist (outside git)
===============================================================
hexagonrpcd (-R /var/lib/venus/sensors/) expects:
  1. /vendor/etc/sensors/sns_reg_config
     -> Documentation/xiaomi-venus/sensors-local/sensors/sns_reg.conf
     -> on device: /var/lib/venus/sensors/sensors/sns_reg.conf
  2. /vendor/etc/sensors/config/* (*.json sensor/bus configs)
     -> Documentation/xiaomi-venus/sensors-local/sensors/config/
     -> on device: /var/lib/venus/sensors/sensors/config/
  3. /mnt/vendor/persist/sensors/registry/* (sensor registry tree)
     -> Documentation/xiaomi-venus/sensors-local/sensors/registry/
     -> on device: /var/lib/venus/sensors/sensors/registry/

Never commit stock files or persist calibration to git.
See Documentation/xiaomi-venus/sensors-local/README.md for full instructions.
EOF
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		--stock-dir) STOCK_DIR="$2"; shift 2 ;;
		--root) TARGET_ROOT="$2"; shift 2 ;;
		--out-dir) OUT_DIR="$2"; shift 2 ;;
		--check) MODE="check"; shift ;;
		--strict) STRICT=1; shift ;;
		--checklist) print_checklist; exit 0 ;;
		-h|--help) usage; exit 0 ;;
		*) echo "ERROR: unknown option: $1" >&2; usage >&2; exit 2 ;;
	esac
done

resolve_stock_dir() {
	if [ -n "${STOCK_DIR}" ]; then
		echo "${STOCK_DIR}"
		return 0
	fi
	for cand in \
		"${SCRIPT_DIR}/sensors-local/sensors" \
		"${HOME}/phone-second-life-data/mb015/sensors/sensors"; do
		if [ -d "${cand}" ]; then
			echo "${cand}"
			return 0
		fi
	done
	echo ""
}

dest_base() {
	if [ -n "${TARGET_ROOT}" ]; then
		local r="${TARGET_ROOT%/}"
		echo "${r}/var/lib/venus/sensors/sensors"
	else
		echo "${OUT_DIR%/}/var/lib/venus/sensors/sensors"
	fi
}

write_placeholders() {
	local dst="$1"

	install -d -m 0755 "${dst}" "${dst}/config" "${dst}/registry" "${dst}/../socinfo"
	if [ -f "${src:-}/sns_reg_version" ]; then
		install -m 0644 "${src}/sns_reg_version" "${dst}/sns_reg_version"
	fi
	if [ -d "${src:-}/../socinfo" ]; then
		cp -a "${src}/../socinfo/." "${dst}/../socinfo/"
		find "${dst}/../socinfo" -type f -exec chmod 0644 {} +
	else
		[ -s "${dst}/../socinfo/hw_platform" ] || printf 'MTP\n' > "${dst}/../socinfo/hw_platform"
		[ -s "${dst}/../socinfo/platform_subtype" ] || printf 'Unknown\n' > "${dst}/../socinfo/platform_subtype"
		[ -s "${dst}/../socinfo/platform_subtype_id" ] || printf '0\n' > "${dst}/../socinfo/platform_subtype_id"
		[ -s "${dst}/../socinfo/platform_version" ] || printf '65536\n' > "${dst}/../socinfo/platform_version"
		[ -s "${dst}/../socinfo/soc_id" ] || printf '415\n' > "${dst}/../socinfo/soc_id"
		[ -s "${dst}/../socinfo/revision" ] || printf '2.1\n' > "${dst}/../socinfo/revision"
		chmod 0644 "${dst}/../socinfo"/*
	fi
	cat > "${dst}/sns_reg.conf" <<'EOF'
# VENUS_SENSOR_PLACEHOLDER
# Placeholder for stock /vendor/etc/sensors/sns_reg_config
#
# hexagonrpcd (-R /var/lib/venus/sensors/) resolves /vendor/etc/sensors/sns_reg_config
# to /var/lib/venus/sensors/sensors/sns_reg.conf.
#
# Owner action before running SLPI sensor tests (#101 / #70):
#   1. Copy stock /vendor/etc/sensors/sns_reg_config ->
#      Documentation/xiaomi-venus/sensors-local/sensors/sns_reg.conf
#   2. Copy stock /vendor/etc/sensors/config/* ->
#      Documentation/xiaomi-venus/sensors-local/sensors/config/
#   3. Copy stock /mnt/vendor/persist/sensors/registry/* ->
#      Documentation/xiaomi-venus/sensors-local/sensors/registry/
#   4. Re-run ./Documentation/xiaomi-venus/build-venus-sensors.sh
EOF
	chmod 0644 "${dst}/sns_reg.conf"

	cat > "${dst}/config/PLACEHOLDER.txt" <<'EOF'
VENUS_SENSOR_PLACEHOLDER
Copy stock /vendor/etc/sensors/config/* (*.json) here via sensors-local/sensors/config/.
EOF
	chmod 0644 "${dst}/config/PLACEHOLDER.txt"

	cat > "${dst}/registry/PLACEHOLDER.txt" <<'EOF'
VENUS_SENSOR_PLACEHOLDER
Copy stock /mnt/vendor/persist/sensors/registry/* here via sensors-local/sensors/registry/.
EOF
	chmod 0644 "${dst}/registry/PLACEHOLDER.txt"
}

stage_tree() {
	local dst="$1"
	local src
	src="$(resolve_stock_dir)"

	install -d -m 0755 "${dst}" "${dst}/config" "${dst}/registry" "${dst}/../socinfo"
	if [ -f "${src:-}/sns_reg_version" ]; then
		install -m 0644 "${src}/sns_reg_version" "${dst}/sns_reg_version"
	fi
	if [ -d "${src:-}/../socinfo" ]; then
		cp -a "${src}/../socinfo/." "${dst}/../socinfo/"
		find "${dst}/../socinfo" -type f -exec chmod 0644 {} +
	else
		[ -s "${dst}/../socinfo/hw_platform" ] || printf 'MTP\n' > "${dst}/../socinfo/hw_platform"
		[ -s "${dst}/../socinfo/platform_subtype" ] || printf 'Unknown\n' > "${dst}/../socinfo/platform_subtype"
		[ -s "${dst}/../socinfo/platform_subtype_id" ] || printf '0\n' > "${dst}/../socinfo/platform_subtype_id"
		[ -s "${dst}/../socinfo/platform_version" ] || printf '65536\n' > "${dst}/../socinfo/platform_version"
		[ -s "${dst}/../socinfo/soc_id" ] || printf '415\n' > "${dst}/../socinfo/soc_id"
		[ -s "${dst}/../socinfo/revision" ] || printf '2.1\n' > "${dst}/../socinfo/revision"
		chmod 0644 "${dst}/../socinfo"/*
	fi

	local reg_src=""
	if [ -n "${src}" ]; then
		if [ -s "${src}/sns_reg.conf" ] && ! grep -q '^# VENUS_SENSOR_PLACEHOLDER' "${src}/sns_reg.conf" 2>/dev/null; then
			reg_src="${src}/sns_reg.conf"
		elif [ -s "${src}/sns_reg_config" ] && ! grep -q '^# VENUS_SENSOR_PLACEHOLDER' "${src}/sns_reg_config" 2>/dev/null; then
			reg_src="${src}/sns_reg_config"
		fi
	fi

	if [ -n "${reg_src}" ]; then
		install -m 0644 "${reg_src}" "${dst}/sns_reg.conf"
		rm -f "${dst}/config/PLACEHOLDER.txt" "${dst}/registry/PLACEHOLDER.txt"
		if [ -d "${src}/config" ]; then
			cp -a "${src}/config/." "${dst}/config/"
			find "${dst}/config" -type d -exec chmod 0755 {} +
			find "${dst}/config" -type f -exec chmod 0644 {} +
		fi
		if [ -d "${src}/registry/registry" ]; then
			cp -a "${src}/registry/registry/." "${dst}/registry/"
			[ -f "${src}/registry/sns_reg_version" ] && install -m 0644 "${src}/registry/sns_reg_version" "${dst}/sns_reg_version"
			find "${dst}/registry" -type d -exec chmod 0755 {} +
			find "${dst}/registry" -type f -exec chmod 0644 {} +
		elif [ -d "${src}/registry" ]; then
			cp -a "${src}/registry/." "${dst}/registry/"
			find "${dst}/registry" -type d -exec chmod 0755 {} +
			find "${dst}/registry" -type f -exec chmod 0644 {} +
		fi
		echo "Staged stock sensor config/registry from ${src} -> ${dst}"
	else
		write_placeholders "${dst}"
		echo "Staged placeholder sensor scaffold -> ${dst} (stock files not yet supplied)"
	fi
}

check_tree() {
	local dst="$1"
	local is_placeholder=0

	[ -d "${dst}" ] || { echo "MISSING: ${dst}" >&2; return 1; }
	[ -d "${dst}/config" ] || { echo "MISSING: ${dst}/config" >&2; return 1; }
	[ -d "${dst}/registry" ] || { echo "MISSING: ${dst}/registry" >&2; return 1; }
	[ -s "${dst}/sns_reg.conf" ] || { echo "MISSING or empty: ${dst}/sns_reg.conf" >&2; return 1; }

	if grep -q '^# VENUS_SENSOR_PLACEHOLDER' "${dst}/sns_reg.conf" 2>/dev/null; then
		is_placeholder=1
	fi

	local cfg_count reg_count
	cfg_count="$(find "${dst}/config" -type f ! -name 'PLACEHOLDER.txt' | wc -l)"
	reg_count="$(find "${dst}/registry" -type f ! -name 'PLACEHOLDER.txt' | wc -l)"

	echo "Sensor tree: ${dst}"
	echo "  sns_reg.conf : $([ "${is_placeholder}" -eq 1 ] && echo 'PLACEHOLDER' || echo 'STOCK') ($(wc -c < "${dst}/sns_reg.conf") bytes)"
	echo "  config/      : ${cfg_count} file(s)"
	echo "  registry/    : ${reg_count} file(s)"

	if [ "${STRICT}" -eq 1 ]; then
		if [ "${is_placeholder}" -eq 1 ] || [ "${cfg_count}" -eq 0 ] || [ "${reg_count}" -eq 0 ]; then
			echo "ERROR: strict check failed — stock sensor files missing; see --checklist" >&2
			return 1
		fi
	fi
}

DST="$(dest_base)"
case "${MODE}" in
	stage)
		stage_tree "${DST}"
		check_tree "${DST}"
		;;
	check)
		check_tree "${DST}"
		;;
esac
