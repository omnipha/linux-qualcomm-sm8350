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
- **Apps (`2026-12-19`):** `chromium` (`156.0.8078.149`, Debian forky main, `--password-store=basic` and `--remote-debugging-port=9222` via `/etc/chromium.d/99-no-keyring`), `gnome-calls` (`51.1`), `chatty` (`0.9.0~rc1`), `gnome-system-monitor` (`51.1`).
- **Session & display plumbing:** `gnome-session-bin`, `gnome-session-common`, `gnome-settings-daemon`, `seatd`, `libcap2-bin` (`capsh`), `kbd` (`chvt`), `mesa-libgallium` (`freedreno` `FD660`), `grim`, `libinput-tools`.
- **Non-root session user:** `user` (`uid 1000`, `gid 1000`, groups `tty,dialout,sudo,audio,video,plugdev,systemd-journal,input,render,netdev,bluetooth`) with `/etc/sudoers.d/90-user` and `/etc/default/locale` (`LANG=C.UTF-8`).
- **Networking & SSH:** `openssh-server` listening on `0.0.0.0:22` (key-only), `wpasupplicant`, `iw`, `rfkill`, `wireless-regdb`, `busybox` (`udhcpc`), `hostapd`, `dnsmasq-base`, `nftables`. Provisioned WLAN credentials live only at `/etc/wpa_supplicant/lemonadep-wlan.conf` (`0600`) on the device, never in git.
- **Firmware (outside git):**
  - GPU: `/lib/firmware/qcom/a660_sqe.fw`, `/lib/firmware/qcom/a660_gmu.bin`, `/lib/firmware/qcom/sm8350/a660_zap.{mdt,b00,b01,b02}`
  - WLAN: `/lib/firmware/ath11k/WCN6855/hw1.1/m3.bin`, plus runtime read-only symlinks staged by `lemonadep-early-setup` from `modem_b` (`amss.bin`) and `persist` (`bdwlan.elf` -> `board.bin`, `regdb.bin`).
  - Bluetooth: `/lib/firmware/qca/wcnhpbtfw10.tlv` and `/lib/firmware/qca/wcnhpnv10.bin` (WCN6855 hw1.1 ROM 1.0 from `linux-firmware`, with `/lib/firmware/qca/hpbtfw10.tlv` and `/lib/firmware/qca/hpnv10.bin` materialized from read-only `bluetooth_b` by `lemonadep-early-setup` as fallback and offline symlink source; `lemonadep-bt-init.service` supplies a deterministic locally-administered `02:01:...` public BD_ADDR via `btmgmt` because NVM and DT leave it unset).

Apply all `lemonadep` helpers, `/etc/deck/keel.ini` (`[output:DSI-1] scale = 2`), persistent `journald`, `sshd`, `seatd.service`, `lemonadep-early-setup.service`, `lemonadep-wifi-init.service`, `lemonadep-bt-init.service`, and `deck.service` via:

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
3. Extracts `/lib/modules/<krel>` (skipping `build`/`source` symlinks for Python 3.14 `tarfile` compatibility and skipping any archive entries above `lib/modules/<krel>`, forcing `root:root`, `0755` directories, and `0644` regular files with the executable bit preserved; tracked at `tools/lemonadep-kernel-update` and `Documentation/oneplus-lemonadep/lemonadep-kernel-update`) and runs `depmod -a <krel>` when `--modules` is supplied.
4. Writes only `boot_<slot>` (and `vendor_boot_<slot>` when specified), reads back and verifies SHA-256 sums directly from UFS, updates `/boot/SHA256SUMS`, and reboots cleanly.

