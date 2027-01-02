# Detailed Hardware Measurements — Xiaomi Mi 11 (`M2011K2G`, `venus`)

Device under test: Xiaomi Mi 11 (`M2011K2G`, EEA/Global `venus_eea`), SoC `SM8350` (`lahaina`), unlocked bootloader (`verifiedbootstate=orange`), attached to `VMWARE006`. Stock firmware: MIUI 13 `V13.0.8.0.SKBEUXM` (`5.4.147-qgki`), A/B slots (`current-slot: b`, slot `_a` left untouched on stock).

[⬅ Back to status table](STATUS.md) · [🧪 Flash & measure runbook](MEASURE.md) (`1ee540728`: [#63](https://github.com/omnipha/linux-qualcomm-sm8350/issues/63), [#65](https://github.com/omnipha/linux-qualcomm-sm8350/issues/65), [#68](https://github.com/omnipha/linux-qualcomm-sm8350/issues/68), [#69](https://github.com/omnipha/linux-qualcomm-sm8350/issues/69), [#70](https://github.com/omnipha/linux-qualcomm-sm8350/issues/70), [#71](https://github.com/omnipha/linux-qualcomm-sm8350/issues/71), [#72](https://github.com/omnipha/linux-qualcomm-sm8350/issues/72), [#73](https://github.com/omnipha/linux-qualcomm-sm8350/issues/73), [#74](https://github.com/omnipha/linux-qualcomm-sm8350/issues/74), [#86](https://github.com/omnipha/linux-qualcomm-sm8350/issues/86)) · [🔀 Merge plan](MERGE-PLAN.md) ([dry run #95](https://github.com/omnipha/linux-qualcomm-sm8350/issues/95)) · [🛠️ Build](BUILD.md) · [💿 Debian rootfs](ROOTFS.md) · [🧭 Bring-up plan](BRINGUP.md)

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

## UFS Storage, ICE Inline Crypto, QSEECOM & Kernel Crypto (`7.3.8-g5ce4b60a9b4e`, `2026-12-13`, Issue `#61`)

- **Build & images (`5ce4b60a9`, `./build-venus.sh --hybrid-dtb --no-modules`):**
  - `Image`: `372a2ae60a5c1a939284ca8add593fbda33aa5cff26baad6a7eb6506199fcfe6`
  - `boot.img`: `af320730bf1c4ec4854a42bc957bc808da8475984ae22d40abbdfa1d32c9c29b`
  - `vendor_boot.img`: `e192edd5385f414261f795d6b2878ed351c5c159a669d11a4499643c33c556ec` (`dtb#0` padded `455,165 -> 476,052` B)
  - `sm8350-xiaomi-venus.dtb` (standalone `W=1` check): `a27578c32fc4aa55ee78649cd780e2441a9966b7f4f3cf5b13f2548e1be3cbbc`
- **UFS 3.1 link scaling & health (`1d84000.ufshc-ml`, `SKhynix HN8T15BZGKX016`, rev `A043`, spec `0x0310`):**
  - Enumerated all 6 LUNs (`sda` `246,636,544` 1K-blocks, `sdb` `16,384`, `sdc` `16,384`, `sdd` `32,768`, `sde` `3,145,728`, `sdf` `32,768`) with `120` GPT partitions (`sda1..sda34`, `sdb1..2`, `sdc1..2`, `sdd1..5`, `sde1..71`, `sdf1..6`).
  - Enabled SM8350 interconnects (`config_noc`, `mc_virt`, `system_noc`, `aggre1_noc`, `aggre2_noc`, `gem_noc` via `bcm_voter` `<0x87>`) and UFS `ufs-ddr` / `cpu-ufs` paths in `tools/venus_hybrid_dtb.py`.
  - Dynamic devfreq scaling (`clkscale_enable=1`, `simple_ondemand`, `75,000,000` <-> `300,000,000` Hz) verified: idle `HS_GEAR1` (`75 MHz`) transitions cleanly to **`HS_GEAR4`**, **`2` lanes**, **`FAST_MODE`**, **`HS_RATE_B`** (`300 MHz`) under `O_DIRECT` load.
  - Post-benchmark `/sys/kernel/debug/ufshcd/1d84000.ufshc-ml/` reported `saved_err=0`, `saved_uic_err=0`, `0` PHY/DataLink/Network/Transport/DME/auto-hibern8/fatal errors, `0` host resets, `0` SCSI aborts, and **`0` `arm-smmu` faults** (`dmesg`).
- **Measured read-only UFS throughput (`/dev/sda`, `O_DIRECT`):**
  - `QD=1` sequential (`256 MiB`, `4 MiB` blocks): **`753.95 MiB/s`** (`0.340 s`; cold-start `464.33 MiB/s` pre-scale)
  - `QD=4` parallel sequential (`512 MiB`, `4 × 128 MiB`, `1 MiB` blocks): **`1,032.96 MiB/s`** (`0.496 s`)
  - `QD=1` random `4 KiB` (`4,000` ops): **`9,303 IOPS`** (`36.34 MiB/s`, `0.430 s`)
  - `QD=4` random `4 KiB` (`8,000` ops): **`38,358 IOPS`** (`149.84 MiB/s`, `0.209 s`)
- **UFS Inline Crypto Engine (`1d88000.ice-ml`):**
  - `qcom-ice` detected **ICE `v3.2.0`** and **HWKM `v1`** (`raw_keys: supported`, `64` keyslots, `64`-bit DUN, `AES-256-XTS: 0x1fe00` in `/sys/block/sda/queue/crypto/`).
  - `dm-inlinecrypt` read-only test (`DM_READONLY_FLAG`, `aes-xts-plain64`, `sector_size:4096`, `iv_large_sectors`, mapped onto `/dev/sda34` with `CONFIG_BLK_INLINE_ENCRYPTION_FALLBACK` disabled) read `64 MiB` (`1 MiB` `O_DIRECT`) at **`1,056.35 MiB/s`** (`0.061 s`, **PASS**), exercising hardware ICE keyslot programming and inline decryption with zero errors or SMMU faults.
- **`QSEECOM` & kernel crypto (`qce` / ARM64 CE):**
  - `qcom_scm` detected **`qseecom` version `0x1402000`**; `qcom_qseecom` bound `qcom.tz.uefisecapp` (`xiaomi,venus` / `qcom,lahaina` allowlist entries), and `/dev/tee0` returned `TEE_IOC_VERSION` `impl_id=5` (`TEE_IMPL_ID_QSEECOM`, `impl_caps=0x0`, `gen_caps=0x0`).
  - **Mainline `qcrypto` (`qcom,sm8350-qce` at `0x1dfa000`) gap:** Upstream `drivers/crypto/Kconfig` marks `CONFIG_CRYPTO_DEV_QCE` `depends on (BROKEN && ARCH_QCOM) || COMPILE_TEST` because HLOS lacks exclusive CE access (races with TrustZone; stock `live.dts` also sets `qcom,ce-hw-shared` and `qcom,use-sw-*-algo`) and is slower than ARM64 Crypto Extensions.
  - All `/proc/crypto` selftests `passed`; userspace `AF_ALG` verification on `ARM64 CE` passed `sha256("abc")` (`826.24 MiB/s` over `64 MiB`), `xts(aes)` 4 KiB roundtrip (`xts-aes-ce`), and `cbc(aes)` 4 KiB roundtrip (`cbc-aes-ce`).
- **Fastboot return:** Returned cleanly from mainline `7.3.8-g5ce4b60a9b4e` to fastboot (`18d1:d00d`, `706b8f49`) via `/sbin/venus-reboot-fastboot`.

## Persistent Debian Rootfs on `userdata` (`7.3.8-g0f18caa5537d`, `2026-12-13`, Issue `#52`)

- **Build & image SHA-256 sums (`0f18caa55`, `./build-venus.sh --hybrid-dtb --cmdline "... root=PARTLABEL=userdata rootfstype=ext4 rw rootwait"` + `Documentation/xiaomi-venus/build-venus-rootfs.sh`):**
  - `Image` (`21,254,152` B): `dc0b9b7e57296c52b50a910f94808c1a10975a0308575c9bc1584135861d0f99`
  - `initramfs.cpio.lz4` (`1,937,303` B): `f82deaff63844cb42b47ec731dc5a2abffeda58e4b26eb1fb20a0307c35b9775`
  - `sm8350-xiaomi-venus.dtb` (hybrid, `455,205` B): `bf1324cc4d0c1e0c8444682fe4c851faf8b900566351b21eb6a82162f31d279b`
  - `boot.img` (`23,199,744` B): `73f4410eff7f03db48ae6db5b69e1c26e8ede941c4866fe0aa2774351fdb853a`
  - `vendor_boot.img` (`100,663,296` B, `dtb#0` padded `455,205 -> 476,052` B): `ce064fe7555d5f5719ad030701f243a99c99af7b7f45dbe192825c05b00b5317`
  - `venus-rootfs.ext4` (`4,294,967,296` B): `d3c48dd3ce157bf29248f2cb73d7e1a76380c0a70df3c2921b1cbc0961a54e10`
  - `venus-rootfs.simg` (Android sparse image flashed to `userdata` in 2 chunks `756,761 KB` + `719,392 KB`, `44.947 s`): `052b6abf32b8f728998e4d133b9f935ccbf61dd19bee00eb1cd4265515084a60`
  - `venus-debian-trixie-arm64.packages.txt`: `4f65e084ec1392c31cfaf16dbee478651315457835389cf35ea47c2a674fc2e3`
- **Host USB gadget observations (`VMWARE006`):**
  - Initial boot into Debian PID 1 (`systemd 257.13-1~deb13u1`): host `dmesg` enumerated `usb 3-2` (`Bus 003 Device 108: ID 1d6b:0104`, `Product: Xiaomi Mi 11 (SM8350)`, `Manufacturer: Omnipha`, `SerialNumber: venus-0001`), `cdc_acm` `/dev/ttyACM0`, and `rndis_host` `enx020000835002` (`172.16.42.2/24 <-> 172.16.42.1/24`).
  - Clean `systemctl reboot` without reflashing: host `dmesg` logged `usb 3-2` disconnect on `Device 108` (`22:13:13`) followed `6–7 s` later (`22:13:19–22:13:20`) by `Bus 003 Device 109: ID 1d6b:0104` (`/dev/ttyACM0` + `enx020000835002`).
- **Rootfs carrier, systemd & persistence across reboot:**
  - `/dev/sda34` (`PARTLABEL=userdata`, `ext4 rw,noatime`) expanded automatically via `resize2fs` on first boot to **`221G`** (`1.5G` used, `211G` avail), with `/boot/boot.img` and `/boot/vendor_boot.img` matching `/boot/SHA256SUMS` (`OK`), `755 root:root` on `/usr/lib` and `/usr/lib/modules`, and `0` failed systemd units (`systemctl --failed`).
  - `boot_id` changed cleanly across `systemctl reboot` while persistent `systemd-journald` recorded both boots (`journalctl --list-boots`):
    - Boot `-1`: `7b4f6db3-18a8-4eaf-b8bd-276b51b1ae34`
    - Boot `0`: `15652a00-d224-45c9-ab2e-9af1edb9deaa`
  - Userland changes written over SSH in boot `-1` (`/etc/venus-issue52-persist.txt`, `/home/user/issue52-persist.txt`, `/etc/ssh/sshd_config.d/98-venus-persist-check.conf`) survived into boot `0` without reflashing.
  - `/run/boot-ok` created by `venus-boot-ok.service` after verifying `usb0` (`172.16.42.1`) + `ssh.service`, disarming `venus-watchdog.service` (`600 s`).
  - `/usr/local/sbin/venus-kernel-update --boot /boot/boot.img --vendor-boot /boot/vendor_boot.img --sha256sums /boot/SHA256SUMS --dry-run` verified (`DRY-RUN OK: would write /dev/sde38 and /dev/sde50`).
- **SSH, `sudo`, lock screen & Omnipha UI stack (`deck` / `keel` / `rudder`):**
  - Password-only SSH rejected (`Permission denied (publickey).`, `rc=255`); Ed25519 key SSH works for both `user@172.16.42.1` (`uid=1000`) and `root@172.16.42.1` (`uid=0`), with passwordless `sudo -n id` -> `uid=0(root)`.
  - Installed Omnipha packages: `deck` `0.59.0-1omnipha5` (`deck-common`, `deck-mobile-tweaks`, `deck-plugins`), `keel` `0.59.0-1omnipha7`, `rudder` `0.59.0-1omnipha6` (`rudder-common`). Debian `phosh`, `phoc`, `squeekboard`, and `phosh-osk-stevia` are not installed.
  - Active session processes (`seat0`, `tty7`, `seatd` + `deck.service` + user `mobi.phosh.OSK.service`): `keel -v -S -C /etc/deck/keel.ini` (`WLR_RENDERER=pixman` on `simpledrm` `Unknown-1` `1440x3200 @ 60 Hz`, `scale = 3`), `/usr/libexec/deck --unlocked` (`Deck ready after 1.74s`), and `/usr/bin/rudder --allow-replacement`.
  - Lock screen disabled (`org.gnome.desktop.screensaver lock-enabled=false`, `org.gnome.desktop.lockdown disable-lock-screen=true`, `mobi.phosh.shell.lockscreen require-unlock=false`, `idle-delay=0`).

## Thermal Zones, Cpufreq Scaling & PMIC Temp-Alarm (`7.3.8-g2dcbfd4b1cae`, `2026-12-13`, Issue `#62`)

- **Build & OTA update (`2dcbfd4b1`, `./build-venus.sh --hybrid-dtb --cmdline "... root=PARTLABEL=userdata rootfstype=ext4 rw rootwait"` -> `venus-kernel-update`):**
  - `Image` (`21,254,152` B): `05cc0eb5dd7392951c14f98d6ef4e64c8f08e81b82ac832384f821b0a506103c`
  - `sm8350-xiaomi-venus.dtb` (hybrid, `443,824` B): `d8c4306c1036dba24bd24b9d84be4f848ebac35adaaa8ea6e7569927f63c266f`
  - `sm8350-xiaomi-venus.dtb` (standalone `W=1`): `0d0e71a7f7c9d4792bd9cb50b7da1434bdd15d9898ef7e2b7340f39b1b6e7a2f`
  - `boot.img` (`23,199,744` B): `7ae0774913a98c5e1d731b58df623225f2c5b8aed9e24be5fe2873b71df67229`
  - `vendor_boot.img` (`100,663,296` B, `dtb#0` padded `443,824 -> 476,052` B): `6821aeae1841d6c5f60d39f138d8ae2ec71472f65d45c70ba0ab2ac2dc33ffcb`
  - `modules.tar.gz`: `2474c94cdff84cbe65cbfd85ff69095da01dfd25ef55dec73616389f45649970`
  - Host `python3 -m unittest -v tools.test_venus_hybrid_dtb` passed (`1/1` OK, including `fdtoverlay` merge with stock `dtbo_b[31]`).
  - Flashed and readback-verified via `venus-kernel-update` (`/dev/sde38` `boot_b`, `/dev/sde50` `vendor_boot_b`), booted cleanly with `/run/boot-ok`, `0` failed systemd units (`deck.service`, `ssh.service`, `venus-boot-ok.service` all `active`).
- **Root causes fixed in `tools/venus_hybrid_dtb.py` & `sm8350-xiaomi-venus.dts`:**
  - **Cooling-device `-22` errors:** Replaced stock `/soc/thermal-zones` (which used downstream `0xfffffffe` limits causing `binding cdev cpufreq-cpu4/7 to trip 0 failed: -22` and `qcom,cpu-isolate` cooling stubs) with mainline SM8350 thermal zones (`tsens0` `0..14`, `tsens1` `0..13`, and PMIC `temp-alarm` zones) using `THERMAL_NO_LIMIT` (`0xffffffff`) while preserving `phandle = <0x3bf>` for `dtbo_b[31]`.
  - **`0-05` `pmic-spmi` `-5` & VADC stall:** SPMI SID 5 (`qcom,pmr735b@5`) failed `pmic_spmi_load_revid()` reading `0x104` with `transaction failed (0x3)` (SPMI NACK), no `smpe*`/`ldof*` PMR735B regulators exist in stock `live.dts`, and sampling SID 5 VADC channels (`0x500`, `0x501`, `0x503`) stalled subsequent `pmk8350_vadc` conversions at stale `0x2412` (`599.1 mV` / `24.4 °C`). Pre-disabled `qcom,pmr735b@5` and stock `dtbo_b[31]` `vadc@3100` / `qcom,temp-alarm@a00` in hybrid DTB, added clean `adc-ml@3100` + `temp-alarm-ml@a00` nodes, and dropped `pmr735b.dtsi` from `sm8350-xiaomi-venus.dts`.
  - **`gpio-regulator` deferrals:** Pre-disabled `dtbo_b[31]` camera `/soc/gpio-regulator@0..3` (`vin-supply` pointing to unbound stock `rpmh-vrm-regulator` nodes) until `#71` (Cameras).
  - Post-boot verification: `0` `binding cdev` errors, `0` `pmic-spmi` errors, `0` `gpio-regulator` deferrals (`/sys/kernel/debug/devices_deferred` lists only `6046000.replicator` and `6b06000.replicator`), and SPMI `0-00..0-04` all bound to `pmic-spmi`.
- **Thermal zones & PMK8350 VADC (`iio:device0`):**
  - `33` thermal zones registered (`thermal_zone0..32`: `29` TSENS + `pm8350-thermal` `29.445 °C`, `pm8350b-thermal` `29.780 °C`, `pm8350c-thermal` `37.000 °C` digital stage, `pmr735a-thermal` `26.402 °C`).
  - `3` CPUfreq cooling devices bound across all `12` CPU zones: `cooling_device0` (`cpufreq-cpu0`, max `15`, bound to `cpu0..3-thermal`), `cooling_device1` (`cpufreq-cpu4`, max `15`, bound to `cpu4..6-top/bottom-thermal`), `cooling_device2` (`cpufreq-cpu7`, max `18`, bound to `cpu7-top/bottom-thermal`).
  - `12` verified `iio:device0` VADC channels at idle: `pmk8350_ref_gnd` `0 uV`, `pmk8350_vref_1p25` `1000.1 mV`, `pmk8350_die_temp` `27.472 °C`, `pmk8350_xo_therm` `28.131 °C`, `pm8350_die_temp` `29.378 °C`, `pm8350_msm_therm` `31.707 °C`, `pm8350b_die_temp` `29.646 °C`, `pmr735a_die_temp` `26.168 °C`, `pm8350_vph_pwr` `4.456 V`, `pm8350b_vph_pwr` `4.461 V`, `pm8350b_vbat_sns` `4.423 V`, `pm8350b_usb_in_v_div_16` `5.086 V`.
- **`cpufreq` OPP sweep & compute scaling (`qcom-cpufreq-hw`, pinned active load):**
  - `policy0` (`cpu0..3`, `16` OPPs): `300.0 MHz` (EPSS hardware L=15 reads `288.0 MHz`) and `403.2`–`1804.8 MHz` (`15/15` exact `hw=req`); `2M`-iter Python loop on `cpu0` ran `7763 ms` at `288.0 MHz` vs `1375 ms` at `1804.8 MHz` (`5.65×`).
  - `policy4` (`cpu4..6`, `16` OPPs): `710.4`–`2419.2 MHz` (`16/16` exact `hw=req`); `2M`-iter Python loop on `cpu4` ran `762 ms` at `710.4 MHz` vs `235 ms` at `2419.2 MHz` (`3.24×`).
  - `policy7` (`cpu7`, `19` OPPs): `844.8`–`2841.6 MHz` (`19/19` exact `hw=req`); `2M`-iter Python loop on `cpu7` ran `581 ms` at `844.8 MHz` vs `191 ms` at `2841.6 MHz` (`3.04×`).
- **Controlled 8-thread thermal burn (`25.2 s`, `schedutil`) & passive-trip cooling:**
  - Idle baseline: `cpu5-top` `33.7 °C` (`cpu0` `31.7 °C`, `cpu4-top` `32.7 °C`, `cpu7-top` `31.1 °C`), `pm8350` `27.2 °C`, `pm8350b` `27.7 °C`, `pmr735a` `24.3 °C`, `pmk8350_xo_therm` `27.7 °C`, `pm8350_msm_therm` `29.2 °C`.
  - Under 8-thread CPU burn, hardware EPSS LMh DCVSH (`dcvsh-irq-4` = 2, `dcvsh-irq-7` = 2 in `/proc/interrupts`) engaged cleanly, capping `policy4` from `2112.0` down to `1670.4`–`1881.6 MHz` and `policy7` from `2496.0` down to `2035.2`–`2265.6 MHz` while holding peak TSENS temperature at **`73.1 °C`** (`t=18.1 s`, `cpu6-bottom-thermal`; `cpu0` `65.8 °C`, `pm8350` `45.5 °C`, `pm8350b` `36.5 °C`, `pmr735a` `36.1 °C`, `pmk8350_xo_therm` `30.0 °C`, `pm8350_msm_therm` `49.8 °C`), cooling back to `38.3 °C` within `6 s` after stopping the load.
  - Kernel `step_wise` `90 °C` passive-trip cooling verified via `emul_temp = 92000` under pinned load across all 3 clusters (`cpu0-thermal` `cooling_device0` `0 -> 1`, `1804.8 -> 1708.8 MHz`; `cpu4-top-thermal` `cooling_device1` `0 -> 1`, `2419.2 -> 2342.4 MHz`; `cpu7-top-thermal` `cooling_device2` `0 -> 1`, `2841.6 -> 2764.8 MHz`; all restored `cur_state = 0` and max OPP on clearing `emul_temp = 0`).

## Native Display Panel & Backlight (`M2011K2G`, `7.3.8-g75d66d1538fd`, `2026-12-13`, Issue `#64`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `138e80bb-38ff-4d5b-809a-c5aab3cc7347`) running `7.3.8-g75d66d1538fd` (commit `75d66d153`, `2026-12-13`, OTA-updated onto slot `_b` `/dev/sde38` and `/dev/sde50` with `/lib/modules/7.3.8-g75d66d1538fd` and verified by `/usr/local/sbin/venus-ufs-verify`, `0` failed systemd units, `/run/boot-ok` present):

- **Artifact SHA-256 (`out/dist-venus/SHA256SUMS`):**
  - `Image`: `49f6ee834640153e966cb2d8189646718230bf7929a8d7789aade5cfe91ae1bb`
  - `sm8350-xiaomi-venus.dtb`: `f825cac20b40b9a9804ed7a1cb59022c6ddfd0ab89e077774813eba3d85b3b53`
  - `boot.img` (`23199744 B`): `1b423dca206afc31a05f03020a4ed5c364650f3990e62c1d260445e3d36c158a`
  - `vendor_boot.img` (`100663296 B`, hybrid DTB#0 `434168 B` padded to `476052 B`): `a39490ef9fed3fa6b578716de01c24fe2555d442548397183786e0bbd7eb12c2`
  - `modules.tar.gz`: `d6473ab33cf43d61b8027707a35e28d5323265c2a2663ed8b7cb894a157243e5`
- **Panel & DT wiring:**
  - `xiaomi,venus-38-08-0a` (`drivers/gpu/drm/panel/panel-xiaomi-venus-38-08-0a.c`) matching stock `qcom,mdss_dsi_k2_38_08_0a_mp_dsc_cmd` (`1440×3200 @ 120 Hz`, `htotal=1536`, `vtotal=3280`, `604570 kHz` pixel clock, `71×158 mm`, 4-lane DSI command mode, DSC 1.1 `720×50` slice × `2` slices/pkt, `8 bpp`, `10 bpc` / `line_buf_depth=9` using DSC 1.1 pre-SCR 8-bpc/8-bpp RC parameters).
  - Supplies & GPIOs: `vddio` (`pm8350c_l12` `1.8 V`), `vdd` (`pm8350c_l13` `3.0 V`), `vddd` (`TLMM GPIO 83`, `1.2 V`), `avdd` (`TLMM GPIO 12`, `5.5 V`, `233 µs` ramp), `reset-gpios` (`TLMM GPIO 24`, `GPIO_ACTIVE_LOW`), and TE `mdp_vsync` (`TLMM GPIO 82`).
  - `tools/venus_hybrid_dtb.py` also disables stock `/soc/qcom,kgsl-3d0@3d00000` + `/soc/kgsl-smmu@3da0000` (preventing deferred `a6xx_gpu_init` `BUG_ON(!node)` until Adreno GPU bring-up) and pre-disables `dtbo_b[31]` `qcom,dsi-display-primary` so `disp_cc-sm8250` completes `sync_state()`.
- **DRM / DPU / DSI / SMMU measurements:**
  - `simpledrm` bound at `0.337055 s` (`e2a00000.framebuffer`) and handed off cleanly to `msm`: `msm_dpu ae01000.display-controller: bound ae94000.dsi (ops dsi_ops)` at `0.741794 s`, `Initialized msm 1.13.0` on minor `1` at `0.751753 s`, `fb0: msmdrmfb frame buffer device` at `1.035976 s`.
  - `/dev/dri/card1` + `renderD128` active; `card1-DSI-1`: `status=connected`, `enabled=enabled`, `dpms=On`, `modes=1440x3200`; `fb0`: `1440,3200`, `32 bpp`, `stride=5760`.
  - `/sys/kernel/debug/dri/1/crtc-0/status` & `encoder-0/status`: `crtc:91` `1440×3200` dual-LM (`mixer:0` & `mixer:1` `720×3200`, `dsc=91 91`, `sspp_8` multirect), `INTF_MODE_CMD`, `vsync: 808`, `underrun: 0`.
  - Clocks (`/sys/kernel/debug/clk/clk_summary`): `dsi0vco_clk` `1,133,566,845 Hz`, `dsi0_phy_pll_out_dsiclk` / `disp_cc_mdss_pclk0_clk` `188,927,808 Hz`, `dsi0_phy_pll_out_byteclk` / `disp_cc_mdss_byte0_clk` `141,695,855 Hz`, `disp_cc_mdss_byte0_intf_clk` `70,847,928 Hz`, `disp_cc_mdss_mdp_clk` `460,000,000 Hz`.
  - `/proc/interrupts`: `0` `arm-smmu` global or context faults across GICv3 `96..97` and `129..144`, `1303` `msm_mdss` and `346` `dsi_isr` interrupts; `0` DSI PLL or DPU errors in `dmesg`.
- **Upright orientation & Wayland compositor (`keel`/`deck`/`rudder`):**
  - `seatd` (`373`), `keel` (`522`), `deck` (`571`), `rudder` (`610`) active; `keel` scans out `XR24` `1440×3200` (`pitch 5760`, `rotation=1`) on `plane-0`.
  - `wlr-randr`: `DSI-1` `1440x3200 px, 120.000000 Hz (preferred, current)`, `71x158 mm`, `Transform: normal`, `Scale: 3.000000`.
- **Backlight & panel DCS readback (`/sys/class/backlight/ae94000.dsi.0`, `type=raw`, `max_brightness=2047`):**
  - Stepping `brightness` across `64`, `128`, `276`, `512`, `1024`, `2047`, `0`, `276` updated `actual_brightness` identically and read back via `panel_state` (`MIPI_DCS_GET_POWER_MODE` / `GET_CONTROL_DISPLAY` / big-endian `GET_DISPLAY_BRIGHTNESS`): `rddpm=0x9c(1)`, `rdctrld=0x20(1)`, `rddisbv=0x0040(64)`, `0x0080(128)`, `0x0114(276)`, `0x0200(512)`, `0x0400(1024)`, `0x07ff(2047)`, `0x0000(0)`, and restored `0x0114(276)`.
  - `bl_power=4` -> `rddisbv=0x0000(0,2)` (`saved_bl=276`); `bl_power=0` restored `rddisbv=0x0114(276,2)`.

## Adreno 660 GPU & GMU (`M2011K2G`, `7.3.8-g0f3fe922d8c7`, `2026-12-13`, Issue `#66`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `07fbb3aa-c912-4c36-8b17-7b1c29c477fc`) running `7.3.8-g0f3fe922d8c7` (commit `0f3fe922d`, `2026-12-13`, OTA-updated onto slot `_b` `/dev/sde38` and `/dev/sde50` with `/lib/modules/7.3.8-g0f3fe922d8c7`, verified by `/usr/local/sbin/venus-ufs-verify`, `/proc/sys/kernel/tainted` = `0`, `0` failed systemd units, `/run/boot-ok` present):

- **Artifact SHA-256 (`out/dist-venus/SHA256SUMS`):**
  - `Image`: `adf842e9d5b454de55aa116fdcaff7000cbe7746821b2ebd657cab3a415db498`
  - `sm8350-xiaomi-venus.dtb` (hybrid, `436,672` B): `64b601876b34954e517300a08a02014938d3f3eee14d36ece9b2fd16187c1895`
  - `sm8350-xiaomi-venus.dtb` (standalone `W=1`): `9a99409950ffa4ae741ec457597d2a6979edb28a5bff6c03c84b10bba011d189`
  - `boot.img` (`23,199,744` B): `d4cc15229769f400ee631bec924ac1f7efce2acbd6fb96b2c4b75cfed5e361f7`
  - `vendor_boot.img` (`100,663,296` B, `dtb#0` padded `436,672 -> 476,052` B): `4453303326eb617f47a108387112c8fd1de4586b18aeb4a2f403c532109f8240`
  - `modules.tar.gz`: `f60050fce6c368e17d24dc3ef290a993b242c6f3bc892f6b29507c245c406f35`
  - Host `python3 -m unittest -v tools.test_venus_hybrid_dtb` passed (`1/1` OK, including `fdtoverlay` merge with stock `dtbo_b[31]`).
- **DT wiring & firmware staging (outside git):**
  - `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`: enabled `&gpu` and set `&gpu_zap_shader` `firmware-name = "qcom/sm8350/a660_zap.mbn"`, matching `pil_gpu_mem: memory@8e71a000` (`0x2000` B) and `&removed_mem` (`0xd8800000`, `0x8200000` B).
  - `tools/venus_hybrid_dtb.py`: replaced stock `qcom,gpucc@3d90000` (`phandle <0x32>`), `kgsl-smmu@3da0000` (`iommu@3da0000`, `phandle <0xea>`), and `qcom,kgsl-3d0@3d00000` (`gmu@3d6a000` + `gpu@3d00000`, `phandle <0x71>`, `zap-shader` `memory-region = <0x296>`) with mainline SM8350 nodes, updated `/__symbols__` (`msm_gpu`, `kgsl_smmu`), wired `gpu-top-thermal` / `gpu-bottom-thermal` to `<0x71 0xffffffff 0xffffffff>`, and pre-disabled legacy `qcom,kgsl-iommu@3da0000` and `qcom,gmu@3d69000`.
  - Staged `venus`-signed firmware from `vendor_b/firmware/` (inside `super` `/dev/sda29`, mounted read-only) into rootfs `/lib/firmware/qcom/`: `a660_gmu.bin` (`55,256` B), `a660_sqe.fw` (`40,496` B), and `sm8350/a660_zap.mbn` (`14,264` B, plus `.mdt`/`.b00..b02`).
- **Kernel probe, GMU, SMMU & thermal cooling:**
  - `OF: reserved mem: 0x000000008e71a000..0x000000008e71bfff (8 KiB) nomap non-reusable pil_gpu_region@8e71a000`.
  - `arm-smmu 3da0000.iommu` (`Stage-1: 48-bit VA -> 36-bit IPA`, `7` context banks, `preserved 0 boot mappings`) added `3d6a000.gmu` (IOMMU group `1`) and `3d00000.gpu` (IOMMU group `2`).
  - `msm_dpu ae01000.display-controller: bound 3d00000.gpu (ops a3xx_ops)` at `0.806883 s`; first DRM open loaded `qcom/a660_sqe.fw`, `qcom/a660_gmu.bin`, and `qcom/sm8350/a660_zap.mbn`, logging `[drm] Loaded GMU firmware v3.1.8` at `9.865791 s`.
  - `/sys/kernel/debug/dri/1/gpu`: `gpu-initialized: 1`, `revision: 660 (06060001)`, `rbbm-status: 0x00000000`, `last-fence == retired-fence` (`2435`), `rptr == wptr` (`11`).
  - `cooling_device3` (`devfreq-3d00000.gpu`, `max_state=9`, `cur_state=0`) bound cleanly to `thermal_zone16` (`gpu-top-thermal`, `32.5 °C`) and `thermal_zone17` (`gpu-bottom-thermal`, `32.2 °C`).
- **`devfreq` OPP enumeration & scaling (`/sys/class/devfreq/3d00000.gpu`):**
  - `available_governors`: `userspace simple_ondemand`; all `10` SM8350 OPPs (`315`, `379`, `443`, `491`, `540`, `608`, `676`, `738`, `778`, `840` MHz) stepped cleanly via `userspace` governor with `cur_freq == req` (`10/10`).
  - Under `simple_ondemand` during rendering tests, `trans_stat` recorded `21` dynamic transitions across `[315, 443, 676, 840]` MHz (`9,892 ms` at `315 MHz`, `36 ms` at `443 MHz`, `272 ms` at `676 MHz`, `520 ms` at `840 MHz`).
- **Mesa `freedreno` `FD660` rendering, Wayland `keel` & error checks:**
  - `eglinfo.aarch64-linux-gnu -B` (GBM, Wayland, Surfaceless, Device `#0`): `EGL API version: 1.5` (`Mesa Project`), `OpenGL core profile vendor: freedreno`, `renderer: FD660`, `OpenGL 4.6 (Core Profile) Mesa 25.0.7-2+deb13u1`, `OpenGL ES 3.2 Mesa 25.0.7-2+deb13u1` (`GLSL ES 3.20`). Vulkan ICD (`mesa-vulkan-drivers`) was not installed on the `0f18caa55` rootfs (`/usr/share/vulkan/icd.d` empty), so Vulkan was not tested on-device; `mesa-vulkan-drivers` (`25.0.7-2+deb13u1`) and `vulkan-tools` (`1.4.304.0+dfsg1-1`) are now staged in `build-venus-rootfs.sh` (`#101`) with on-device measurement pending.
  - `keel` (`495`, `deck.service.d/10-venus-deps.conf` without `WLR_RENDERER=pixman`) runs hardware `GLES2` (`freedreno` `FD660`, `OpenGL ES 3.2 Mesa 25.0.7-2+deb13u1`) on `DSI-1` (`1440×3200 @ 120.000 Hz`).
  - `es2gears_wayland.aarch64-linux-gnu` inside the live `keel` Wayland session rendered `500 frames in 5.0 seconds = 99.940 FPS`.
  - Standalone GBM + `EGL 1.5` + `OpenGL ES 3.2` (`renderD128`) 48-iter Julia-set shader benchmark (`1440×3200`) rendered `300` frames in `0.330 s` (**`909.36 FPS`**, center pixel `RGBA=(127,238,17,255)`, `glErr=0x0`).
  - `GICv3 332 gpu-irq` incremented `502 -> 2300` (`+1798`), `total_smmu_faults=0` across all `arm-smmu` IRQs, and `0` GPU hangs/faults/context faults in `dmesg`.

## USB 3.x QMP PHY, DRD/OTG, Type-C UCSI, FSA4480 & ADSP Gadget Recovery (`M2011K2G`, `7.3.8-g5c44e84012cd`, `2026-12-14`, Issue `#67`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `3b7ccf18-1a77-4999-9dea-1630a245ddbd`) running `7.3.8-g5c44e84012cd` (commit `5c44e8401`, `2026-12-14`, OTA-updated onto slot `_b` `/dev/sde38` and `/dev/sde50` with `/lib/modules/7.3.8-g5c44e84012cd`, verified by `/usr/local/sbin/venus-ufs-verify`, `/proc/sys/kernel/tainted` = `0`, `0` failed systemd units, `/run/boot-ok` present, `devices_deferred` containing only the two CoreSight replicators `6046000.replicator` and `6b06000.replicator`):

- **Artifact SHA-256 (`out/dist-venus/SHA256SUMS`):**
  - `Image`: `881ff8a03db03d5b5d50daf2d987098eddc20f83bd8a16c9fad179fb2ef06c9a`
  - `sm8350-xiaomi-venus.dtb` (hybrid, `438,356` B): `ceaf64574b9fb9d640d13fdd6fcd1e491d5649d02b56e686181fa333bcc54732`
  - `boot.img` (`23,199,744` B): `02e09ba32f6f729e4fbddbca4e674f5d397c5e760be054002b0f0fd974fb7cfc`
  - `vendor_boot.img` (`100,663,296` B, `dtb#0` padded `438,356 -> 476,052` B): `74cf9a969f229748bbe4f281ad8fb5af5b6c19f39eba94e20d5e0623c9264a19`
  - `modules.tar.gz` (`3,969,713` B): `d7a493862f25f7f0d72f3d83254d24bf6004aef2d66e55c98bc1f222c62b00b8`
  - Host `python3 -m unittest -v tools.test_venus_hybrid_dtb` passed (`1/1` OK, including `fdtoverlay` merge with stock `dtbo_b[31]`).
- **Stock comparison & DT / hybrid DTB wiring:**
  - Stock `live.dts` + `dtbo_b[31]` (`fragment@77`, `fragment@78`, `fragment@14`) wire `ssusb@a600000` (`extcon` on `qcom,msm-eud@88e0000`, `high-speed` with `ssphy@88e8000` disabled in `dtbo_b[31]`), `ssphy@88e8000` (`pm8350_l1`/`l6`, `gpio81` port select), and `fsa4480@42` on `i2c@a94000` (`qupv3_se13_i2c`, enabled in `dtbo_b[31]`, GPI DMA via `a00000`).
  - Wired `sm8350-xiaomi-venus.dts` and `tools/venus_hybrid_dtb.py`: mainline `phy-ml@88e8000` (`qcom,sm8350-qmp-usb3-dp-phy`, `vdda-phy` = `vreg_l1b_0p88`, `vdda-pll` = `vreg_l6b_1p2`, `orientation-switch`), `usb-ml@a6f8800` / `usb@a600000` (`dr_mode = "otg"`, `usb-role-switch`, `role-switch-default-mode = "peripheral"`, `maximum-speed = "super-speed"`, dropped `qcom,select-utmi-as-pipe-clk`), `dma-controller-ml@a00000` (`qcom,sm8350-gpi-dma`), `geniqup-ml@ac0000` / `i2c-ml@a94000` / `typec-mux@42` (`fcs,fsa4480`, `vcc-supply = <&vreg_bob>`, `mode-switch`, `orientation-switch`), `qcom,pmic_glink` (`qcom,sm8350-pmic-glink`, `orientation-gpios = <&tlmm 81 GPIO_ACTIVE_HIGH>`, `usb-c-connector` with `ports` `0..2`), `qcom,qmp-aop@c300000` (`qcom,sm8350-aoss-qmp` with legacy `mboxes` stripped from QMP consumers), and `remoteproc-ml@3000000` (`qcom,sm8350-adsp-pas`, `firmware-name = "qcom/sm8350/adsp.mdt"`), pre-disabling conflicting stock `lpass@17300000`, `gpi-dma@a00000`, `qupv3_1_geni_se@ac0000`, and stripping `compatible` on stock `i2c@a94000`.
- **Probing, QMP PHY clocks/regulators & UCSI / FSA4480:**
  - Bound drivers: `88e8000.phy-ml` -> `qcom-qmp-combo-phy`, `a600000.usb` -> `dwc3`, `a6f8800.usb-ml` -> `dwc3-qcom-legacy`, `a00000.dma-controller-ml` -> `gpi`, `a94000.i2c-ml` -> `geni_i2c`, `0-0042` -> `fsa4480` (`consumer:typec:port0`), `c300000.qcom,qmp-aop` -> `qcom_aoss_qmp`, `soc:qcom,pmic_glink` -> `qcom_pmic_glink`, `pmic_glink.ucsi.0` -> `ucsi_glink.pmic_glink_ucsi`, `pmic_glink.altmode.0` -> `pmic_glink_altmode.pmic_glink_altmode` (with `aux_hpd_bridge.dp_hpd_bridge.0`, `0` oops or SMMU faults), `3000000.remoteproc-ml` -> `qcom_q6v5_pas`.
  - Supplies & clocks active: `vreg_l1b_0p88` (`912 mV`), `vreg_l6b_1p2` (`1200 mV`), `vreg_bob` (`3032 mV`), `88e8000.phy-ml::pipe_clk` / `gcc_usb3_prim_phy_pipe_clk` (`125,000,000 Hz`), `gcc_usb3_prim_phy_aux_clk` / `com_aux_clk` (`19,200,000 Hz`), `gcc_usb30_prim_master_clk` (`200,000,000 Hz`).
- **USB speed & BOS descriptor (`M2011K2G` + `VMWARE006`):**
  - Device UDC: `/sys/class/udc/a600000.usb/{state,maximum_speed,current_speed}` = `configured`, `super-speed`, `high-speed` (`DCTL = 0x8cf00000`, `DSTS = 0x00026b48`, `GCTL = 0x00102000`, `GUSB3PIPECTL(0) = 0x030c1002`).
  - Host `lsusb -v -d 1d6b:0104` confirmed `bcdUSB 2.10` with Binary Object Store (`USB 2.0 Extension` + `SuperSpeed USB Device Capability`, `wSpeedsSupported 0x000f`, `5Gbps`), enumerating at `High Speed (480Mbps)` on `Bus 003.Port 002` (`usb3-port2`), while `VMWARE006` companion `usb4-port2` (`10000M`, `connect_type: hotplug`) stayed `not attached` (consistent with stock `dtbo_b[31]` disabling `ssphy@88e8000` / USB 2.0-only Type-C wiring on phone/cable).
- **Type-C / UCSI readout (`/sys/class/typec/`):**
  - `port0`: `orientation=reverse`, `data_role=host [device]`, `power_role=source [sink]`, `power_operation_mode=usb_power_delivery`, `usb_typec_revision=1.3`, `usb_power_delivery_revision=3.0`, `usb_capability=usb2 [usb3]`, `supported_accessory_modes=analog_audio debug`, `vconn_source=no`, `waiting_for_supplier=0`.
  - `port0-partner`: `accessory_mode=none`, `supports_usb_power_delivery=yes`.
  - Physical cable flip (`orientation=normal`) and external DP/host peripheral attachment remain untested in unattended setup.
- **Unattended self-recovering OTG role-switch (`/sys/class/usb_role/a600000.usb-role-switch/role`):**
  - Switching `device` -> `host` logged `GCTL = 0x00101000`, `DSTS = 0x00d7f114`, and `xhci-hcd.1.auto` (`irq 166`) registering `usb1` (`speed=480`, 1 port) and `usb2` (`speed=10000`, `Host supports USB 3.1 Enhanced SuperSpeed`, 1 port).
  - Switching `host` -> `device` restored `role=device`, `mode=device`, `a600000.usb/state=configured`, and `usb0` (`172.16.42.1/24`), with host SSH immediately re-established.
- **ADSP boot & peripheral gadget persistence (`venus-remoteproc.service`):**
  - ADSP firmware + PD JSON maps (`adsp.mdt`, `adsp.b00..b25`, `adspr.jsn`, `adspua.jsn`) staged read-only from `modem_b` into `/lib/firmware/qcom/sm8350/`; `qcom_q6v5_pas` blacklisted from udev coldplug via `/etc/modprobe.d/venus-remoteproc.conf` and ordered after `ssh.service` via `venus-remoteproc.service` before `venus-boot-ok.service`.
  - `remoteproc0` (`adsp`) transitioned `running` at `4.725 s` with `PDR: Indication received from msm/adsp/charger_pd, state: 0x1fffffff` at `4.758 s`; `venus-adsp-usb-recover.sh` cleanly rebound `a600000.usb` (`/run/adsp-usb-recover.log`: `a600000.usb state=configured`), restoring `1d6b:0104` (`rndis usb0` on `172.16.42.1/24` + `acm.usb0` -> `/dev/ttyGS0`) on `Bus 003` (`4.7 s` reconnect gap in host `dmesg`), `venus-boot-ok` created `/run/boot-ok` at `11.964 s`, `ssh` active, and `0` failed systemd units.

## STMicroelectronics FTS5 SPI Touchscreen (`M2011K2G`, `7.3.8-gbd43d5fc456f`, `2026-12-13`, Issue `#65`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `03fe0aba-a60e-4bdc-9b73-74fa354b6834`) running `7.3.8-gbd43d5fc456f` (commit `bd43d5fc4`, `2026-12-13`, OTA-updated onto slot `_b` `/dev/sde38` and `/dev/sde50` with `/lib/modules/7.3.8-gbd43d5fc456f` and verified by `/usr/local/sbin/venus-ufs-verify`, `0` failed systemd units, `/run/boot-ok` present):

- **Artifact SHA-256 (`out/dist-venus/SHA256SUMS`):**
  - `Image`: `8713821611408c9a4b27da62b880c2e9156ca522472ffa985f9f46f07b5f57d3`
  - `sm8350-xiaomi-venus.dtb` (hybrid, `435,404` B padded to `476,052` B): `f5c6af5351368d98cfb1317c2ae4f966331ec5d0664e2c776f8db76e3a32d808`
  - `boot.img` (`23,199,744` B): `3ed55c8bd43f96d264dca5bcae98b5236c71ad0047199b2934a76135068fef46`
  - `vendor_boot.img` (`100,663,296` B): `a5cb3539f7da0a392bb246560e8b705ac2982ac8c9bfbae108bd65f5f6798f46`
  - `modules.tar.gz`: `52c76ebacf19c00dc014e0f4842ed4a0fa7f377bcd906f26d16833d34e9d15a7`
- **Upstream `stmfts` non-applicability & driver architecture (`drivers/input/touchscreen/stmfts_spi.c`):**
  - Upstream `drivers/input/touchscreen/stmfts.c` supports older FTM3/FTM4 controllers over I2C only (`0x80`/`0x86` opcodes, `0x02..0x05`/`0x10`/`0x11` event IDs). Xiaomi Mi 11 uses an STMicroelectronics **FTM5 (FTS v5.21)** controller over 4-wire SPI (`0xFB`/`0xFA` HW register access with 1 dummy byte, `0xA7` framebuffer read, `0x87` FIFO read, `0xA0` scan mode, `0xA4` system command, FTM5 events `0x03`/`0x13`/`0x23`/`0x33`/`0x43`/`0xF3`).
  - `CONFIG_TOUCHSCREEN_STMFTS_SPI=y` (`st,ftm5-spi`) implements DMA-safe full-duplex SPI transfers, hardware reset + 4-wire SPI fallback, `SysInfo` readback, incremental MT-B slot reporting (`INPUT_MT_DIRECT` without `INPUT_MT_DROP_UNUSED`), and `devm_request_threaded_irq` (`IRQF_ONESHOT`).
- **QUPv3 SE11 SPI, GPI DMA, pinctrl & regulators:**
  - Enabled `gpi_dma1` (`a00000.dma-controller-ml`, `dma0chan0..15`, `iommu group 9`), `qupv3_id_1` (`ac0000.geniqup-ml`, `iommu group 10`), and `spi11` (`a8c000.spi-ml`, `qup11` on `gpio48..51`, `qup_opp_table_100mhz` on `RPMHPD_CX`). SE11 operates in `GENI_SE_FIFO`/`GENI_SE_DMA` mode (`GICv3 388`, `21` interrupts) with zero SPI/SMMU errors; stock `/soc/spi@a8c000` is neutralized in `tools/venus_hybrid_dtb.py` so `dtbo_b[31]` merges cleanly and `gcc` no longer waits on `a8c000.spi` `sync_state()`.
  - Regulators & GPIOs (`hwlevel=MP`): `vdd` = `vreg_l2c_1p8` (`1,800,000` uV, `enabled`), `avdd` = `touch_avdd` (`gpio = <&tlmm 132 GPIO_ACTIVE_HIGH>`, `3,300,000` uV, `enabled`; stock `/soc/touch_avddsource_vreg` pre-disabled), `reset-gpios` = `gpio22` (`out high`), IRQ = `gpio23` (`in high`, `IRQ_TYPE_LEVEL_LOW`).
- **Measured SPI probe, chip ID / FW readback, IRQ & `/dev/input/event2` capabilities:**
  - `dmesg`: `stmfts_spi spi0.0: ST FTS5 SPI chip_id=0x3639 fw=0x0083(hw 0x0083) cfg=0x0047 proj=0x0000 res=3199x1439 irq=148 freq=7000000`.
  - Sysfs (`/sys/bus/spi/devices/spi0.0/`): `chip_id=0x3639`, `fw_version=0x0083 (hw 0x0083, svn 0x4654)`, `cfg_version=0x0047 (project 0x0000, cx 0xffff)`, `resolution=3199x1439 (tx=16 rx=36)`.
  - `/proc/bus/input/devices` (`event2`, `stmfts_spi`, `Bus=001c Vendor=0483 Product=3639 Version=0083`, `Phys=spi0.0/input0`, `INPUT_PROP_DIRECT`): `BTN_TOUCH`, `ABS_X`/`ABS_MT_POSITION_X` `0..1439`, `ABS_Y`/`ABS_MT_POSITION_Y` `0..3199`, `ABS_MT_SLOT` `0..9`, `ABS_MT_TOUCH_MAJOR` `0..1439`, `ABS_MT_TOUCH_MINOR` `0..3199`, `ABS_MT_ORIENTATION` `-90..90`, `ABS_MT_TRACKING_ID` `0..65535`; attached to `seat0` in `libinput list-devices`.
  - `/proc/interrupts`: `148: 0 ... msmgpio 23 Level spi0.0`.
- **Pending supervised verification:** Live `evtest` finger touch events (`ABS_MT_POSITION_X/Y` and `IRQ 148` increment) were not captured in this unattended run because no human operator was present at `M2011K2G` (`IRQ 148` count `0` and `0` events = no physical touch applied).

## WCN6855 / QCA6490 WLAN & Bluetooth (`M2011K2G`, `7.3.8-g760b332eef7a`, `2026-12-14`, Issue `#68`)

- **Build & Artifacts (`--hybrid-dtb`, commit `760b332ee`, `2026-12-14`):**
  - `Image` SHA-256: `8230bee02e0f326ce9fdc65c158df777078a1e8a19fb7aa414e8025d99f617fd`
  - `Image.gz` SHA-256: `dccbc332b7696fd57876b53b1e8a44cd9bcc69d975a36604f7b7d8521bacd67b`
  - `sm8350-xiaomi-venus.dtb` (`436,427` B hybrid DTB, padded `476,052` B) SHA-256: `2ff3604477eb0455dfcadb652b2df7861a5495d3f567b6a15b965b5dbae17e5f`
  - `boot.img` (`23,199,744` B) SHA-256: `838a8d19b0a9c47176dbcfe11f11f155e099a76e83fea31237a75a5ecb4fefbf`
  - `vendor_boot.img` (`100,663,296` B) SHA-256: `66129703194ff67fa696fceea83ac2e0feb51766ec97f3ae3382ee0dde3e727a`
  - `modules.tar.gz` SHA-256: `2ca9379500d3657070d617045bf247e26164bbe4226181474816f668d5b03c90`
  - Unit check: `python3 -m unittest -v tools.test_venus_hybrid_dtb` passed (`Ran 1 test ... OK`); `sm8350-xiaomi-venus.dtb` compiled with `W=1` without new warnings.
- **Cold-boot validation (`boot_id` `fcc8d37b-200e-4839-b427-19ef203350e0`):**
  - `systemctl is-system-running` = `running`, `0` failed units (`venus-wifi-init`, `venus-bt-init`, `venus-remoteproc`, `venus-boot-ok` all `active (exited)`; `bluetooth`, `NetworkManager`, `deck` `active (running)`), `/run/boot-ok` present.
  - `tainted=0`, `0` SMMU faults, `0` kernel warnings; `devices_deferred` contains only `6046000.replicator` and `6b06000.replicator`.
  - Enabled regulators for PCIe/WCN6855: `vreg_l5b_0p88` (`880 mV`), `vreg_l6b_1p2` (`1200 mV`), `vreg_s2e_0p85` (`852 mV`), `vreg_l7e_2p8` (`2800 mV`), `vreg_s10b_1p8` (`1800 mV`), `vreg_s1c_1p86` (`1808 mV`), `vreg_s11b_0p95` (`752 mV`), `vreg_s12b_1p25` (`1224 mV`).
- **Staged stock firmware on target `userdata` rootfs (read-only from `modem_b` & `bluetooth_b`, untracked outside git):**
  - `/lib/firmware/ath11k/WCN6855/hw1.1/amss.bin` (`5,236,304` B, SHA-256 `ef5dab508cc6e78ffc1df96c02d608f6ff5c5c4f4f68235c9a30ee33cf7dd080`)
  - `/lib/firmware/ath11k/WCN6855/hw1.1/board.bin` (from `bd_k2.elf`, `59,880` B, SHA-256 `0675ec343ae03ae14e3595993c431935c470ab4adcca21f65009858990bdc607`)
  - `/lib/firmware/ath11k/WCN6855/hw1.1/m3.bin` (`266,684` B, SHA-256 `4f5ef09b8aa3174077316b511c0141b25d7c6479d957599f6a4b992985f2ea4e`)
  - `/lib/firmware/ath11k/WCN6855/hw1.1/regdb.bin` (`24,278` B, SHA-256 `3f549885dffeb67acd602e236ccfa815d33d03dd1b0d12aaca5557334a9e38bf`)
  - `/lib/firmware/qca/hpbtfw10.tlv` (`192,260` B, SHA-256 `8f0eeaab0addc98e2c473344f69d413a6876cca88d42f09d1f5dbaa19ba60985`)
  - `/lib/firmware/qca/hpnv10.bin` (`6,041` B, SHA-256 `6e6f04008b8f05610d144377aad5be4d81dfda61cf4fdf6b5c0918e2fe3624c9`, plus `hpnv10.b*` files)
- **PCIe0 & `ath11k_pci` WLAN measurement:**
  - `qcom-pcie 1c00000.pcie-ml`: `PCIe Gen.2 x1 link up` (`0000:00:00.0` `17cb:010c` at `5.0 GT/s`, `iommu=19`; `0000:01:00.0` `17cb:1103` at `5.0 GT/s`, max `8.0 GT/s`, `iommu=19`, `BAR 0 [mem 0x60400000-0x605fffff 64bit]`, `32` MSI vectors, `mhi0` `Mission mode`).
  - `ath11k_pci 0000:01:00.0`: `wcn6855 hw1.1`, `chip_id 0x0`, `chip_family 0xb`, `board_id 0xff`, `soc_id 0x400c0110`, `fw_version 0x110e8104`, `fw_build_id WLAN.HSP.1.1.c3-00260-QCAHSPSWPL_V1_V2_SILICONZ-1.507839.2` (`2022-06-29 10:27`), interface `wlp1s0` (renamed from `wlan0`), `qcom_pcie_global_irq0` (`1`) + MHI MSI IRQ activity (`8`, `32`).
  - `/sys/kernel/debug/ath11k/pci-0000:01:00.0/soc_dp_stats` active with `0` RXDMA/REO/HAL errors (`mac0`, `sram` debugfs entries present; `fw_stats/pdev_stats` unavailable in idle unassociated state).
  - `iw dev wlp1s0 scan`: `49` BSS discovered (`42` on `2.4 GHz`, `7` on `5 GHz`, `0` on `6 GHz`; signal `-89.0` to `-61.0 dBm`), `phy0` advertising 2x2 HE (`1024-QAM`, MCS `0..11`).
- **UART18 & `hci0` Bluetooth measurement:**
  - `890000.serial`: `ttyHS1` (`irq 158`), `qcom,wcn6855-bt` (`Product ID 0x13`, `SOC 0x400c0110`, `ROM 0x100`, `Patch 0x1017`, `BTFM.HSP.1.0.0-00893-QCAHSPROMZ-1.445309.1`).
  - `venus-bt-init` sets a deterministic locally-administered public `BD_ADDR` via `btmgmt` (after `hpnv10.bin` left the public address unset); `hci0` is `UP RUNNING` (`BT 5.2 (0xb)`, `LMP Subversion 0x3b05`, `Qualcomm (29)`, empty `missing options`).
  - `btmgmt --timeout 8 --index 0 find`: `rc=0`, `307` events (`79` unique devices; `LE Random: 271`, `LE Public: 36`; RSSI `-110` to `-45 dBm`).
- **Regression checks & open remainder:**
  - `cpufreq` (`1804800`/`710400`/`844800`), `3d00000.gpu` (`315000000`), `card1-DSI-1` (`connected`), `remoteproc0` (`running`), `typec/port0` (`host [device]`, `source [sink]`), and `a600000.usb` (`configured`) remained green.
  - Unverified / blocked on host credentials: WPA2/3 association, DHCP lease, SSH over WLAN, and `iperf3` throughput (no AP credentials available in the unattended `VMWARE006` environment).

## Audio Cold-Boot Bring-up & Capture Investigation (`M2011K2G`, `7.3.8-g9da71355bab0-dirty`, `2026-12-14`, Issue `#69`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `e350fa39-69d8-481f-a67d-7fdd9f763b77`) running `7.3.8-g9da71355bab0-dirty` (branch `issue-69-xiaomi-venus-audio` from `9da71355b`, `2026-12-14`, OTA-updated onto slot `_b` `/dev/sde38` and `/dev/sde50` via `venus-kernel-update`, `0` failed systemd units, `/run/boot-ok` present, `0` deferred audio devices):

- **Artifact SHA-256 (`out/dist-venus/SHA256SUMS.ota` for `boot_id` `e350fa39-...`):**
  - `boot.img` (`23,199,744` B): `0a95e5bbe847e596d1cd29b46e3fa3a9cd0def16f1a521c972eb1f0fa28575b2`
  - `vendor_boot.img` (`100,663,296` B, hybrid DTB#0 `448,962` B padded to `476,052` B): `8e84175f149bf4f86ebcdbfae1418b1c024ed55bb7fc5f9a6aa3c10590d30ad6`
  - `modules.tar.gz`: `eb705d7e8a466e903f62d2ea20cbe0f353467f5ee9669fe10a9f1146f3795d61`
- **DT / driver changes:**
  - `arch/arm64/configs/omnipha_sm8350_defconfig`: enabled `CONFIG_SND_SOC_CS35L41_I2C=m` (selecting `CONFIG_FW_CS_DSP=m`, `CONFIG_SND_SOC_WM_ADSP=m`, `CONFIG_SND_SOC_CS35L41_LIB=m`, `CONFIG_SND_SOC_CS35L41=m`).
  - `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts` & `tools/venus_hybrid_dtb.py`: wired `&q6afedai` (`TERTIARY_MI2S_RX` `sd-lines = <1>`, `TERTIARY_MI2S_TX` `sd-lines = <0>`), `lpass_audiocc@3300000`, `lpass_tlmm@33c0000` (including `dmic45_active` on `gpio12`/`gpio13` `dmic3_clk`/`dmic3_data`), Bolero `rxmacro`/`txmacro`/`vamacro`, SoundWire `swr1`/`swr2` (`wcd_rx@0,4`, `wcd_tx@0,3`), `wcd938x` (`gpio88` reset, `2.75 V` micbias `1..4`, `vreg_s10b_1p8` + `vreg_bob`), dual `cirrus,cs35l41` on `i2c8@a80000` (`speaker-amp@40` `Bottom Speaker`, `gpio15` reset, `irq 44`; `speaker-amp@42` `Top Speaker`, `gpio42` reset, `irq 116`; `speaker-amp@40` ordered before `speaker-amp@42` because `0-0042` returns `-ENXIO` while `0-0040` holds reset low), `tert_mi2s_active`/`sleep` (`gpio120..122,124`), and `qcom,sm8250-sndcard` (`model = "Xiaomi Mi 11"`), plus ALSA UCM2 profile files under `Documentation/xiaomi-venus/ucm2/` (provisional pending `alsa-ucm-conf` and verified mic path).
  - `sound/soc/codecs/cs35l41.c`: switched `OTP_BOOT_DONE` poll to `read_poll_timeout()` so transient `-ENXIO` while exiting reset retries cleanly up to `100 ms`.
  - `sound/soc/qcom/sm8250.c`: configured `TERTIARY_MI2S_RX` across all codec DAIs (`snd_soc_dai_set_fmt`, `CS35L41_CLKID_SCLK` `1.536 MHz` sysclk, and per-amp RX slot maps `{0, 1}` / `{1, 0}`).
- **Cold-boot probe & ALSA registration (`boot_id` `e350fa39-...`):**
  - `cs35l41 0-0040` and `cs35l41 0-0042` both probed automatically (`Cirrus Logic CS35L41 (35a40), Revision: B2`); `remoteproc0` (`adsp.mdt`, `8780` B) reached `running`, creating APR services `4:3`, `4:4`, `4:7`, `4:8`; `wcd938x_codec audio-codec-ml` bound `sdw:2:0:0217:010d:00:4` (`swr1`) and `sdw:3:0:0217:010d:00:3` (`swr2`); `lpass_tlmm` muxed `gpio0..9,12..14`; `vreg_s10b_1p8` (`1.8 V`, `5` users) and `vreg_bob` (`3.032 V`, `5` users) stayed active.
  - Registered ALSA card `0 [X11]: sm8250 - Xiaomi Mi 11` with `MultiMedia1` (`hw:0,0`), `MultiMedia2` (`hw:0,1`), and `MultiMedia3` (`hw:0,2`) for both playback and capture.
- **Capture diagnosis & pending verification:**
  - `arecord -D hw:0,2 -r 48000 -f S16_LE -d 2` recorded only HPF step decay on `TX_MACRO` `DMIC0..7` (`[-7098, 0]`, `-22403` at `TX_DEC0 Volume = 100`), `[0, 0]` on `VA_CODEC_DMA_TX_0`, and `[0, 0]` on `WCD9385` `ADC1`/`ADC2` (`SWR_MIC`) even during low-volume (`Digital PCM Volume = 657`, `Analog = 2`) `1 kHz` `aplay -D hw:0,0` speaker playback.
  - Register dump of `3220000.codec-ml-tx_macro` during `SWR_MIC` capture showed `088` (`CDC_TX_TOP_CSR_SWR_CTRL`) = `0x00000000` and `0d0`/`0d4` (`SWR_AMIC0/1_CTL`) = `0x0e` (upstream `lpass-tx-macro.c` omits SM8350 Bolero v2.0 `SWR_CTRL` enable & `AMIC0/1` divider setup).
  - Updated `sound/soc/codecs/lpass-tx-macro.c` for `qcom,sm8350`/`qcom,lahaina` `SWR_MIC` (`0x0088 |= 0x01`, `0x00d0`/`0x00d4 = 0x0c`, `0x00c0..0x00cc = 0x00`), rebuilt `snd-soc-lpass-tx-macro.ko`, and installed via `venus-kernel-update`. On subsequent `systemctl reboot`, USB `usb 3-2` disconnected (`02:17:57`) and did not re-enumerate (`lsusb`, `fastboot devices`, `ssh` absent in unattended setup), leaving post-patch AMIC capture, physical speaker acoustic confirmation, and `alsaucm` (`alsa-ucm-conf` missing on rootfs) open for verification after physical recovery.

## ADSP PAS Relocation & Cold-Boot Verification (`M2011K2G`, `7.3.8-g1b13d737dcde`, `2026-12-14`, Issue `#86`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `70f6da84-2487-45d1-a819-bf0c40c4dcd6`) running integrated `main` (`7.3.8-g1b13d737dcde`, commit `1b13d737d`, `2026-12-14`, flashed to `boot_b` / `vendor_boot_b` with hybrid DTB + persistent Debian `userdata` rootfs and `/lib/modules/7.3.8-g1b13d737dcde`, `/proc/sys/kernel/tainted` = `0`, `/run/boot-ok` present):

- **Artifact SHA-256 (`1b13d737d`, persistent `userdata` boot build):**
  - `Image` (`21,254,152` B): `9d12a26903c558319f657a6a7edefccd5209322f70216389ce5b79d60142a45f`
  - `sm8350-xiaomi-venus.dtb` (hybrid, `457,198` B padded to `476,052` B): `f23ddfd6eac3c4e7f61296fa254bd232c021f2e99e1538c9660baa00a5bf9c31`
  - `boot.img`: `dbcbb0cca2ca2a0643d5fc4673c55211027866c3d9bf11553fb754841644cd21`
  - `vendor_boot.img` (`100,663,296` B): `5886c19db6c9b9f3b229afbdbc4a6cb75cde9e061ecd55ef1be958553fd9b211`
- **ADSP PAS & USB gadget recovery:**
  - `remoteproc remoteproc0` (`3000000.remoteproc-ml`, `adsp`) booted `qcom/sm8350/adsp.mdt` (`8,780` B) cleanly to **`running`**; `PDR` indications received from `msm/adsp/audio_pd` (`state: 0x1fffffff`) and `msm/adsp/charger_pd` (`state: 0x1fffffff`), registering APR services `4:3`, `4:4`, `4:7`, `4:8`.
  - `0` panic, `NULL` dereference, `pil_reloc`, or `arm-smmu` `Unhandled context fault` errors in `dmesg`.
  - `/run/adsp-usb-recover.log`: `venus-adsp-usb-recover: a600000.usb state=configured`; `/sys/class/udc/a600000.usb/state` = `configured`; USB SSH `172.16.42.1` (`1d6b:0104`) stayed operational.
  - Note: the 2026-12-13 23:05 owner photo (`adsp-pil-panic-2026-12-13.jpg`) shows early boot log output without a readable panic or stack trace and does not establish an ADSP PAS panic.

## SLPI, FastRPC, AW8697 Haptics, Goodix Fingerprint & IR Blaster (`M2011K2G`, `7.3.8-g1b13d737dcde`, `2026-12-14`, Issue `#70`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `70f6da84-2487-45d1-a819-bf0c40c4dcd6`) running integrated `main` (`7.3.8-g1b13d737dcde`, commit `1b13d737d`, `2026-12-14`):

- **SLPI & FastRPC:**
  - Reserved memory `pil_slpi_region@89a00000` (`48,128` KiB); `remoteproc1` (`5c00000.remoteproc-ml`, `slpi`) booted `qcom/sm8350/slpi.mdt` (`8,700` B) to **`running`**.
  - `/dev/fastrpc-sdsp` (`10, 260`) registered (`compute-cb@1..3` in IOMMU groups `22..24`); `qrtr-lookup` confirmed **`400  1  0  9  16  Snapdragon Sensor Core service`** on node `9`. (`hexagonrpcd` and `iio-sensor-proxy`/`ssccli` were not installed on the tested rootfs, so userspace IMU/ALS streaming remained untested; `hexagonrpcd` `0.3.2-2` with `hexagonrpcd.service.d/override.conf` for `/dev/fastrpc-sdsp` and `iio-sensor-proxy` `3.7-3` — note Debian `trixie` builds `3.7-3` without `libssc` — are now staged in `build-venus-rootfs.sh` (`#101`) with on-device measurement pending.)
- **AW8697 haptics (`998000.i2c-ml`, `0-005a`):**
  - `aw8695-haptics` bound `/dev/input/event5`; `EVIOCSFF` + `200 ms` `FF_RUMBLE` (`0x8000`) + `EVIOCRMFF` succeeded cleanly (`998000.i2c-ml` `GICv3 639` IRQ incremented `711 -> 823`, `+112`; physical vibration feel unconfirmed unattended).
- **Goodix GF3626 fingerprint:**
  - `goodix_fp fingerprint: probed (irq=194, firmware=goodixfp)` registered `/dev/goodix_fp` (`10, 258`), `uinput-goodix` (`input4`), `/dev/tee0`, and `/dev/teepriv0` (physical finger enrollment/auth untested).
- **IR blaster (`984000.spi-ml`, `spi0.0`):**
  - `ir-spi` registered `rc0` and `/dev/lirc0` (`237, 0`); `ir-ctl -d /dev/lirc0 --features` reported raw IR TX, scancode encoder, carrier, and duty-cycle support, and `ir-ctl -d /dev/lirc0 -S nec:0x10ef00ff` transmitted without error.

## Camera Subsystem, PM8008 & OV13B10 Raw Capture (`M2011K2G`, `7.3.8-g1b13d737dcde`, `2026-12-14`, Issue `#71`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `70f6da84-2487-45d1-a819-bf0c40c4dcd6`) running integrated `main` (`7.3.8-g1b13d737dcde`, commit `1b13d737d`, `2026-12-14`):

- **CAMCC, PM8008, CCI & CAMSS topology:**
  - `pm8008i_l1..l7`, `camera_front_vdig_ldo`, `camera_front_vana_ldo`, `camera_macro_vana_ldo`, and `camera_wide_vana_ldo` registered in `/sys/class/regulator/`.
  - `cci0`/`cci1` registered `i2c-4..7` (`Qualcomm-CCI`); `ac6a000.isp-ml` (`qcom-camss`) bound `/dev/media0`, `/dev/video0..16`, and `/dev/v4l-subdev0..28`.
  - `ov13b10 7-0036` (`cci1_i2c1` `0x36` -> `i2c-7` `UU`) bound `msm_csiphy3:0` (`SGRBG10_1X10/4208x3120`).
- **OV13B10 5-frame raw capture & open items:**
  - Linked `ov13b10 7-0036:0 -> msm_csiphy3:0 -> msm_csiphy3:1 -> msm_csid0:0 -> msm_csid0:1 -> msm_vfe0_rdi0:0` (`SGRBG10_1X10/4208x3120`) and streamed `/dev/video0` with `pixelformat=pgAA` (`10-bit Bayer GRGR/BGBG Packed`; `pGAA` is `GBGB/RGRG` and returns `-EPIPE`).
  - `v4l2-ctl --stream-mmap=4 --stream-count=5 --stream-to=/tmp/ov13b10.raw` captured `5` frames (`79M`, first 16 bytes `100f0f0ffc10100f10ea101010102010`, `65,305 / 65,536` non-zero bytes in first 64 KiB) with `0` `arm-smmu` or `camss` errors.
  - `/sys/class/leds/` was absent (`leds-qcom-flash` not probed); `S5KHMX`, `S5K5E9`, and `S5K3T2` remain deferred in DTS.

## NXP SN100-class NFC (`nxp-nci_i2c` on `i2c15`) (`M2011K2G`, `7.3.8-g1b13d737dcde`, `2026-12-14`, Issue `#74`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `70f6da84-2487-45d1-a819-bf0c40c4dcd6`) running integrated `main` (`7.3.8-g1b13d737dcde`, commit `1b13d737d`, `2026-12-14`):

- **I2C & NFC registration:** `nxp-nci_i2c` bound `3-0028` (`884000.i2c-ml`, `i2c15`) and registered `/sys/class/nfc/nfc0` (`PF_NFC`, NFC Core `0.1`).
- **NCI genetlink exercise (`NETLINK_GENERIC` `nfc` family `26`):** `NFC_CMD_DEV_UP` -> `NFC_CMD_GET_DEVICE` -> `NFC_CMD_DEV_DOWN` completed without error; `/proc/interrupts` incremented `msmgpio 87 Edge nxp-nci_i2c` `0 -> 6` (`+6`) and `GICv3 615 Level 884000.i2c-ml` `0 -> 24` (`+24`). Physical NFC tag polling (`nfctool -d nfc0 -p`) was not tested without a tag.

## Battery, Fuel Gauge, Charger & PMK8350 VADC (`M2011K2G`, `7.3.8-g1b13d737dcde`, `2026-12-14`, Issue `#63`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `70f6da84-2487-45d1-a819-bf0c40c4dcd6`) running integrated `main` (`7.3.8-g1b13d737dcde`, commit `1b13d737d`, `2026-12-14`):

- **Power supplies & `upower`:**
  - `/sys/class/power_supply/` exposed `qcom-battmgr-bat`, `qcom-battmgr-usb` (`ONLINE=1`, `VOLTAGE_NOW=5088000` uV, `CURRENT_NOW=281000` uA, `USB_TYPE=PD/PD_PPS`), `qcom-battmgr-wls` (`ONLINE=0`), and `ucsi-source-psy-pmic_glink.ucsi.01` (`ONLINE=1`, `USB_TYPE=C [PD] PD_PPS`).
  - `upower -d` (`1.90.9`) reported `battery_qcom_battmgr_bat` (`present: yes`, `state: fully-charged`, `voltage: 4.422 V`, `percentage: 100%`, `temperature: 30000 degrees C`).
  - Open quirks: `dmesg` logs `qcom_battmgr.pmic_glink_power_supply pmic_glink.power-supply.0: invalid payload length for 0x13 request: 132` and `power_supply qcom-battmgr-bat: driver failed to report 'time_to_full_avg' property: -110` on periodic polls; `upower` temperature scaling (`30000`) and Qi wireless pad / proprietary `idt9412.bin` charging remain untested.
- **PMK8350 VADC (`iio:device0`, `c440000.qcom,spmi:qcom,pmk8350@0:adc-ml@3100`):**
  - All `18` `in_*_input` channels read cleanly, including `pm8350_cam_flash_therm` (`27101`), `pm8350_hot_pocket_therm` (`-40960`), `pm8350_wide_rfc_therm` (`29099`), `pm8350b_rear_tof_therm` (`56638`), `pm8350b_usb_conn_therm` (`31543`), `pm8350b_wl_chg_therm` (`54678`), `pm8350b_vbat_sns` (`4422534` uV), `pm8350b_usb_in_v_div_16` (`5086496` uV), `pm8350_vph_pwr` (`4455621` uV), and `pm8350b_vph_pwr` (`4460682` uV).

## Integrated `main` Partial Subsystem Re-Checks (`M2011K2G`, `7.3.8-g1b13d737dcde`, `2026-12-14`, Issue `#100`)

Measured on `M2011K2G` (`7.3.8-g1b13d737dcde`, `boot_id` `70f6da84-2487-45d1-a819-bf0c40c4dcd6`, `deck.service` `active`, `card1-DSI-1` `connected` `1440x3200`, `a600000.usb` `configured`, `/run/boot-ok` present, `devices_deferred` = `6046000.replicator` + `6b06000.replicator` only):

- **Touch (`#65`, PR `#78` merged [`820eca8c0`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/820eca8c0)):** `stmfts_spi` enumerated on `spi1.0` (`a8c000.spi-ml`, `chip_id=0x3639`, `fw=0x0083`, `cfg=0x0047`, `3199x1439`, `event2`), `174: 771 ... msmgpio 23 Level spi1.0`, `ABS_X=1419`, `ABS_Y=2444`; owner confirmed touch works during normal desktop use (`https://github.com/omnipha/linux-qualcomm-sm8350/issues/65#issuecomment-7693157280`). Instrumented `evtest` capture remains optional separate evidence.
- **WLAN/BT (`#68`, PR `#79` open):** `ath11k_pci` (`wlp1s0`) scanned `30` BSSes; `hci0` `UP RUNNING` BT 5.2 + `btmgmt find` succeeded; owner noted the Wi-Fi UI indicator appears inactive (`https://github.com/omnipha/linux-qualcomm-sm8350/issues/68#issuecomment-7693157258`, unassociated vs indicator state not separated). WPA2/3 association, DHCP, SSH over WLAN, and `iperf3` remain pending the next USB/SSH device session (AP credentials kept outside the repo).
- **Audio (`#69`/`#96`, PR `#80` open):** Installed `alsa-ucm-conf` (`1.2.14-1`) on `userdata`; `alsaucm -c hw:0` switching (`Speaker`/`Mic1`/`Headset`), `speaker-test` (`-20 dB`), and pre-`014518e88` `TX_MACRO` regmap (`088=0x01`, `0d0=0x0c`, `0d4=0x0c`; HPF decay `[-3549, 0]` `rms_ac=348.5`) verified; owner also reported hearing a sound (`https://github.com/omnipha/linux-qualcomm-sm8350/issues/69#issuecomment-7693157250`, exact output route not isolated). Built `468bd7143` (`014518e88`) and staged `7.3.8-g468bd714319e` modules + UCM2 onto `userdata`; `venus-reboot-fastboot` disconnected `usb 3-2` at `09:49:16 CET` (`not attached`, `typec/port1-partner` present), and host-side recovery (`usb3-port2` `disable 1->0` plus full xHCI `0000:00:14.0` unbind/bind at `10:51 CET`) left port 2 silent (`PACKAGE_BLOCKED device-absent`), blocking the `014518e88` `boot_b`/`vendor_boot_b` flash-test until physical Step 1+2 USB/fastboot recovery (`USB-RECOVERY.md`).
- **Modem (`#72`, PR `#83` open):** Staged `ipa_fws.*` from read-only `vendor_a` (`super`), `ipa 1e40000.ipa-ml` + `rmnet_ipa0 <UP,LOWER_UP>`, `remoteproc2` `modem` `running`, `rmtfs`/`tqftpserv`/`ModemManager` active, `mmcli -L` modem `0`, `66` QRTR services, `qmicli` DMS/NAS/UIM OK (`no-atr-received (3)` without SIM); `online` mode (`DeviceNotReady`), registration, and cellular data remain pending SIM.
- **GNSS (`#73`, PR `#84` open):** `QMI_LOC` (`svc=16`, port `95`) active and direct `qmicli -d qrtr://0 --loc-get-operation-mode` returned `standalone`; `qmicli --loc-follow-nmea` received `0` frames indoors in `12 s` (`mmcli --location-enable-gps-nmea` `GeneralError`; `gnss-share.service` exited `1` with `unknown group geoclue` and `stm` `/dev/gnss0`).
- **Owner desktop observations (`2026-12-14 09:32:50 CET`, `7.3.8-g1b13d737dcde`, `boot_id` `70f6da84-2487-45d1-a819-bf0c40c4dcd6`):** Display looks excellent (`https://github.com/omnipha/linux-qualcomm-sm8350/issues/64#issuecomment-7693157289`), touch works in desktop use (`https://github.com/omnipha/linux-qualcomm-sm8350/issues/65#issuecomment-7693157280`), UI feels smooth / GPU acceleration suspected (`https://github.com/omnipha/linux-qualcomm-sm8350/issues/66#issuecomment-7693157278`), Wi-Fi indicator appears inactive (`https://github.com/omnipha/linux-qualcomm-sm8350/issues/68#issuecomment-7693157258`), and a sound was heard (`https://github.com/omnipha/linux-qualcomm-sm8350/issues/69#issuecomment-7693157250`).

## Audio TX-Mic Fix & Controlled Speaker/Mic Verification (`M2011K2G`, `7.3.8-g468bd714319e`, `2026-12-14`, Issues `#69` / `#96`)

Measured on unit `M2011K2G` (`VMWARE006`, `boot_id` `b22308de-8d0c-404e-b7e2-6900565db931`) after `venus-kernel-update` onto slot `_b` (`/dev/sde38`, `/dev/sde50`) running `7.3.8-g468bd714319e` (branch `issue-69-xiaomi-venus-audio` head `468bd7143` including `014518e88`, `/proc/sys/kernel/tainted` = `0`, `/run/boot-ok` present, `/run/adsp-usb-recover.log` `a600000.usb state=configured`, `/usr/lib` & `/usr/lib/modules` `755 root:root`):

- **Flashed & readback-verified images:** `boot.img` (`23,199,744` B, sha256 `9239801c7114298b70cee5912d4f4e0cb6f1958c9fffbe6fd762b0d8088ac3fd`), `vendor_boot.img` (`100,663,296` B, sha256 `8e84175f149bf4f86ebcdbfae1418b1c024ed55bb7fc5f9a6aa3c10590d30ad6`), and `/lib/modules/7.3.8-g468bd714319e`.
- **`lpass-tx-macro` (`014518e88`) & Bolero `TX_MACRO` regmap during active `SWR_MIC` capture (`3220000.codec-ml-tx_macro`):** `088` (`CDC_TX_TOP_CSR_SWR_CTRL`) = `00000001`, `0c0..0cc` (`SWR_DMIC0..3_CTL`) = `00000000`, `0d0` (`SWR_AMIC0_CTL`) = `0000000c`, `0d4` (`SWR_AMIC1_CTL`) = `0000000c`.
- **Internal mic identification & UCM2 `Mic1` (`WCD9385` `ADC1`/`AMIC1` + `ADC2`/`AMIC3`):** Stock `live.dts` and on-device capture confirmed `venus` internal microphones sit on `WCD9385` `ADC1` (`AMIC1` bottom) and `ADC2` (`INP3` = `AMIC3` top), while `TX_MACRO` `MSM_DMIC` (`DMIC0`/`DMIC2`) and `ADC3`/`ADC4` (`INP4`/`INP5`) yield `[0, 0]` / HPF decay only. Updated `Documentation/xiaomi-venus/ucm2/Qualcomm/sm8250/Xiaomi-Mi-11/HiFi.conf` `Mic1` to `SWR_MIC` `ADC0`/`ADC1` (`ADC1` + `ADC2 INP3`).
- **Controlled `1 kHz` acoustic loopback (`48 kHz`, `S16_LE`, `0.5–2.0 s` post-HPF tail):**
  - Ambient baseline (no speaker): `ADC1/AMIC1` `tail=[-17672, 14293]` `rms=3370.2` (`1kHz_amp=19.1`), `ADC2/AMIC3` `tail=[-22134, 21474]` `rms=5825.2` (`1kHz_amp=69.1`).
  - Dual speakers (`hw:0,0`, `780` gain): `ADC1/AMIC1` `1kHz_amp=10801.5` (`rms=8508.5`, `565×` over ambient), `ADC2/AMIC3` `1kHz_amp=1227.3` (`17.8×`).
  - Top CS35L41 (`0x42`, ch0 only): `ADC2/AMIC3` (top) `1kHz_amp=1377.9` vs `ADC1/AMIC1` (bottom) `100.3`.
  - Bottom CS35L41 (`0x40`, ch1 only): `ADC1/AMIC1` (bottom) `1kHz_amp=10747.5` vs `ADC2/AMIC3` (top) `178.0`.
  - UCM2 `alsaucm -c hw:0 reset && alsaucm -c hw:0 set _verb HiFi set _enadev Speaker set _enadev Mic1` (`hw:0,0` + `hw:0,2`): `Mic1_ch0` `1kHz_amp=10800.9` (`rms=8506.8`), `Mic1_ch1` `1kHz_amp=1206.7` (`rms=4272.3`), `088=0x01`/`0d0=0x0c`/`0d4=0x0c`.
  - `Headphones` (`hw:0,1`, WCD9385 `HPHL`/`HPHR`): `aplay` drained cleanly (`rc=0`; physical USB-C analog headset plug-in untested).

## Post-Merge `main` Restoration & Consolidation Check (`M2011K2G`, `7.3.8-gb8a6666417cd`, `2026-12-14`, Issue `#100`)

Measured on `M2011K2G` (`VMWARE006`, `boot_id` `bc7d1aca-2a04-47cd-83a9-76722dcc40f7`) after restoring integrated `main` (`b8a666641`, including `#80` + `#96` + `#101`/`#102`) onto slot `_b` (`/dev/sde38` `boot.img` `67a94596...`, `/dev/sde50` `vendor_boot.img` `5886c19d...`, `/lib/modules/7.3.8-gb8a6666417cd`) via SSH `venus-kernel-update` and syncing `venus-rootfs-sync` / `HiFi.conf`:

- **Core, USB & UI:** `tainted` = `0`, `0` `Unhandled context fault` lines, `/run/boot-ok` present, `/run/adsp-usb-recover.log` (`a600000.usb state=configured`), `/usr/lib` & `/usr/lib/modules` `755 root:root`, `devices_deferred` = `6046000.replicator` + `6b06000.replicator` only, `remoteproc0..2` (`adsp`, `slpi`, `modem`) all `running`, `deck.service`/`ssh.service`/`venus-boot-ok.service`/`venus-remoteproc.service` all `active`, `card1-DSI-1` `connected`.
- **Audio (`card 0 [X11]`):** UCM2 `alsaucm -c hw:0 reset && alsaucm -c hw:0 set _verb HiFi set _enadev Speaker set _enadev Mic1` `1 kHz` acoustic loopback (`760` gain) confirmed `TX_MACRO` `088=0x01`, `0d0=0x0c`, `0d4=0x0c`, `Mic1_ch0(ADC1/AMIC1)` `rms=6876.1` (`1kHz_amp=8107.5`), and `Mic1_ch1(ADC2/AMIC3)` `rms=4527.1` (`1kHz_amp=933.8`).
- **Remaining open PR gates (kept open on `main` `🟡`):** `#79` (`#68` WLAN/BT — supervisor owns WLAN profile & association test), `#83` (`#72` Modem — re-checked on `1b13d737d`: `Slot [1]`/`[2]` `error: no-atr-received (3)`, `not-registered`, pending SIM), `#84` (`#73` GNSS — re-checked on `1b13d737d`: `timeout 15 qmicli ... --loc-follow-nmea` timed out indoors with `0` frames, `gnss-share` fails on `/dev/gnss0` + `geoclue`).

## On-Device Rootfs Vulkan & Sensor Stack Check (`M2011K2G`, `7.3.8-gb8a6666417cd`, `2026-12-14`, Issue `#101`)

Measured on `M2011K2G` (`VMWARE006`, `boot_id` `bc7d1aca-2a04-47cd-83a9-76722dcc40f7`) running `7.3.8-gb8a6666417cd` (commit `b8a666641`, `tainted` = `0`, `/run/boot-ok` present) after rebuilding the host rootfs image and syncing the five missing `trixie` `arm64` `.deb` packages (`mesa-vulkan-drivers 25.0.7-2+deb13u1`, `vulkan-tools 1.4.304.0+dfsg1-1`, `hexagonrpcd 0.3.2-2`, `libhexagonrpc0.3 0.3.2-2`, `iio-sensor-proxy 3.7-3`) + `venus-rootfs-sync` over SSH:

- **Host rootfs rebuild (`./Documentation/xiaomi-venus/build-venus-rootfs.sh --no-modules` on `main` `9478fb437`):**
  - `venus-rootfs.ext4`: `b07c08e81d19a7e8d7d58a151236c67c05c3c739c72992603136896f67af0b6b`
  - `venus-rootfs.simg`: `4b118e43a898b4412a5526f2cc113bb41758faa8e92364c482b6cc3f15dc77d7`
  - `venus-debian-trixie-arm64.packages.txt`: `fc619c73f95e565ceb94bf0fb46de41f68a44022fdade1039e3dc0a9f2849ff7` (`verify_rootfs_contract()` passed, including `alsa-ucm-conf 1.2.14-1` and the four `#101` packages).
- **Adreno 660 Vulkan (`mesa-vulkan-drivers` + `vulkan-tools`, PASS):**
  - `/usr/share/vulkan/icd.d/freedreno_icd.json` (`api_version: 1.4.305`, `library_path: libvulkan_freedreno.so`) and `/usr/lib/aarch64-linux-gnu/libvulkan_freedreno.so` present.
  - `vulkaninfo --summary`: `Vulkan Instance Version: 1.4.309`, `VK_KHR_wayland_surface` rev `6`; `GPU0`: `deviceName = Turnip Adreno (TM) 660`, `vendorID = 0x5143`, `deviceID = 0x6060001`, `deviceType = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU`, `driverID = DRIVER_ID_MESA_TURNIP`, `driverName = turnip Mesa driver`, `driverInfo = Mesa 25.0.7-2+deb13u1`, `apiVersion = 1.3.305`, `conformanceVersion = 1.2.7.1`.
  - `vkcube --wsi wayland --c 30` inside live `keel` (`XDG_RUNTIME_DIR=/run/user/1000`, `WAYLAND_DISPLAY=wayland-0`): `Selected GPU 0: Turnip Adreno (TM) 660, type: IntegratedGpu`, exited `0`, `0` GPU or `arm-smmu` faults in `dmesg`, `3d00000.gpu` devfreq active (`106` total transitions across `315`/`676`/`840` MHz).
- **Sensor stack (`hexagonrpcd` + `iio-sensor-proxy`, `PACKAGE_BLOCKED`):**
  - `hexagonrpcd` (`0.3.2-2`) starts on `/dev/fastrpc-sdsp` (`INIT_ATTACH_SNS`, `-d sdsp -s -R /var/lib/venus/sensors/`), and SLPI immediately requests `/vendor/etc/sensors/sns_reg_config` (mapped to `/var/lib/venus/sensors/sensors/sns_reg.conf`). Because `/var/lib/venus/sensors/` is empty (proprietary stock sensor registry/config blobs from `vendor`/`persist` are not staged), SLPI aborts with `PDM: service 'sensor_process' crash: 'EF:sensor_process:0x2:SNS_REG_TASK:0x40:sns_registry_sensor.c:154:SNS_RC_SUCCESS == rc'` and crashes/restarts.
  - `qrtr-lookup` confirms `400 1 0 9 16 Snapdragon Sensor Core service` running on SLPI node `9`; direct `AF_QIPCRTR` `QMI_SNS_CLIENT_REQ` (`0x0020`, `SNS_SUID_REQ` for `accel`) to `(9, 16)` returns `QMI_RESULT_SUCCESS` (`client_id=3`/`4`) with `0` SUID indications (without initialized sensor registry).
  - Debian `trixie` `iio-sensor-proxy` (`3.7-3`) is compiled without `libssc` (`ldd /usr/libexec/iio-sensor-proxy` links `libgudev-1.0.so.0` only; `iio-sensor-proxy.service` restricts `RestrictAddressFamilies=AF_UNIX AF_LOCAL AF_NETLINK`), and only `pmk8350` VADC (`iio:device0`) exists under `/sys/bus/iio/devices/`, so `monitor-sensor` / `iio-sensor-proxy` cannot enumerate or stream SLPI IMU/ALS sensors over QRTR `svc=400`.
  - Operational note on `mb015` live session: `user@0.service` (`deactivating (stop-sigterm)`), `dbus-broker-launch` (`unix_wait_for_peer`), and `systemd-journald` (`D` state in `qcom_battmgr_bat_get_property`) caused `~20–120 s` `pam_systemd` SSH login delays and blocked `dbus-broker` config reload for `net.hadess.SensorProxy`.
- **Host-side prep staged for next `#101` / `#70` on-device run (host-only):**
  - **Self-contained QRTR `svc=400` probe (`tools/venus_ssc_probe.c` -> `/usr/local/bin/venus-ssc-probe`):** Compiled statically on the host with `aarch64-linux-gnu-gcc -static -O2 -Wall -Wextra -Werror` (zero external runtime libraries) and staged by both `Documentation/xiaomi-venus/build-venus-rootfs.sh` and `Documentation/xiaomi-venus/venus-rootfs-sync`. Uses `AF_QIPCRTR` `QRTR_TYPE_NEW_LOOKUP` for `service=400`, sends `QMI_SNS_CLIENT_REQ_V01` (`0x0020`) with protobuf `sns_client_request_msg` (`--list` for SUID/attribute discovery, `--stream <type> --rate <hz> --count <n>` for live IMU/ALS samples, `--self-test` verified under `qemu-aarch64`).
  - **Sensor registry/config scaffolding (`Documentation/xiaomi-venus/build-venus-sensors.sh` + `Documentation/xiaomi-venus/sensors-local/`):** Creates the deterministic `/var/lib/venus/sensors/sensors/{sns_reg.conf,config/,registry/}` layout expected by `hexagonrpcd -f /dev/fastrpc-sdsp -d sdsp -s -R /var/lib/venus/sensors/`. Without owner-supplied stock files in the gitignored `sensors-local/sensors/` directory (or `--stock-dir`), emits `# VENUS_SENSOR_PLACEHOLDER` placeholders and `hexagonrpcd.service.d/override.conf` uses `ExecCondition` to skip `hexagonrpcd` until real stock blobs (`/vendor/etc/sensors/sns_reg_config`, `/vendor/etc/sensors/config/*`, `/mnt/vendor/persist/sensors/registry/*`) are staged.
  - **Updated host rootfs rebuild (`./Documentation/xiaomi-venus/build-venus-rootfs.sh --no-modules`, passing `verify_rootfs_contract()` and `qemu-aarch64` self-test):**
    - `venus-rootfs.ext4`: `0880db03fb75f3f6d7df4d07cfe88b79e4fdbf81a1b2b5b716fc73de7d0ae19c`
    - `venus-rootfs.simg`: `ccc88b9f684605e2fe551177da44c7e6b40dfac89c10087542837b6be93c29b3`
    - `venus-debian-trixie-arm64.packages.txt`: `fc619c73f95e565ceb94bf0fb46de41f68a44022fdade1039e3dc0a9f2849ff7`

## WCN6855 WLAN Association, `ETHTOOL_GPERMADDR`, `qcom_battmgr` Ack & Bluetooth Check (`M2011K2G`, `7.3.8-ga4092b5a759b`, `2026-12-15`, Issues `#68` / `#104`)

Measured on `M2011K2G` (`VMWARE006`, `boot_id` `3e65f108-b30b-4123-a89c-9ca6b74357ed`, `/run/boot-ok` present) running `fix/venus-battmgr-ack-and-wifi-mac` (`a4092b5a7`, kernel `7.3.8-ga4092b5a759b`) over WLAN SSH:

- **Permanent MAC & `venus-wifi-init` (`wlp1s0`, confirming `#68` RCA `-EADDRNOTAVAIL` cause):**
  - `SIOCETHTOOL` (`ETHTOOL_GPERMADDR`, `len=6`) returned **`00:00:00:00:00:00`** (zero permanent hardware MAC), explaining why NetworkManager's prior MAC restore/randomization hit `do-change-link[3]: failure 99` (`-EADDRNOTAVAIL`).
  - `/sys/class/net/wlp1s0/addr_assign_type` = `3` and `/sys/class/net/wlp1s0/address` = deterministic locally-administered `02:00:xx:xx:xx:xx` assigned by `/usr/local/sbin/venus-wifi-init`; `/etc/NetworkManager/conf.d/20-venus-wifi.conf` sets `wifi.scan-rand-mac-address=no` for `wlp*`/`wlan*`.
- **WLAN scan, `nmcli connection up`, DHCP & WLAN SSH:**
  - `iw dev wlp1s0 scan` returned `31` BSSes (`2.4`/`5 GHz`); `nmcli -t -f DEVICE,TYPE,STATE device status` showed `wlp1s0:wifi:connected`.
  - Executed `nmcli device wifi rescan ifname wlp1s0` (`RESCAN_RC=0`) followed by `nmcli connection up` (`CON_UP_RC=0`, `Connection successfully activated`), completing `authenticating -> associating -> 4way_handshake -> completed -> ip-config -> dhcp4/dhcp6 new lease -> activated` in `~3.7 s` with **`0`** `failure 99` or `do-change-link` lines in `journalctl -u NetworkManager -b 0`.
  - `iw dev wlp1s0 link`: `2432.0 MHz`, `-58 dBm`, `rx bitrate: 103.2 MBit/s HE-MCS 4 HE-NSS 2`, `tx bitrate: 229.4 MBit/s HE-MCS 9 HE-NSS 2`, `RX: 5991251 bytes`, `TX: 57609 bytes`. Active SSH sessions stay responsive (`16` `qcom_battmgr` `0x13` invalid-length replies logged in `dmesg`, immediately completed with `-ENODATA` via `out_complete`).
- **WLAN TCP throughput (`iperf3` `3.20` host -> `3.18` `mb015` over WLAN, privacy-scrubbed):**
  - Download (`[HOST_IP]` -> `[DEVICE_IP]`, `10 s` TCP): `119 MBytes`, `99.9 Mbits/sec` sender / **`98.2 Mbits/sec` receiver**, `0` retransmits.
  - Upload (`[DEVICE_IP]` -> `[HOST_IP]`, `-R` `10 s` TCP): `57.1 MBytes` (`47.9 Mbits/sec` sender) / `55.0 MBytes` (`46.1 Mbits/sec` receiver), `0` retransmits.
- **Bluetooth (`hci0`):** `bluetoothctl show`: `Name: venus`, `Powered: yes`, `PowerState: on`, `Discoverable: no`, `Pairable: no`, `Modalias: usb:v1D6Bp0246d0552`; `bluetoothctl --timeout 6 scan on` logged `100` `Device` lines cleanly.
- **PR `#104` / `#79` Case B outcome:** PR `#104` (`fix/venus-battmgr-ack-and-wifi-mac`, `93f2fbe86`, CI 2/2 green) squash-merged to `main` as `2ba9111c3` (`2026-12-15`); PR `#79` (`issue-68-xiaomi-venus-wlan-bt`, `CONFLICTING`) closed per `MERGE-PLAN.md` Section 5 Case B as superseded by `#92` (`1ee540728`) + `#104` (`2ba9111c3`), and remote branch `issue-68-xiaomi-venus-wlan-bt` deleted. Optional desktop UI indicator / BT audio profile checks remain unmeasured.

## Pre-Merge Integration Reconciliation & Scratch Build vs `main` (`d78e474a8` -> `8603b523e`, `2026-12-15`–`2026-12-17`, Issue `#95`)

Re-audited open `xiaomi-venus` PRs across `origin/main` milestones (`d78e474a8`, `8ac16a979`, `700eac349`, `8603b523e`; see [`MERGE-PLAN.md`](MERGE-PLAN.md) Sections 7–8):

- **Pre-`#130` (`d78e474a8`, `2026-12-15`) & Post-`#130` (`8ac16a979`, `2026-12-16`) dry runs (recorded from PR `#114` `6011d1a3d`):**
  - Rebased `#110` (`cfdfd6829`), `#111` (`538e7bbf2`), `#112` (`cbdbb1227`), `#113`, and `#117` (`23a8f1ca6`) onto `8ac16a979`, keeping `8ac16a979`'s [`STATUS.md`](STATUS.md) component rows untouched; `#84` (`00229bd51`) and `#109` (`a7d2d969f`) were reconciled earlier onto `d78e474a8`.
  - Earlier host dry run on `VMWARE006` (with stock `mb015` `vendor_boot_b.img` / `dtbo_b.img` present) passed `75/76` unit tests (including `tools.test_venus_hybrid_dtb.test_real_stock_hybrid_dtb_and_dtbo_merge`) + `2` `tools.test_venus_merge_plan` tests, `./build-venus.sh --sync-defconfig --hybrid-dtb --no-modules` (`7/7` `SHA256SUMS OK`, `fdtoverlay` + `dtbo_b[31]` `PASS`), and `W=1` `sm8350-xiaomi-venus.dtb` + driver objects.
- **Refreshed host-only reconciliation & scratch dry run (`2026-12-17`, build host `mb005`, `origin/main` `700eac349` -> `8603b523e`):**
  - Probed all **`21`** open `device:venus` PRs (`#83` `5ef3ba694`, `#84` `00229bd51`, `#109` `a7d2d969f`, `#110` `cfdfd6829`, `#111` `538e7bbf2`, `#112` `cbdbb1227`, `#113` `5b01c71c3`, `#114` `6011d1a3d`, `#117` `23a8f1ca6`, `#131` `d9ca5c3b6`, `#132` `2b266b068`, `#133` `798aad658`, `#134` `9c8320a7d`, `#135` `8998c6a0f`, `#136` `67e453ef8`, `#137` `e79bfec2e`, `#138` `58b43c4a4`, `#139` `e3cc4baf8`, `#140` `91436db4c`, `#141` `a84977a1e`, `#142` `6cb0cb60e`): `21/21` `MERGEABLE / CLEAN`, `git merge-tree --write-tree origin/main <head>` `rc=0` against `8603b523e`, `2/2` CI `SUCCESS` (`Build, DTB Check, and Packaging`).
  - Composed all `20` non-`#114` PRs sequentially in an isolated detached worktree (`/tmp/pr95-wt` off `700eac349`, plus `#114`'s [`STATUS.md`](STATUS.md) header link cleanly alongside `#142`'s line `73` Bluetooth `Open` cell; `700eac349..8603b523e` touched zero overlapping files): `64` changed files (`+15564/-248`), `0` conflict markers, `bash -n`, `sh -n`, and `python3 -m py_compile` exited `0`; `make -j2 ARCH=arm64 LLVM=1 W=1 CHECK_DTBS=y qcom/sm8350-xiaomi-venus.dtb` exited `0` (only allowlisted `/memory` `unit_address_vs_reg` warning); `make -j2 ARCH=arm64 LLVM=1 dt_binding_check` passed `CHKDT`/`STYLE`/`DTEX`/`DTC` on `samsung,s5khmx.yaml`, `samsung,s5k5e9.yaml`, and `samsung,s5k3t2.yaml` (`yamllint` skipped); `make -j2 ARCH=arm64 LLVM=1 W=1` built `Image`, `Image.gz`, and all `13` touched driver targets (`s5khmx.o`, `s5k5e9.o`, `s5k3t2.o`, `ov13b10.o`, `camss-csid-680.o`, `leds-qcom-flash.o`, `v4l2-flash-led-class.o`, `goodix_fp_spi.o`, `drivers/tee/qseecom/`, `qcom_battmgr.o`, `dwc3-qcom.o`, `uinput.o`, `uhid.o`) cleanly (`rc=0`).
  - **Blocked gates on build host `mb005` (`PACKAGE_BLOCKED 95`):**
    1. Stock `mb015` partition images (`~/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts/{boot_b.img,vendor_boot_b.img,dtbo_b.img}`) are absent on `mb005` (`~/phone-second-life-data/` contains only `mb003`), skipping `tools.test_venus_hybrid_dtb.test_real_stock_hybrid_dtb_and_dtbo_merge` and blocking `./build-venus.sh --hybrid-dtb` + `fdtoverlay` `dtbo_b[31]` verification.
    2. Alpine/musl host lacks `dpkg-deb`, `apt-get`, `aarch64-linux-gnu-gcc`, and `yamllint` (`./build-venus.sh --skip-kernel --no-modules --hybrid-dtb` exited `1`: `ERROR: could not fetch or locate static aarch64 busybox`), and `unittest discover -s tools` (`82/99` passed, `2` skipped) hit `12` BusyBox `realpath -m` errors in `venus-rootfs-sync`, `2` musl `<endian.h>`/`-Wsign-compare` compile errors in `tools/venus_ssc_probe.c`, and `1` uid `10000` vs `1000` `DBUS_SESSION_BUS_ADDRESS` mismatch in `test_venus_bt_audio_check.py`.

## GNSS (`QMI_LOC` / `ModemManager` / `gnss-share`) Root Causes & Post-Reboot Check (`M2011K2G`, `7.3.8-ga4092b5a759b`, `2026-12-15`, Issue `#73`)

Diagnosed and verified on `M2011K2G` (`VMWARE006`, kernel `7.3.8-ga4092b5a759b`, `tainted=0`) before (`boot_id` `b5f37738-b614-4821-91b7-01d1465f9be5`) and across a cold `systemctl reboot` (`boot_id` `3e65f108-b30b-4123-a89c-9ca6b74357ed`, `/run/boot-ok` present):

- **Failure 1 (`qmicli --loc-follow-nmea` `0` frames indoors) & `QMI_LOC` (`svc=16`) single-client probe:**
  - Out of the box after MPSS boot, `qmicli -d qrtr://0 --loc-get-nmea-types` returned `none` and `engine-lock` was uninitialized (`qmicli -d qrtr://0 --loc-get-engine-lock` returns `missing` because MPSS encodes the lock TLV as `0x12` rather than `libqmi`'s expected `0x10`).
  - `qmicli -d qrtr://0 --loc-follow-nmea` only sends `Register Events (0x0021)` (`mask=0x04`) and never calls `Start (0x0022)`; splitting `--loc-start` and `--loc-follow-nmea` over `-p` (`qmi-proxy`) times out after `30 s` because MPSS delivers `QMI_LOC` indications (`0x004B`, `0x003F`) *before* the corresponding response (`libqmi` registers its indication handler after the response), while direct `qrtr://0` drops the ephemeral client on process exit.
  - Added static arm64 `/usr/local/bin/venus-gnss-probe` (`tools/venus_gnss_probe.c`, `--self-test` verified under `qemu-aarch64`) that binds one `AF_QIPCRTR` socket to `QMI_LOC` (`svc=16`, port `95`), executes `SET_ENGINE_LOCK=1` (`NONE`), `SET_OP_MODE=4` (`STANDALONE`), `SET_NMEA_TYPES=0x0000ffff`, `REG_EVENTS=0x07` (`pos|sv|nmea`), and `START` (`session=0`, `PERIODIC`, `intermediate=1`, `interval=1000 ms`):
    - Initial indoor session start emitted `NMEA: $PSTIS,*61` (`0x0026`) plus `22` `1 Hz` `POSITION_REPORT_IND` (`0x0024`, `Session Status = 1` `IN_PROGRESS`) frames in `20 s`.
    - Post-reboot cold verification (`/usr/local/bin/venus-gnss-probe --duration 15`): `/run/venus-gnss-init.log` confirmed `QMI_LOC 0:95 lock=none mode=standalone nmea=0x0000ffff` and streamed `15/15` `1 Hz` `POSITION_REPORT_IND` frames (`status=1 (IN_PROGRESS)`, `xo_ticks=1248000815..1516808111`, ~`19.2 MHz` XO clock advancing monotonically); `sv=0`, `nmea=0` indoors during steady `IN_PROGRESS` streaming (`$GPGGA`/`$GPRMC`/`$GPGSV` and 3D fix require outdoor sky view / RF reception — marked `blocked-on-owner`). `tools/venus_gnss_probe.c` also validates NMEA-0183 XOR checksums and scrubs `$xxGGA`/`$xxRMC`/`$xxGLL` coordinates by default (`--raw-nmea` to print raw local values).
- **Failure 2 (`mmcli --location-enable-gps-nmea` `GeneralError`):**
  - Before unlocking/configuring `QMI_LOC`, `ModemManager` (`1.24.0-1+deb13u1`, `modem0`, `sim-missing`) received `Start (0x0022)` `FAILURE: GeneralError` (`Session Status = 7`).
  - `Documentation/xiaomi-venus/venus-remoteproc-init` now runs `/usr/local/bin/venus-gnss-probe --init` (with `qmicli` fallback) once MPSS is running, and `/etc/systemd/system/ModemManager.service.d/10-venus-remoteproc.conf` orders `ModemManager.service` `After=venus-remoteproc.service`.
  - Post-reboot: `qmicli -d qrtr://0 --loc-get-operation-mode` = `standalone`, `--loc-get-nmea-types` = `gga, rmc, gsv, gsa, vtg, pqxfi, pstis`, and `mmcli -m 0 --location-enable-gps-nmea` returned `successfully setup location gathering` with `enabled: gps-nmea` (then cleanly disabled). Note `ModemManager` still logs `<wrn> [modem0] couldn't setup required NMEA traces: Operation timed out` (`10 s`) on `Get NMEA Types` due to the MPSS indication-before-response ordering, then enables `Start` cleanly; `mmcli --location-inject-assistance-data` remains unsupported (`couldn't inject assistance data: Unsupported`).
- **Failure 3 (`gnss-share.service` exit `1`):**
  - Debian `gnss-share` (`0.8.2-1+b8`) defaulted to `device_driver="stm"` (`/dev/gnss0`, absent on SM8350 QMI_LOC) and required system group `geoclue` + `/var/cache/gnss-share`.
  - `Documentation/xiaomi-venus/venus-rootfs-sync` and `build-venus-rootfs.sh` (`verify_rootfs_contract()`) now create system group `geoclue`, `/var/cache/gnss-share`, `/etc/gnss-share.conf` (`socket="/var/run/gnss-share.sock"`, `group="geoclue"`, `device_driver="mm"`, `agps_directory="/var/cache/gnss-share"`), `/etc/systemd/system/gnss-share.service.d/10-venus-deps.conf` (`After=ModemManager.service venus-remoteproc.service`), and enable `gnss-share.service` in `multi-user.target.wants`.
  - Post-reboot: `gnss-share.service` `active (running)`, `/var/run/gnss-share.sock` (`srw-rw---- 1 root geoclue`), `AF_UNIX` client connection logged `Starting device` -> `Client connected` -> `Client disconnected` -> `Stopping device` (earlier `12 s` client trace observed `\r\n` ticks at `11.25 s` / `12.26 s` after `ModemManager`'s `10 s` `Get NMEA Types` wait).
- **2026-12-16 RFFE/DT/Kconfig audit & current state (PR `#113` on `8ac16a979`):**
  - Stock `live.dts`, [`sm8350-xiaomi-venus.dts`](../../arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts) (`&mpss` `modem.mdt`), and `omnipha_sm8350_defconfig` (`CONFIG_GNSS=m`, `CONFIG_QRTR=y`/`SMD`/`TUN`) confirm GNSS uses MPSS `QMI_LOC` over QRTR with no separate external GNSS regulator, eLNA GPIO, UART, or `location` GLINK edge required.
  - Pre-reboot live `qrtr-lookup` on `M2011K2G` (`7.3.8-gb8a6666417cd`, `2026-12-16 07:53 UTC`) again confirmed `svc=16 ver=2 node=0 port=95` (`Location service (~ PDS v2)`); `tools.test_venus_gnss` (`5/5` incl. native + `qemu-aarch64` `--self-test` & DTS/defconfig checks) + `W=1` `sm8350-xiaomi-venus.dtb` / `drivers/gnss/gnss.o` passed cleanly. Live outdoor `venus-gnss-probe --duration 90 --inject-utc` / `gnss-share` sky-view measurement remains blocked on device recovery (`post-reboot-device-unreachable` after `#72`) and outdoor sky view (`STATUS.md` stays `🟡` GPS/GNSS).
- **2026-12-20 read-only on-device GNSS inventory (`M2011K2G`, `7.3.8-gb8a6666417cd`, `boot_id` `4d2f9626-f9ba-4df0-bfce-5d9ccc8417c3`, `uptime = 3404.86 s`, after PR `#113` rebase onto `442f2e295`):**
  - `remoteproc0..2` (`adsp`, `slpi`, `modem`) all `running`; `dmesg` shows `gnss: GNSS driver registered with major 236` (`6.371 s`) and `remoteproc remoteproc2: remote processor modem is now up` (`7.229 s`).
  - `qrtr-lookup` confirmed `16  2  0  0  95  Location service (~ PDS v2)` alongside `ModemManager` (`1.24.0`), `gnss-share`, `qrtr-ns`, `rmtfs`, `tqftpserv`, and `venus-remoteproc` all `active`.
  - `/dev/qrtr-tun`, `/etc/gnss-share.conf` (`socket="/var/run/gnss-share.sock"`, `group="geoclue"`, `device_driver="mm"`, `agps_directory="/var/cache/gnss-share"`), `/run/gnss-share.sock` (`srw-rw---- 1 root geoclue`), and `/usr/local/bin/venus-gnss-probe` are present (`/dev/gnss*` and `/dev/wwan*` absent, expected for QRTR `QMI_LOC`).
  - Read-only `qmicli -d qrtr://0` returned `--loc-get-operation-mode` = `standalone`, `--loc-get-nmea-types` = `none`, `--loc-get-engine-lock` = `error: couldn't get engine lock: missing`; `mmcli -L` listed `/org/freedesktop/ModemManager1/Modem/0 [QUALCOMM INCORPORATED] 0` (`Location capabilities: 3gpp-lac-ci, gps-raw, gps-nmea, cdma-bs, agps-msa, agps-msb`, `signals: no`, `GPS refresh rate: 30 seconds`; `modem0` in `failed` state `sim-missing`, journal logging `couldn't load SUPL server` / `couldn't load supported assistance data types`).
  - Outdoor `venus-gnss-probe` / `gnss-share` NMEA fix remains unmeasured pending deployment of rebased PR `#113` and clear outdoor sky view (`STATUS.md` stays `🟡`).
