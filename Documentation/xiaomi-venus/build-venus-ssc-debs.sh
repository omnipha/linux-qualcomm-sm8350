#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-3-Clause
# Build libssc2 (0.4.4) and libssc-enabled iio-sensor-proxy (3.9) Debian trixie arm64 .debs
# for Xiaomi Mi 11 (venus, SLPI QRTR svc=400).

set -euo pipefail
umask 0022
export PATH="/usr/sbin:/sbin:/usr/bin:/bin:${PATH}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"

SUITE="${VENUS_DEBIAN_SUITE:-trixie}"
MIRROR="${VENUS_DEBIAN_MIRROR:-http://deb.debian.org/debian}"
KERNEL_OUT="${OUT_DIR:-${REPO_ROOT}/out}"
OUT_DIR_VAL="${VENUS_SSC_DEBS_DIR:-${KERNEL_OUT}/venus-ssc-debs}"
SRC_DIR=""
FORCE=0

LIBSSC_URL="${VENUS_LIBSSC_URL:-https://codeberg.org/DylanVanAssche/libssc.git}"
LIBSSC_COMMIT="${VENUS_LIBSSC_COMMIT:-61d3f4676e2bc88f2b1465bba8c411abd96d6764}"
LIBSSC_VER="0.4.4-0venus1"

IIO_URL="${VENUS_IIO_URL:-https://gitlab.freedesktop.org/hadess/iio-sensor-proxy.git}"
IIO_COMMIT="${VENUS_IIO_COMMIT:-ca0d5b08bd647afc5f8ead3ce00a44018fbc633f}"
IIO_VER="3.9-0venus1"

usage() {
	cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Builds arm64 Debian ${SUITE} packages:
  - libssc2_${LIBSSC_VER}_arm64.deb
  - iio-sensor-proxy_${IIO_VER}_arm64.deb

Options:
  --out-dir PATH   Output directory for .deb packages (default: ${OUT_DIR_VAL})
  --src-dir PATH   Optional directory containing cached libssc/ and iio-sensor-proxy/ checkouts
  --force          Rebuild even if both .deb packages already exist in --out-dir
  -h, --help       Show this help and exit
EOF
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		--out-dir) OUT_DIR_VAL="$2"; shift 2 ;;
		--src-dir) SRC_DIR="$2"; shift 2 ;;
		--force) FORCE=1; shift ;;
		-h|--help) usage; exit 0 ;;
		*) echo "ERROR: unknown option: $1" >&2; usage >&2; exit 1 ;;
	esac
done

die() {
	echo "ERROR: $*" >&2
	exit 1
}

LIBSSC_DEB="${OUT_DIR_VAL}/libssc2_${LIBSSC_VER}_arm64.deb"
IIO_DEB="${OUT_DIR_VAL}/iio-sensor-proxy_${IIO_VER}_arm64.deb"

if [ "${FORCE}" -eq 0 ] && [ -s "${LIBSSC_DEB}" ] && [ -s "${IIO_DEB}" ]; then
	echo "Using cached SSC .debs in ${OUT_DIR_VAL}"
	exit 0
fi

for cmd in mmdebstrap dpkg-deb chroot git patch sha256sum; do
	command -v "${cmd}" >/dev/null 2>&1 || die "missing host command: ${cmd}"
