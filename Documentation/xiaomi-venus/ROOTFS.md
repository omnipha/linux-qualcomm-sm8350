# Persistent Debian Rootfs, Omnipha `deck`/`keel`/`rudder` Session, and OTA Updates — Xiaomi Mi 11 (`M2011K2G`, `venus`, `SM8350`)

This document describes the boot chain, the persistent `userdata` UFS rootfs carrier, the Omnipha `deck` / `keel` / `rudder` Wayland session setup, and the on-device OTA kernel update workflow for the Xiaomi Mi 11 (`M2011K2G`, `venus`, `SM8350`).

## 1. Boot Chain & Persistent `userdata` Carrier

Xiaomi SM8350 ABL selects slot `_b` (while slot `_a` remains untouched on stock firmware):

1. **ABL -> `boot_b` + `vendor_boot_b` + `dtbo_b[31]`:**
   - `vendor_boot_b` carries the stock-`dtb#0`-derived mainline hybrid DTB (`tools/venus_hybrid_dtb.py`) so ABL's `dtbo_b[31]` phandle fixups succeed while booting mainline Linux `7.3.8`.
   - `boot_b` carries the uncompressed mainline `Image`, kernel command line (`root=PARTLABEL=userdata rootfstype=ext4 rw rootwait`), and deterministic BusyBox + Dropbear initramfs (`build-venus.sh`).
2. **Initramfs (`/init`) -> USB-C Gadget + Failsafe Watchdog:**
   - Mounts `/proc`, `/sys`, `/dev`, `/dev/pts`, `/sys/fs/pstore`, and `/run`.
   - Arms the `600 s` `venus_watchdog` timer (overridden by `venus_watchdog=<s|0>` or disarmed by `/run/boot-ok` / `switch_root`).
   - Runs `/sbin/gadget-setup.sh` (`a600000.usb` composite gadget `1d6b:0104`: `acm.usb0` -> `/dev/ttyGS0` + `rndis.usb0` -> `usb0` `172.16.42.1/24`).
   - Polls `/sys/class/block/*/uevent` for `PARTNAME=userdata` (`/dev/sda34` on UFS LUN0), mounts it `rw` at `/mnt`, moves `/run`, `/proc`, `/sys`, and `/dev` into `/mnt`, and executes `switch_root /mnt /sbin/init` (`systemd` PID 1).
   - If `PARTLABEL=userdata` is missing or fails to mount as `ext4`, `/init` cleanly falls back to the initramfs Dropbear SSH (`172.16.42.1:22`) + `/dev/ttyGS0` shell with the `600 s` fastboot watchdog still armed.
3. **Debian PID 1 (`systemd`) -> Persistent `userdata` (`ext4`):**
   - `PARTLABEL=userdata` (`/dev/sda34`, `~224.6 GiB` on `SKhynix HN8T15BZGKX016` LUN0) is mounted at `/` via `/etc/fstab` (`defaults,noatime`).
   - On first boot, `venus-early-setup` expands the initial `4096 MiB` ext4 image online with `resize2fs` to the full `userdata` partition capacity, ensures `usb0` (`172.16.42.1/24`) remains `UP` and unmanaged by `NetworkManager`, and keeps `/etc/systemd/network/10-usb0-gadget.link` (`NamePolicy=keep kernel`).
   - `venus-watchdog.service` re-arms the `600 s` fastboot failsafe in `sysinit.target` until `venus-boot-ok.service` confirms both `usb0` (`172.16.42.1`) and `ssh.service` are active and creates `/run/boot-ok`.
   - Note: `console=ttyGS0` is omitted from the persistent-rootfs kernel command line (`console=ttyMSM0,115200n8 console=tty0`) and `serial-getty@ttyGS0.service` is masked so USB gadget disconnect/re-enumeration never stalls PID 1.

## 2. Building the Rootfs (`deck`, `keel`, `rudder`)

[`build-venus-rootfs.sh`](build-venus-rootfs.sh) builds a Debian `trixie` (`arm64`) rootfs with `mmdebstrap` and [`venus-rootfs-sync`](venus-rootfs-sync):

