# Detailed Hardware Measurements — Xiaomi Mi 11 (`M2011K2G`, `venus`)

Device under test: Xiaomi Mi 11 (`M2011K2G`, EEA/Global `venus_eea`), SoC `SM8350` (`lahaina`), unlocked bootloader (`verifiedbootstate=orange`), attached to `VMWARE006`. Stock firmware: MIUI 13 `V13.0.8.0.SKBEUXM` (`5.4.147-qgki`), A/B slots (`current-slot: b`, slot `_a` left untouched on stock).

## Recovery Baseline & Host Verification (`2026-12-13`, Issue `#51`)

Before any partition write on slot `_b`, host SHA-256 sums were verified on the TWRP read-only stock partition backups (`~/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts/`) and TWRP RAM-boot image:

- `boot_b.img` (`201,326,592` B): `0cd323d2f59606f92667b5535b1cc624154413fe26074b0be1d596a06edba34f` (`OK`)
- `vendor_boot_b.img` (`100,663,296` B): `e37e4ebef1ab0ed6cf0c35e168bbdee1f2141a68403f0903ce7618c6f0de5a1b` (`OK`)
- `twrp-3.7.0_11-0-venus.img` (`201,326,592` B): `2d2d25a181b0902ede372c97656d0e84319e8103c502f7bd7537caa979cbafdb` (`OK`)
- Proven RAM-boot fallback: `fastboot boot twrp-3.7.0_11-0-venus.img` (recorded `2026-12-13`), plus hardware fastboot keys (device off, hold **Volume Down + Power** -> `18d1:d00d`).
- Untouched fallback slot: slot `_a` (`boot_a`, `vendor_boot_a`, `dtbo_a`) was never written.

## Mainline Boot Attempts (`7.3.8-gd53cfe8a396f`, `2026-12-13`)

Base kernel build from `d53cfe8a3` (`./build-venus.sh --no-modules`):
- `Image` (`7b7c9c28ca047a5a91e8118022febfc3b37cb593c08cba46112fa35dfada620a`)
- `initramfs.cpio.lz4` (`f82deaff63844cb42b47ec731dc5a2abffeda58e4b26eb1fb20a0307c35b9775`, root SSH authorized key + Dropbear + BusyBox + `sudo` + `600 s` `venus_watchdog`)

| Attempt | Method | `boot.img` SHA-256 | `vendor_boot.img` SHA-256 | Host USB & timing | Outcome |
|---|---|---|---|---|---|
| #1 | `fastboot boot` RAM-only (`header_version=2`) | `2489f8fa7b308ea310d555581f814b4637c4add5706308aba22fe424485daac0` (`22,544 KB`) | — | `Bus 003 Device 094: ID 18d1:d00d`; `Sending OKAY [0.776s]`, `Booting OKAY [0.251s]`; `devnum: 94` stayed `18d1:d00d` | Ignored/rejected by Xiaomi SM8350 v3 ABL |
| #2 | Flash standalone v3 `boot_b` + `vendor_boot_b` | `fc3e9242839c031775cf93c62b064772829e8dcce034c7a2457224469d705be1` (`22,456 KB`) | `2dab7f594dc57bebeccc37856791fff9bb3f66fe3b3a5ef9df034104910f5012` (`96 KB`) | `fastboot reboot`: USB disconnected `t=1..5 s`, re-enumerated `18d1:d00d` (`devnum: 95`) at `t=6 s` | Rejected by ABL (`vendor_boot_b` missing `AVB0`/`AVBf` and `dtbo_b[31]` targets) |
| #3 | Flash `boot_b` + in-place raw mainline `dtb#0` (`--inplace-vendor-boot`) | `fc3e9242839c031775cf93c62b064772829e8dcce034c7a2457224469d705be1` | `ee493772997bdda01b499a388ef573d597ab29ace306f4adb774758794761994` (`100,663,296` B) | `fastboot reboot`: USB disconnected `t=1..5 s`, re-enumerated `18d1:d00d` (`devnum: 96`) at `t=6 s` | Rejected by ABL (`dtbo_b[31]` phandle fixups require stock `dtb#0` `/__symbols__`) |
| #4 | Flash `boot_b` + hybrid `dtb#0` (`tools/venus_hybrid_dtb.py` / `--hybrid-dtb`, `455,092 -> 476,052` B inside stock `vendor_boot_b`) | `fc3e9242839c031775cf93c62b064772829e8dcce034c7a2457224469d705be1` | `9bbdbc6e374c2d9b6871b5b85bd5a0205bc8503f6d9d4f84c87b0d7a0b1d89a5` (`100,663,296` B) | `fastboot reboot`: `t=1..7 s` none -> `t=8 s` `Bus 003 Device 097: ID 1d6b:0104` (`/dev/ttyACM0` + `enx020000835002`) | **Booted mainline Linux `7.3.8-gd53cfe8a396f`**; SSH, `sudo`, `ttyGS0`, panel log, UFS, and `601.25 s` watchdog return verified |