> [!NOTE]
> **Qualcomm A/B `slot-retry-count` behavior & `qbootctl.service` (verified `#38`, `2026-12-12`):** While `slot-successful:<slot>` is `no`, ABL decrements `slot-retry-count:<slot>` (starting at `7`) on every boot. After 7 reboots without marking the slot successful, ABL marks `slot-unbootable:<slot>=yes` and drops cleanly to fastboot (`fastboot set_active b` resets `slot-retry-count:b` to `7`). For unattended multi-reboot operation, `qbootctl` (`0.2.2-2`) with `qbootctl.service` enabled runs `/usr/bin/qbootctl -m` once boot completes: measured on `mb016` (`LE2123`, `7.3.8-g10b71d0a42c6`), `/dev/sde` part 43 (`boot_b`) transitioned from pre-reboot `0x003F000000000000` (`prio=3 active=1 tries=7 succ=0 unboot=0`) via ABL decrement (`tries: 7 -> 6`) and `qbootctl.service` (`2026-12-12T18:10:27.353845Z`, `SLOT _b: Marked boot successful`, `succ: 0 -> 1`) to final `0x0077000000000000` (`prio=3 active=1 tries=6 succ=1 unboot=0`) identically in both primary (`hdr_crc=0x063c0620`, `part_crc=0x6e2b9960`) and backup (`hdr_crc=0xc4f376c2`, `part_crc=0x6e2b9960`) GPTs (`sgdisk -v /dev/sde`: `No problems found`), leaving `boot_a` (part 16) untouched at `0x00F2000000000000` (`prio=2 active=0 tries=6 succ=1 unboot=1`).

Verify persistent rootfs, journald boots, and `deck.service` state at any time with:

```sh
/usr/local/sbin/lemonadep-ufs-verify
```

### `modules.tar.gz` Packaging & Extraction Guard (`#45`)

> [!WARNING]
> **Never build or extract `modules.tar.gz` with unguarded `lib/` directory entries or non-root ownership over `/`:**
>
> - **Measured failure (`#45`, `mb016` / `LE2123`, `2026-12-13`):** After the `#44` OTA flash (`7.3.8-gfbf28f48eb17`), `--modules` extracted a `modules.tar.gz` containing a `lib/` directory entry owned by `user` (`uid 1000`) with mode `700` using `tarfile` `filter="fully_trusted"`. Because Debian rootfs has `/lib -> usr/lib`, extraction followed the symlink and chowned/chmodded the real `/usr/lib` to `700 user:user` (and left `/usr/lib/modules` subtrees owned by `user` / mode `700`), breaking boot for every non-root service (`dbus-daemon` `203/EXEC`, `systemd-logind`, `bluetooth`, `timesyncd`, and `deck.service` looping).
> - **Packaging requirements:** `modules.tar.gz` **must** be built from a root-owned tree using `tar --owner=0 --group=0 --numeric-owner`, **must** contain no `lib/` or `lib/modules/` directory entries (package only `lib/modules/<krel>/...`, e.g. `tar --owner=0 --group=0 --numeric-owner -C "${MOD_STAGING}/lib/modules" -czf modules.tar.gz --transform='s,^\.,lib/modules,' "./${KREL}"` or strip top-level `lib/` and `lib/modules/` entries), and **must never** be extracted as non-root-owned paths over `/`.
> - **Updater defense-in-depth (`tools/lemonadep-kernel-update`):** `lemonadep-kernel-update` skips all tar members above `lib/modules/<krel>` (`len(parts) < 3`) and forces `root:root`, mode `0755` on directories, and mode `(mode & 0o755) | 0o644` on regular files before extraction.
> - **Post-OTA acceptance check:** Verify both paths remain `755 root:root` (and `systemctl --failed` is empty with `deck.service` active):
>
> ```sh
> stat -c "%a %U:%G" /usr/lib /usr/lib/modules
> # Expected output:
> # 755 root:root
> # 755 root:root
> ```

### Verified On-Device Build & OTA Flash (`#34`)

Measured on OnePlus 9 Pro 5G (`LE2123`, `lemonadep`, `SM8350`, hostname `mb016`), kernel `7.3.8-gf6725722edd0`, commit `f6725722edd0`, date `2026-12-12`:

- **Prerequisites provisioned on `mb016`:**
  - `sudo` (`1.9.17p2-12`) installed with `/etc/sudoers.d/90-user` (`NOPASSWD`), and non-root `user` (`uid=1000`) in `sudo`, `disk`, and `i2c` groups (`/dev/sde28` `vendor_boot_a`, `/dev/sde43` `boot_b`, `/dev/sde55` `vendor_boot_b` `root:disk 0660`; `/dev/i2c-12` `root:i2c 0660`).
  - `mkbootimg` / `unpack_bootimg` (`1:34.0.5-13`) installed in `/usr/bin`.
