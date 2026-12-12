# Persistent Debian Rootfs, Omnipha `deck`/`keel`/`rudder` Session, and OTA Updates — OnePlus 9 Pro 5G (`LE2123`, `lemonadep`, `SM8350`)

This document describes the persistent UFS rootfs layout, the Omnipha `deck` / `keel` / `rudder` Wayland session setup, and the on-device OTA kernel update workflow for the OnePlus 9 Pro 5G (`LE2123`, `lemonadep`, `SM8350`).

## 1. Persistent UFS Partition Layout (`PARTLABEL=linux` + `PARTLABEL=userdata`)

The stock `LE2123` UFS LUN0 (`/dev/sda`, 4096-byte logical/physical sectors, 32-entry GPT) holds partitions `sda1`–`sda19` (system, `persist`, `persist_bkp`, `oplusdycnvbk`, `oplusstanvbk_a/b`, `super`, `metadata`, `rawdump`) through LBA `2,877,511`, followed by `sda20` (`userdata`, originally `226.6 GiB`).

Before modifying `/dev/sda`:

1. Back up the raw primary GPT (first `34 * 4096 = 139,264` B) and backup GPT (last `33 * 4096 = 135,168` B) to the build host with SHA-256 sums (never inside git).
2. Leave `sda1`–`sda19` (and all bootloader/calibration LUNs) completely untouched.
3. Shrink `sda20` (`userdata`) by `16 GiB` at the tail (`205.3 GiB` remaining) and create `sda21` with `PARTLABEL=linux` (Linux filesystem GUID `0FC63DAF-8483-4772-8E79-3D69D8477DE4`, 4 MiB aligned) formatted `ext4`.
4. Format `sda20` (`PARTLABEL=userdata`, `205.3 GiB`) as `ext4` (`mkfs.ext4 -L lemonadep-home /dev/sda20`), migrate `/home` contents cleanly, and mount both partitions persistently in `/etc/fstab`:

```text
PARTLABEL=linux    /      ext4  defaults,noatime  0 1
PARTLABEL=userdata /home  ext4  defaults,noatime  0 2
```

## 2. Building and Syncing the Rootfs (`deck`, `keel`, `rudder`)

The rootfs runs Debian arm64 (`forky`) with:

- **Omnipha UI stack (`0.59.0`):** `keel` (Wayland compositor), `deck` + `deck-common` + `deck-mobile-tweaks` + `deck-plugins` + `libdeck-0.45-0` (mobile shell), and `rudder` + `rudder-common` + `rudder-uim` (on-screen keyboard), built from `omnipha/keel`, `omnipha/deck`, and `omnipha/rudder`.
- **Session & display plumbing:** `gnome-session-bin`, `gnome-session-common`, `gnome-settings-daemon`, `seatd`, `libcap2-bin` (`capsh`), `kbd` (`chvt`), `mesa-libgallium` (`freedreno` `FD660`), `grim`, `libinput-tools`.
- **Non-root session user:** `user` (`uid 1000`, `gid 1000`, groups `tty,dialout,sudo,audio,video,plugdev,systemd-journal,input,render,netdev,bluetooth`) with `/etc/sudoers.d/90-user` and `/etc/default/locale` (`LANG=C.UTF-8`).
- **Networking & SSH:** `openssh-server` listening on `0.0.0.0:22` (key-only), `wpasupplicant`, `iw`, `rfkill`, `wireless-regdb`, `busybox` (`udhcpc`). Provisioned WLAN credentials live only at `/etc/wpa_supplicant/lemonadep-wlan.conf` (`0600`) on the device, never in git.
- **Firmware (outside git):**
  - GPU: `/lib/firmware/qcom/a660_sqe.fw`, `/lib/firmware/qcom/a660_gmu.bin`, `/lib/firmware/qcom/sm8350/a660_zap.{mdt,b00,b01,b02}`
  - WLAN: `/lib/firmware/ath11k/WCN6855/hw1.1/m3.bin`, plus runtime read-only symlinks staged by `lemonadep-early-setup` from `modem_b` (`amss.bin`) and `persist` (`bdwlan.elf` -> `board.bin`, `regdb.bin`).

Apply all `lemonadep` helpers, `/etc/deck/keel.ini` (`[output:DSI-1] scale = 2`), persistent `journald`, `sshd`, `seatd.service`, `lemonadep-early-setup.service`, `lemonadep-wifi-init.service`, and `deck.service` via:

```sh
sudo Documentation/oneplus-lemonadep/lemonadep-rootfs-sync \
  --root /mnt/lemonadep-rootfs \
  --src Documentation/oneplus-lemonadep
```

Install the built kernel modules into the rootfs:

```sh
make O=out ARCH=arm64 LLVM=1 INSTALL_MOD_PATH=/mnt/lemonadep-rootfs modules_install
```

## 3. Booting the Persistent Rootfs (`switch_root`)

`build-lemonadep.sh` packages an initramfs that brings up the USB-C gadget (`usb0` `172.16.42.1/24` + `ttyGS0`), mounts `PARTLABEL=linux` (`ext4`, `rw`) when `root=PARTLABEL=linux rootfstype=ext4 rw rootwait` is passed on the kernel command line, disarms the initramfs watchdog, and executes `switch_root /mnt /sbin/init` (`systemd`). If `PARTLABEL=linux` is absent or fails to mount, `/init` falls back to the USB-C gadget shell + Dropbear SSH with the `lemonadep_watchdog=600` fastboot failsafe still armed.

Build bootable v3 images targeting `PARTLABEL=linux`:

```sh
CMDLINE="earlycon=tty0,115200n8 console=ttyMSM0,115200n8 console=tty0 loglevel=7 printk.time=1 clk_ignore_unused pd_ignore_unused nokaslr qcom_scm.download_mode=0 ramoops.ecc=16 panic_on_no_udc=1 panic=5 oops=panic lemonadep_watchdog=600 root=PARTLABEL=linux rootfstype=ext4 rw rootwait"

python3 tools/lemonadep_hybrid_dtb.py \
  --stock-vendor-boot ~/phone-second-life-data/mb016/partitions-2026-12-11/vendor_boot_b.img \
  --bootargs "${CMDLINE}" \
  --out-dtb /tmp/lemonadep-hybrid.dtb

./build-lemonadep.sh \
  --cmdline "${CMDLINE}" \
  --stock-vendor-boot ~/phone-second-life-data/mb016/partitions-2026-12-11/vendor_boot_b.img \
  --dtb /tmp/lemonadep-hybrid.dtb \
  --dropbear-dir /tmp/db-overlay \
  --authorized-keys ~/.ssh/id_ed25519.pub
```

## 4. On-Device OTA Kernel Updates (`lemonadep-kernel-update`)

Once running from `PARTLABEL=linux`, kernel and DTB updates can be applied directly on-device over USB-C or WLAN without entering fastboot (a phone cannot run USB `fastboot` against its own bootloader; on-device updates write the active slot's UFS partitions via `lemonadep-kernel-update`):

```sh
sudo /usr/local/sbin/lemonadep-kernel-update \
  --boot /tmp/boot.img \
  --vendor-boot /tmp/vendor_boot.img \
  --modules /tmp/modules.tar.gz \
  --sha256sums /tmp/SHA256SUMS \
  --reboot
```

`lemonadep-kernel-update`:

1. Verifies SHA-256 sums against `SHA256SUMS` and validates Android Boot Image header v3 (`boot.img` and `vendor_boot.img`), refusing any `boot.img` missing `panic=` fastboot safety unless `--allow-no-panic` is passed.
2. Backs up the active slot's prior `boot_<slot>` and `vendor_boot_<slot>` partitions to `/var/backups/lemonadep-ota/`.
3. Extracts `/lib/modules/<krel>` (skipping `build`/`source` symlinks for Python 3.14 `tarfile` compatibility) and runs `depmod -a <krel>` when `--modules` is supplied.
4. Writes only `boot_<slot>` (and `vendor_boot_<slot>` when specified), reads back and verifies SHA-256 sums directly from UFS, updates `/boot/SHA256SUMS`, and reboots cleanly.

> [!NOTE]
> **Qualcomm A/B `slot-retry-count` behavior:** While `slot-successful:<slot>` is `no`, ABL decrements `slot-retry-count:<slot>` (starting at `7`) on every boot. After 7 reboots without marking the slot successful, ABL marks `slot-unbootable:<slot>=yes` and drops cleanly to fastboot (`fastboot set_active b` resets `slot-retry-count:b` to `7`). For unattended multi-reboot operation, mark the booted slot successful (e.g., via `qbootctl -m` once installed).

Verify persistent rootfs, journald boots, and `deck.service` state at any time with:

```sh
/usr/local/sbin/lemonadep-ufs-verify
```

### Verified On-Device Build & OTA Flash (`#34`)

Measured on OnePlus 9 Pro 5G (`LE2123`, `lemonadep`, `SM8350`, hostname `mb016`), kernel `7.3.8-gf6725722edd0`, commit `f6725722edd0`, date `2026-12-12`:

- **Prerequisites provisioned on `mb016`:**
  - `sudo` (`1.9.17p2-12`) installed with `/etc/sudoers.d/90-user` (`NOPASSWD`), and non-root `user` (`uid=1000`) in `sudo`, `disk`, and `i2c` groups (`/dev/sde28` `vendor_boot_a`, `/dev/sde43` `boot_b`, `/dev/sde55` `vendor_boot_b` `root:disk 0660`; `/dev/i2c-12` `root:i2c 0660`).
  - `mkbootimg` / `unpack_bootimg` (`1:34.0.5-13`) installed in `/usr/bin`.
- **On-device build & packaging:** `build-lemonadep.sh --kernel Image.gz` + `tools/lemonadep_hybrid_dtb.py` (reading untouched stock `vendor_boot_a` `/dev/sde28`) + `tools/mkvendorboot_dtb_inplace.py` (`f6725722e`, reusing `/boot/vendor_boot.img` padded `dtb#0` slot with `AVB0`/`AVBf` intact) produced verified `/boot/boot.img` (`10,223,616` B, sha256 `821ce616643bd0df14e1e80d664c68db01faf3cd2c4376911b781a7231b8aad9`) and `/boot/vendor_boot.img` (`201,326,592` B, sha256 `f4937d6324882daeaea4abd752c27b4a4544c8f8b387862c4157e2b8809fd6eb`) with `/boot/SHA256SUMS`.
- **OTA dry-run & active-slot flash:** `sudo -n /usr/local/sbin/lemonadep-kernel-update --boot /boot/boot.img --vendor-boot /boot/vendor_boot.img --sha256sums /boot/SHA256SUMS --dry-run` succeeds without prompting (`DRY-RUN OK: would write /dev/sde43 and /dev/sde55`). Real active-slot (`_b`) OTA flash backed up prior images to `/var/backups/lemonadep-ota/{boot_b,vendor_boot_b}.prev.img`, SHA-256 readback-verified `/dev/sde43` + `/dev/sde55`, and booted cleanly into `7.3.8-gf6725722edd0`.