- **Omnipha UI stack (`0.59.0`):** `keel` (Wayland compositor), `deck` + `deck-common` + `deck-mobile-tweaks` + `deck-plugins` (mobile shell), and `rudder` + `rudder-common` (on-screen keyboard). Upstream Debian `phosh`, `phoc`, `squeekboard`, and `phosh-osk-stevia` are never installed (verified by `dpkg-query` in `build-venus-rootfs.sh`).
- **Audio & Bluetooth A2DP server:** `pipewire`, `pipewire-pulse`, `wireplumber`, `libspa-0.2-bluetooth`, `pipewire-alsa`, and `pulseaudio-utils`, with `user` lingering and systemd user units (`pipewire.socket`, `pipewire-pulse.socket`, `wireplumber.service`) enabled.
- **Compositor & display configuration:** `/etc/deck/keel.ini` configures `scale = 3` for the `1440x3200` panel (`DSI-1` / `Unknown-1`) and `xwayland = false`. With native `msm` DRM ([#64](https://github.com/omnipha/linux-qualcomm-sm8350/issues/64)) and Adreno 660 ([#66](https://github.com/omnipha/linux-qualcomm-sm8350/issues/66)) enabled, `keel` runs hardware-accelerated OpenGL ES 3.2 (`freedreno` `FD660`); GPU firmware (`/lib/firmware/qcom/a660_sqe.fw`, `/lib/firmware/qcom/a660_gmu.bin`, `/lib/firmware/qcom/sm8350/a660_zap.mbn`) is staged from `vendor_b/firmware` onto the persistent rootfs outside git.
- **No lock screen & no unintended suspend:** `/etc/dconf/db/local.d/00-venus-unlocked` disables screen lock (`lock-enabled=false`, `disable-lock-screen=true`, `require-unlock=false`, `idle-delay=uint32 0`, `screen-keyboard-enabled=true`), and `logind`/`sleep` drop-ins mask `sleep.target`, `suspend.target`, `hibernate.target`, and `hybrid-sleep.target`.
- **Key-only SSH & passwordless `sudo`:** `openssh-server` listens on `0.0.0.0:22` with `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `PermitRootLogin prohibit-password`, and `PubkeyAuthentication yes`. Both `root` and `user` (`uid 1000`, groups `tty,dialout,sudo,audio,video,plugdev,systemd-journal,input,render,netdev,bluetooth`) receive `~/.ssh/authorized_keys`, and `/etc/sudoers.d/90-user` grants `user` passwordless `sudo`.
- **Persistent logging:** `systemd-journald` writes persistent journals under `/var/log/journal` (`SystemMaxUse=128M`).

Build boot images and rootfs image from the repository root:

```sh
CMDLINE="earlycon=tty0,115200n8 console=ttyMSM0,115200n8 console=tty0 loglevel=7 printk.time=1 clk_ignore_unused pd_ignore_unused nokaslr qcom_scm.download_mode=0 ramoops.ecc=16 panic_on_no_udc=1 panic=5 oops=panic venus_watchdog=600 root=PARTLABEL=userdata rootfstype=ext4 rw rootwait"

./build-venus.sh --hybrid-dtb --cmdline "${CMDLINE}"

./Documentation/xiaomi-venus/build-venus-rootfs.sh \
  --debs-dir ~/phone-second-life-data/mb011/build/omnipha-debs-v16 \
  --authorized-keys ~/.ssh/id_ed25519.pub
```

## 3. Flashing to Slot `_b` and `userdata`

Only flash `boot_b`, `vendor_boot_b`, and `userdata` (never touch slot `_a`, calibration, or boot-chain firmware partitions, and never relock the bootloader):

```sh
fastboot flash boot_b out/dist-venus/boot.img
fastboot flash vendor_boot_b out/dist-venus/vendor_boot.img
fastboot flash userdata out/rootfs-venus/venus-rootfs.simg
fastboot reboot
```

Verify the booted persistent system over SSH (`ssh user@172.16.42.1` or `ssh root@172.16.42.1`):

```sh
/usr/local/sbin/venus-ufs-verify
```

Return to bootloader fastboot (`18d1:d00d`) at any time from SSH:

```sh
sudo /usr/local/sbin/venus-reboot-fastboot
```

## 4. On-Device OTA Kernel Updates (`venus-kernel-update`)

Once running from `PARTLABEL=userdata`, kernel, hybrid DTB, and module updates can be applied directly on-device via [`venus-kernel-update`](venus-kernel-update) (installed at `/usr/local/sbin/venus-kernel-update`):

```sh
sudo /usr/local/sbin/venus-kernel-update \
  --boot /tmp/boot.img \
  --vendor-boot /tmp/vendor_boot.img \
  --modules /tmp/modules.tar.gz \
  --sha256sums /tmp/SHA256SUMS \
  --reboot
```

`venus-kernel-update` verifies SHA-256 sums and Android v3 headers (enforcing `panic=` fastboot safety), backs up prior `boot_<slot>` and `vendor_boot_<slot>` images to `/var/backups/venus-ota/`, safely extracts `/lib/modules/<krel>` without modifying `/lib` or `/usr/lib` permissions, writes and readback-verifies only `boot_<slot>` and `vendor_boot_<slot>`, and updates `/boot/SHA256SUMS`.

## 5. Verified Hardware Result (`M2011K2G`, `7.3.8-g0f18caa5537d`, `2026-12-13`, Issue `#52`)

- **Flashed images:** `boot.img` (`73f4410eff7f03db48ae6db5b69e1c26e8ede941c4866fe0aa2774351fdb853a`) to `boot_b`, `vendor_boot.img` (`ce064fe7555d5f5719ad030701f243a99c99af7b7f45dbe192825c05b00b5317`) to `vendor_boot_b`, and `venus-rootfs.simg` (`052b6abf32b8f728998e4d133b9f935ccbf61dd19bee00eb1cd4265515084a60`) to `userdata`.
- **Verified behavior:** Debian 13 (`trixie`) `systemd` (`257.13-1~deb13u1`) boots from `/dev/sda34` (`PARTLABEL=userdata`, auto-resized to `221G`, `1.5G` used), exposes key-only SSH (`0.0.0.0:22`, password auth rejected) with passwordless `sudo`, runs `keel` (`0.59.0-1omnipha7`) + `deck` (`0.59.0-1omnipha5`) + `rudder` (`0.59.0-1omnipha6`) on `simpledrm` (`1440x3200`, `scale = 3`) with lock screen disabled, persists SSH userland changes across `systemctl reboot` (`boot_id` `7b4f6db3-18a8-4eaf-b8bd-276b51b1ae34` -> `15652a00-d224-45c9-ab2e-9af1edb9deaa`), and re-enumerates USB gadget `1d6b:0104` on the host within `6–7 s`. Full measurements and SHA-256 sums are recorded in [`status-details.md`](status-details.md).