## Attempt #4 Verified Evidence (`7.3.8-gd53cfe8a396f`, `2026-12-13`)

- **USB composite gadget enumeration:** Host enumerated `1d6b:0104 Linux Foundation Multifunction Composite Gadget` (`Product: Xiaomi Mi 11 (SM8350)`, `Manufacturer: Omnipha`, `SerialNumber: venus-0001`) at `t=8 s` (`[944054.962726]`):
  - `rndis_host` interface `enx020000835002` (`HOST MAC 02:00:00:83:50:02`, device `02:00:00:83:50:01`, `172.16.42.2/24 <-> 172.16.42.1/24`, `ping` RTT `0.695`–`1.10 ms`, `0%` packet loss).
  - `cdc_acm` serial port `/dev/ttyACM0` wired to gadget `/dev/ttyGS0`.
  - `configfs-gadget.venus gadget.0` bound at `0.957 s` (`state=configured`, `high-speed`); BusyBox shell on `/dev/ttyGS0` started at `0.994 s`.
- **Key-only root SSH & passwordless `sudo`:**
  - Password-only authentication (`PreferredAuthentications=password PubkeyAuthentication=no`) rejected with `Permission denied (publickey).` (`rc=255`).
  - Ed25519 key login `ssh -i ~/.ssh/id_ed25519 root@172.16.42.1` succeeded: `id` -> `uid=0(root) gid=0(root) groups=0(root)`, `sudo -n id` -> `uid=0(root) gid=0(root) groups=0(root)`.
- **`ttyGS0` interactive console:** Tested directly over `/dev/ttyACM0` (`uptime 28.45 s`), returning interactive BusyBox prompt `/ #`, `id` (`uid=0`), `sudo -n id` (`uid=0`), `uname -r` (`7.3.8-gd53cfe8a396f`), `/run/boot-ok` absent, and active `sleep 600` watchdog PID `139`.
- **Display & keys (`simpledrm`, PMIC/GPIO inputs):**
  - `simple-framebuffer e2a00000.framebuffer: [drm] fb0: simpledrmdrmfb` initialized at `0.415 s` (`1440x3200`). Owner-verified panel photo (`2026-12-13 20:22 CET`, [first-boot-display-2026-12-13.jpg](images/first-boot-display-2026-12-13.jpg)) confirmed 8 penguins, kernel log, and `/ #` prompt on screen (rotated framebuffer quirk).
  - Input devices registered: `input0` `pmic_pwrkey`, `input1` `pmic_resin`, `input2` `gpio-keys` (physical key press events untested).
- **UFS storage, `ramoops`, `nvmem-reboot-mode`, thermal:**
  - `ufshcd-qcom 1d84000.ufshc-ml` (`iommu group 1`) detected `SKhynix HN8T15BZGKX016` across 6 LUNs (`sda` `235 GiB` / `sda1..sda34`, `sdb`, `sdc`, `sdd`, `sde` `3 GiB`, `sdf`) + RPMB `0:0:0:49476`.
  - `pstore` registered `ramoops@e9700000` (`0x280000`, `ecc: 16`); `nvmem-reboot-mode` bound `soc:reboot_reason`.
  - `33` thermal zones registered; `thermal_zone7..14,30` reported `binding cdev cpufreq-cpu4/7 to trip 0 failed: -22`, stock `dtbo_b[31]` `0-05` `pmic-spmi` probed `-5`, and `0..3.gpio-regulator` remained deferred.
- **Automatic `600 s` fastboot return:**
  - `/init` armed `venus_watchdog=600` (`0.834 s`, `/run/boot-ok` intentionally absent).
  - Host `dmesg` recorded gadget disconnect `[944656.213716]` (`19:28:13Z`, **`601.25 s`** after `[944054.962726]` gadget enumeration), followed `4.7 s` later by fastboot enumeration `[944660.947874]` (`19:28:19Z`, `Bus 003 Device 098: ID 18d1:d00d`, `fastboot devices`: `fastboot`).

## Post-Test Stock Restore Check (`2026-12-13`)

After the automatic fastboot return completed, stock `boot_b.img` (`0cd323d2...`) and `vendor_boot_b.img` (`e37e4ebe...`) were flashed back to slot `_b` (`OKAY` / `OKAY`), followed by `fastboot boot twrp-3.7.0_11-0-venus.img` (`Sending 'boot.img' OKAY [6.033s]`, `Booting OKAY [0.244s]`, host USB `3-2` disconnected cleanly). Unattended TWRP did not re-expose `adb` over USB without on-screen/cable interaction, so remote on-device SHA-256 readback of restored `_b` was not completed.