- **On-device build & packaging:** `build-lemonadep.sh --kernel Image.gz` + `tools/lemonadep_hybrid_dtb.py` (reading untouched stock `vendor_boot_a` `/dev/sde28`) + `tools/mkvendorboot_dtb_inplace.py` (`f6725722e`, reusing `/boot/vendor_boot.img` padded `dtb#0` slot with `AVB0`/`AVBf` intact) produced verified `/boot/boot.img` (`10,223,616` B, sha256 `821ce616643bd0df14e1e80d664c68db01faf3cd2c4376911b781a7231b8aad9`) and `/boot/vendor_boot.img` (`201,326,592` B, sha256 `f4937d6324882daeaea4abd752c27b4a4544c8f8b387862c4157e2b8809fd6eb`) with `/boot/SHA256SUMS`.
- **OTA dry-run & active-slot flash:** `sudo -n /usr/local/sbin/lemonadep-kernel-update --boot /boot/boot.img --vendor-boot /boot/vendor_boot.img --sha256sums /boot/SHA256SUMS --dry-run` succeeds without prompting (`DRY-RUN OK: would write /dev/sde43 and /dev/sde55`). Real active-slot (`_b`) OTA flash backed up prior images to `/var/backups/lemonadep-ota/{boot_b,vendor_boot_b}.prev.img`, SHA-256 readback-verified `/dev/sde43` + `/dev/sde55`, and booted cleanly into `7.3.8-gf6725722edd0`.

### Verified Persistent OV08A10 OTA Flash & Post-Reboot Verification (`#38`)

Measured on OnePlus 9 Pro 5G (`LE2123`, `lemonadep`, `SM8350`, hostname `mb016`), running kernel `7.3.8-g10b71d0a42c6`, commit `10b71d0a4`, date `2026-12-12`:

- **Flashed & verified slot `_b` images (`/boot/SHA256SUMS`, readback-verified on `/dev/sde43` and `/dev/sde55`):**
  - `boot.img` (`10,223,616` B): `58a50383cc74b07b4e280fac6f4a5f28a0c504a2d45ce4e71fbd902a58a0494f`
  - `vendor_boot.img` (`201,326,592` B, hybrid DTB `473,010 -> 476,689` B in-place with `AVB0`/`AVBf` intact): `3d0ee505576daf64f0e52a9b231a7f04d36f18c1c66b80b3a39f6a8ac0a6c8b7`
- **GPT slot transition (`/dev/sde` primary & backup identical, `sgdisk -v /dev/sde` clean):**
  - Pre-reboot (`boot_b`, part 43): `0x003F000000000000` (`prio=3 active=1 tries=7 succ=0 unboot=0`).
  - Post-reboot (`boot_b`, part 43): `0x0077000000000000` (`prio=3 active=1 tries=6 succ=1 unboot=0`) after ABL decremented `tries: 7 -> 6` and `qbootctl.service` ran `/usr/bin/qbootctl -m` at `18:10:27 UTC` (`SLOT _b: Marked boot successful`, `status=0/SUCCESS`). `boot_a` (part 16) remained untouched at `0x00F2000000000000` (`prio=2 active=0 tries=6 succ=1 unboot=1`).
- **In-tree `ov08a10` boot & capture (no `ov08a10_ovl_loader`, no runtime overlay):**
  - In-tree `/lib/modules/7.3.8-g10b71d0a42c6/kernel/drivers/media/i2c/ov08a10.ko` (`intree: Y`) probed `0` from the flashed DTB (`ov08a10 13-0036: detected OmniVision OV08A10 (chip id 0x0841)`), creating `/dev/media0` entity `436` (`/dev/v4l-subdev30`) -> `msm_csiphy0:0` `[ENABLED,IMMUTABLE]` and ancillary `lens-focus` link `id=33554871` (`436 -> 438` `ak7375 13-000f` `/dev/v4l-subdev31`, flags `0x20000003`; entity IDs shifted from `444 -> 446` in the runtime-overlay `#36` run because `ov08a10` now probes natively at boot).
  - 5-frame raw capture via `msm_csiphy0 -> msm_csid0 -> msm_vfe0_rdi0 -> /dev/video0` at negotiated `3264x2448` `pBAA` (`stride=4080`, `sizeimage=9,987,840` B): `49,939,200` B (`29.99 fps`, `delta 33.213–33.468 ms`), `97.63–97.76%` raw non-zero (`100.00%` sampled 10-bit pixels non-zero, `min=57..58`, `max=77..81`, `mean=63.99..64.06`, `std=0.68..0.72` lens-down), `0` CAMSS/SMMU errors.
  - All sibling sensors and actuators still probe cleanly (`imx789 11-001a` chip id `0x0789` + `ak7375 11-000c`, `imx766 12-001a` + `lc898229 12-0072` `hw=0xa5 fw=0xb2`, `gc02m1 12-0037`, `imx471 14-0010`) and return to `runtime_status=suspended`.