done
sudo -n true 2>/dev/null || die "passwordless sudo (sudo -n) is required for mmdebstrap chroot"

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/venus-ssc-debs.XXXXXX")"
CHROOT="${WORK_DIR}/chroot"
cleanup() {
	set +e
	if [ -d "${CHROOT}" ]; then
		sudo -n umount -R "${CHROOT}/dev" >/dev/null 2>&1 || true
		sudo -n umount "${CHROOT}/proc" >/dev/null 2>&1 || true
		sudo -n rm -rf "${CHROOT}" >/dev/null 2>&1 || true
	fi
	rm -rf "${WORK_DIR}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

fetch_pinned_repo() {
	local url="$1" commit="$2" dest="$3"
	git init -q "${dest}"
	git -C "${dest}" remote add origin "${url}"
	git -C "${dest}" fetch --depth=1 origin "${commit}"
	git -C "${dest}" checkout -q FETCH_HEAD
}

mkdir -p "${WORK_DIR}/src" "${WORK_DIR}/pkg-libssc/DEBIAN" "${WORK_DIR}/pkg-iio/DEBIAN" "${OUT_DIR_VAL}"

if [ -n "${SRC_DIR}" ] && [ -d "${SRC_DIR}/libssc" ]; then
	cp -a "${SRC_DIR}/libssc" "${WORK_DIR}/src/libssc"
else
	fetch_pinned_repo "${LIBSSC_URL}" "${LIBSSC_COMMIT}" "${WORK_DIR}/src/libssc"
fi

if [ -n "${SRC_DIR}" ] && [ -d "${SRC_DIR}/iio-sensor-proxy" ]; then
	cp -a "${SRC_DIR}/iio-sensor-proxy" "${WORK_DIR}/src/iio-sensor-proxy"
	git -C "${WORK_DIR}/src/iio-sensor-proxy" reset --hard -q HEAD
else
	fetch_pinned_repo "${IIO_URL}" "${IIO_COMMIT}" "${WORK_DIR}/src/iio-sensor-proxy"
fi
patch -d "${WORK_DIR}/src/iio-sensor-proxy" -p1 <<'EOF'
diff --git a/src/iio-sensor-proxy.c b/src/iio-sensor-proxy.c
index 9c7e8cd..779cd9a 100644
--- a/src/iio-sensor-proxy.c
+++ b/src/iio-sensor-proxy.c
@@ -721,7 +721,6 @@ bus_acquired_handler (GDBusConnection *connection,
 #endif
 		NULL
     };
-	guint i;
 
 	g_dbus_connection_register_object (connection,
 					   SENSOR_PROXY_DBUS_PATH,
@@ -742,8 +741,10 @@ bus_acquired_handler (GDBusConnection *connection,
 	/* Initialize DBus clients hash table before DBus is fully exposed */
 	data->client = g_udev_client_new (subsystems);
 
-	for (guint i = 0; i < NUM_SENSOR_TYPES; i++)
+	for (guint i = 0; i < NUM_SENSOR_TYPES; i++) {
 		data->clients[i] = create_clients_hash_table ();
+		data->sensor_startup_dbus_invocations_delayed[i] = g_ptr_array_new ();
+	}
 
 	data->connection = g_object_ref (connection);
 }
@@ -765,8 +766,6 @@ name_acquired_handler (GDBusConnection *connection,
 	for (i = 0; i < NUM_SENSOR_TYPES; i++) {
 		SensorDevice *sensor_device;
 
-		data->sensor_startup_dbus_invocations_delayed[i] = g_ptr_array_new ();
-
 		if (!driver_type_exists (data, i))
 			continue;
 
@@ -786,6 +785,12 @@ name_acquired_handler (GDBusConnection *connection,
 
 	send_dbus_event (data, PROP_ALL);
 	send_dbus_event (data, PROP_ALL_COMPASS);
+
+	for (i = 0; i < NUM_SENSOR_TYPES; i++) {
+		if (driver_type_exists (data, i) && DEVICE_FOR_TYPE(i) &&
+		    g_hash_table_size (data->clients[i]) > 0)
+			driver_set_polling (DEVICE_FOR_TYPE(i), TRUE);
+	}
 	return;
 
 bail:
EOF

BUILD_PKGS="build-essential,meson,ninja-build,pkgconf,protobuf-compiler,protobuf-c-compiler,libprotobuf-c-dev,libqmi-glib-dev,libglib2.0-dev,libgudev-1.0-dev,libpolkit-gobject-1-dev,libudev-dev,systemd-dev,udev,python3-dev"
sudo -n mmdebstrap --mode=sudo --architectures=arm64 --variant=minbase \
	--include="${BUILD_PKGS}" "${SUITE}" "${CHROOT}" "${MIRROR}"

sudo -n mkdir -p "${CHROOT}/src" "${CHROOT}/out/libssc" "${CHROOT}/out/iio"
sudo -n cp -a "${WORK_DIR}/src/libssc" "${CHROOT}/src/libssc"
sudo -n cp -a "${WORK_DIR}/src/iio-sensor-proxy" "${CHROOT}/src/iio-sensor-proxy"

sudo -n chroot "${CHROOT}" /bin/bash -euxc '
  meson setup /tmp/b-libssc /src/libssc --prefix=/usr --libdir=lib/aarch64-linux-gnu --buildtype=release
  ninja -C /tmp/b-libssc
  DESTDIR=/out/libssc ninja -C /tmp/b-libssc install
  DESTDIR=/ ninja -C /tmp/b-libssc install
  ldconfig || true

  PKG_CONFIG_PATH=/usr/lib/aarch64-linux-gnu/pkgconfig:/usr/share/pkgconfig \
    meson setup /tmp/b-iio /src/iio-sensor-proxy \
      --prefix=/usr --libdir=lib/aarch64-linux-gnu --libexecdir=libexec --sysconfdir=/etc \
      --buildtype=release -Dssc-support=enabled -Dtests=false -Dgtk-tests=false -Dgtk_doc=false \
      -Dgeoclue-user=geoclue
  ninja -C /tmp/b-iio
  DESTDIR=/out/iio ninja -C /tmp/b-iio install
'

sudo -n mkdir -p "${WORK_DIR}/stage-out"
sudo -n cp -a "${CHROOT}/out/." "${WORK_DIR}/stage-out/"
sudo -n chown -R "$(id -u):$(id -g)" "${WORK_DIR}/stage-out"

mkdir -p "${WORK_DIR}/pkg-libssc/usr/lib/aarch64-linux-gnu" "${WORK_DIR}/pkg-libssc/usr/bin"
cp -a "${WORK_DIR}/stage-out/libssc/usr/lib/aarch64-linux-gnu/libssc.so.2"* "${WORK_DIR}/pkg-libssc/usr/lib/aarch64-linux-gnu/"
cp -a "${WORK_DIR}/stage-out/libssc/usr/bin/ssccli" "${WORK_DIR}/pkg-libssc/usr/bin/"
cat > "${WORK_DIR}/pkg-libssc/DEBIAN/control" <<EOF
Package: libssc2
Version: ${LIBSSC_VER}
Architecture: arm64
Maintainer: Omnipha SM8350 <maintainers@omnipha.dev>
Depends: libc6 (>= 2.38), libglib2.0-0t64 (>= 2.56), libprotobuf-c1 (>= 1.0.0), libqmi-glib5 (>= 1.34), libqrtr-glib0 (>= 1.0)
Section: libs
Priority: optional
Description: Library and CLI for Qualcomm Sensor Core (SSC) over QRTR
 Built from DylanVanAssche/libssc (${LIBSSC_COMMIT:0:7}) for Xiaomi Mi 11 (venus).
EOF
cat > "${WORK_DIR}/pkg-libssc/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
	ldconfig
fi
EOF
chmod 0755 "${WORK_DIR}/pkg-libssc/DEBIAN/postinst"
chmod -R u+rwX,go+rX,go-w "${WORK_DIR}/pkg-libssc"
chmod 0755 "${WORK_DIR}/pkg-libssc/DEBIAN"

cp -a "${WORK_DIR}/stage-out/iio/." "${WORK_DIR}/pkg-iio/"
cat > "${WORK_DIR}/pkg-iio/DEBIAN/control" <<EOF
Package: iio-sensor-proxy
Version: ${IIO_VER}
Architecture: arm64
Maintainer: Omnipha SM8350 <maintainers@omnipha.dev>
Depends: libc6 (>= 2.38), libglib2.0-0t64 (>= 2.76), libgudev-1.0-0 (>= 237), libpolkit-gobject-1-0 (>= 0.99), libssc2 (>= 0.4.4)
Provides: iio-sensor-proxy
Section: utils
Priority: optional
Description: IIO and Qualcomm SSC sensors to D-Bus proxy
 Built from hadess/iio-sensor-proxy (${IIO_COMMIT:0:7}) with -Dssc-support=enabled
 and early D-Bus claim startup fix for Xiaomi Mi 11 (venus) SLPI QRTR svc=400 sensors.
EOF
chmod -R u+rwX,go+rX,go-w "${WORK_DIR}/pkg-iio"
chmod 0755 "${WORK_DIR}/pkg-iio/DEBIAN"

dpkg-deb --root-owner-group --build "${WORK_DIR}/pkg-libssc" "${LIBSSC_DEB}"
dpkg-deb --root-owner-group --build "${WORK_DIR}/pkg-iio" "${IIO_DEB}"
(
	cd "${OUT_DIR_VAL}"
	sha256sum "$(basename "${LIBSSC_DEB}")" "$(basename "${IIO_DEB}")" > SHA256SUMS
)
echo "Built SSC packages in ${OUT_DIR_VAL}:"
cat "${OUT_DIR_VAL}/SHA256SUMS"