## 5. Patched `callaudiod` for Disjoint Voice Call Profiles (`#182`)

On PipeWire `1.6.12` (`libspa-alsa` ACP), ALSA UCM2 `Voice Call` exposes `Earpiece` and `Speaker` as disjoint profiles (`Voice Call (Earpiece, Mic1)` / `Voice Call (Mic1, Speaker)`) with single-port sinks instead of switchable ports on one sink. Stock Debian `callaudiod 0.1.99-1+b1` only implements `EnableSpeaker` via sink-port switching and therefore never leaves the earpiece profile.

The local patch [`Documentation/oneplus-lemonadep/callaudiod/0001-enable-speaker-switch-disjoint-voice-profile.patch`](callaudiod/0001-enable-speaker-switch-disjoint-voice-profile.patch) clears cached `speaker_port`/`earpiece_port` on sink removal/replacement, switches to the highest-priority available `Voice Call` card profile matching the requested output port when the active sink lacks it (only while a `Voice Call` profile is active), and skips the competing profile switch for `cad_pulse_select_mode()`'s internal speaker reset (`callback == NULL`, `enable == FALSE`). `SelectMode` behavior is unchanged.

To rebuild and install on-device (version `0.1.99-1+b1+lemonadep1`, without editing system `/etc/apt/sources.list` permanently):

```sh
mkdir -p ~/build/callaudiod-src ~/build/callaudiod-apt/lists/partial
printf 'deb [signed-by="/usr/share/keyrings/debian-archive-keyring.pgp"] http://deb.debian.org/debian forky main\ndeb-src [signed-by="/usr/share/keyrings/debian-archive-keyring.pgp"] http://deb.debian.org/debian forky main\n' > ~/build/callaudiod-apt/sources.list
apt-get -o Dir::Etc::sourcelist="$HOME/build/callaudiod-apt/sources.list" -o Dir::Etc::sourceparts=- -o Dir::State::lists="$HOME/build/callaudiod-apt/lists" update
cd ~/build/callaudiod-src
apt-get -o Dir::Etc::sourcelist="$HOME/build/callaudiod-apt/sources.list" -o Dir::Etc::sourceparts=- -o Dir::State::lists="$HOME/build/callaudiod-apt/lists" source callaudiod
cd callaudiod-0.1.99
patch -p1 < /path/to/repo/Documentation/oneplus-lemonadep/callaudiod/0001-enable-speaker-switch-disjoint-voice-profile.patch
# Register in debian/patches/series and prepend a 0.1.99-1+b1+lemonadep1 entry to debian/changelog
dpkg-buildpackage -B -uc -us
sudo -n dpkg -i ../callaudiod_0.1.99-1+b1+lemonadep1_arm64.deb
sudo -n apt-mark hold callaudiod
pkill -x callaudiod   # D-Bus reactivates on next call
```

Build dependency on `forky`: `libasound2-dev` (in addition to `gcc`, `meson`, `ninja`, `dpkg-buildpackage`, `libglib2.0-dev`, `libpulse-dev`, `libappstream-dev`, `pkgconf`, `dbus`). Note: if `apt-get install` refuses due to unrelated `-dbgsym` version mismatches, install `libasound2-dev` directly via `apt-get download libasound2-dev && sudo -n dpkg -i libasound2-dev_*.deb`.
