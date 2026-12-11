# Hardware & Bring-Up Status — OnePlus 9 Pro 5G (`LE2123`, `lemonadep`, `SM8350`)

Measured status for the OnePlus 9 Pro 5G test unit (`LE2123` EEA, device `lemonadep`, Qualcomm `SM8350` / `lahaina`, unlocked bootloader `orange`, active slot `_b`).

Every result below was measured on this unit; untested hardware blocks remain `not measured`.

## Verified Baseline

- **Date measured:** `2026-12-11`
- **Model:** OnePlus 9 Pro 5G (`LE2123`, `lemonadep`, `SM8350`)
- **Repository commit:** `699c33af851f` (`omnipha/linux-qualcomm-sm8350`, `main`)
- **Running kernel (`uname -a`):**
  `Linux (none) 7.3.8-g699c33af851f #1 SMP PREEMPT Fri Dec 11 17:49:34 CET 2026 aarch64 GNU/Linux` (Ubuntu Clang 21.1.8 / LLD 21.1.8)
- **Tested images (Android boot image header v3, slot `_b`, stock-`dtb#0` hybrid DTB with AVB-preserving v3 `vendor_boot`):**
  - `Image` (`44,827,136` B): `dc3f53d2e7b0e38d56777780051225e0a82b953b5bb749560d42cba9b7f44433`
  - `boot.img` (`24,764,416` B, default `lemonadep_watchdog=600`, BusyBox + Dropbear SSH): `13b155379ba588350d941165ca8732de1b176397d257bcc79ef4e82d31faed13`
  - `vendor_boot.img` (`201,326,592` B, hybrid `dtb#0` in-place + stock `AVB0`/`AVBf`): `b8bf9dda1c3323235b27cb46d9245292464a3c9ace3c493efb32b5646d54d913`
- **Stock OS return verified (`2026-12-11`):**
  - Restoring backed-up stock `boot_b.img` + `vendor_boot_b.img` and running `fastboot reboot` returned to OxygenOS 14 `LE2123_14.0.0.1902(EX01)` (`Linux localhost 5.4.254-qgki-gd2a1055adeb0 #1 SMP PREEMPT Mon Oct 27 11:48:37 CST 2025 aarch64 Toybox`, slot `_b`, `verifiedbootstate=orange`, `flash.locked=0`) with ADB ready in `18 s`.

## Automatic Return to Fastboot (`18d1:d00d`)

Mechanism (ported from `omnipha/linux-qualcomm-sm8450`):

- **Kernel panic path:** `drivers/power/reset/nvmem-reboot-mode.c` binds `soc:reboot_reason` (`qcom,reboot-reason`, PMK8350 SDAM2 `sdam@7100` `restart@48`, `mode-bootloader = <0x02>`) and registers an atomic panic notifier (`nvmem_reboot_mode_panic()`). On any kernel panic (with `panic=5` / `oops=panic`), it writes `0x02` (`bootloader`) to PMK8350 SDAM2 before rebooting; `ramoops@e9700000` (`pstore`) preserves console/dmesg across the warm reset.
- **Userspace watchdog & helper path:** BusyBox `/init` arms a default `600 s` (10 min) timer (`lemonadep_watchdog=600`, disarmed by `touch /run/boot-ok` or `lemonadep_watchdog=0`) and invokes `/sbin/lemonadep-reboot-fastboot` -> `/sbin/reboot-bootloader` (`LINUX_REBOOT_CMD_RESTART2` with `"bootloader"`, fallback `panic=2` + SysRq `c`). If USB UDC setup fails with `panic_on_no_udc=1`, `/init` triggers fastboot return immediately.
- **Hard-hang / hardware watchdog boundary:** Mainline exposes no active hardware watchdog device (`/sys/class/watchdog` empty; Gunyah/TZ owns the APSS watchdog and `qcom,wdt@17c10000` is not available to non-secure EL1, and `watchdog: Hard watchdog permanently disabled`). An early EL1 hard lockup or XPU security violation (such as accessing an XPU-protected register before `nvmem-reboot-mode` runs) traps into Qualcomm XBL RamDump (`05c6:900e`), which does not auto-reset on its own; from a host connected over USB, sending Qualcomm Sahara `SAHARA_RESET_REQ` (`cmd=0x07`) exits `05c6:900e` and returned this unit to fastboot `18d1:d00d` in ~`20 s` (measured `2026-12-11`), while power + volume hold remains the physical fallback.

### Measured Return Times (`OnePlus 9 Pro 5G LE2123`, `7.3.8-g699c33af851f`, commit `699c33af851f`, `2026-12-11`)

| Scenario | Boot method | Kernel / commit / date | Measured return to `18d1:d00d` | Notes |
|---|---|---|---|---|
| Forced kernel panic (`panic=2` + `echo c > /proc/sysrq-trigger`) | `fastboot boot` (hybrid `vendor_boot_b`) | `7.3.8-ga2c2af671e93-dirty` (`2026-12-11`) | `8.1 s` | `dmesg-ramoops-0` (`137,596` B) & `console-ramoops-0` (`197,248` B) preserved in `/sys/fs/pstore` |
| Forced kernel panic (`panic=2` + `echo c > /proc/sysrq-trigger`) | Flashed `boot_b` + `vendor_boot_b` (`fastboot reboot`) | `7.3.8-g699c33af851f` / `699c33af851f` (`2026-12-11`) | `8.1 s` | Flashed UFS boot up in `10.1 s`; `console-ramoops-0` (`197,351` B) preserved on subsequent boot |
| Userspace watchdog expiry (`lemonadep_watchdog=30`, no `/run/boot-ok`) | `fastboot boot` | `7.3.8-g699c33af851f` / `699c33af851f` (`2026-12-11`) | `42.2 s` total (`6.1 s` after timer expiry at `+36.1 s`) | Default image arms `lemonadep_watchdog=600` (`sleep 600` verified active on flashed boot) |
| Deliberate broken boot (`rdinit=/nonexistent`, `panic=5`) | `fastboot boot` | `7.3.8-g699c33af851f` / `699c33af851f` (`2026-12-11`) | `15.1 s` after `Booting OKAY` | `boot.img` sha256 `a110ad52...`; kernel panics before userspace, `nvmem_reboot_mode_panic()` writes `0x02` |
| Direct userspace helper (`/sbin/lemonadep-reboot-fastboot`) | Flashed `boot_b` + `vendor_boot_b` (`fastboot continue`) | `7.3.8-g699c33af851f` / `699c33af851f` (`2026-12-11`) | `8.1 s` | Invoked over SSH (`root@172.16.42.1`) |

> [!NOTE]
> SM8350 ABL quirk observed during testing: after `fastboot flash` (or a failed `fastboot boot`), run `fastboot reboot bootloader` before calling `fastboot boot`, otherwise ABL rejects `fastboot boot` with `Failed to load/authenticate boot image: Load Error`.

## First Mainline Boot Evidence (`OnePlus 9 Pro 5G LE2123`, `7.3.8-g699c33af851f`, commit `699c33af851f`, `2026-12-11`)

### SSH Login over USB-C (`172.16.42.1/24`, `rndis_host` + Dropbear ED25519)

```text
$ ssh -i ~/.ssh/id_ed25519 root@172.16.42.1 'uname -a; id; cat /proc/uptime; ip addr show usb0'
Linux (none) 7.3.8-g699c33af851f #1 SMP PREEMPT Fri Dec 11 17:49:34 CET 2026 aarch64 GNU/Linux
uid=0(root) gid=0(root) groups=0(root)
4.95 35.63
2: usb0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc pfifo_fast qlen 1000
    link/ether 02:00:00:83:50:01 brd ff:ff:ff:ff:ff:ff
    inet 172.16.42.1/24 scope global usb0
       valid_lft forever preferred_lft forever
```

### USB Gadget Serial Shell (`/dev/ttyACM0` <-> `/dev/ttyGS0`)

```text
/ # uname -a; ps | grep 'sleep 600'
Linux (none) 7.3.8-g699c33af851f #1 SMP PREEMPT Fri Dec 11 17:49:34 CET 2026 aarch64 GNU/Linux
  109 root     sleep 600
```

### Console Log Excerpt up to Initramfs Shell (serial/vbmeta redacted)

```text
[    0.296579] probe of 100000.qcom,gcc with driver sm8350-gcc returned 0 after 0 usecs
[    0.299599] qcom_scm: convention: smc arm 64
[    0.300161] qcom_scm firmware:scm: qseecom: found qseecom with version 0x1402000
[    0.300344] probe of firmware:scm with driver qcom_scm returned 0 after 0 usecs
[    0.326833] probe of b220000.interrupt-controller with driver qcom_pdc returned 0 after 462 usecs
[    0.353338] probe of 18200000.rsc:regulators-1-ml with driver qcom-rpmh-regulator returned 0 after 2629 usecs
[    0.354806] probe of 18200000.rsc:regulators-0-ml with driver qcom-rpmh-regulator returned 0 after 4210 usecs
[    0.359267] arm-smmu 15000000.apps-smmu: probing hardware configuration...
[    0.359843] arm-smmu 15000000.apps-smmu: 	preserved 0 boot mappings
[    0.375281] [drm] Initialized simpledrm 1.0.0 for e4d00000.framebuffer on minor 0
[    0.419740] simple-framebuffer e4d00000.framebuffer: [drm] fb0: simpledrmdrmfb frame buffer device
[    0.419836] probe of e4d00000.framebuffer with driver simple-framebuffer returned 0 after 44983 usecs
[    0.427912] spmi_pmic_arb c440000.qcom,spmi: PMIC arbiter version v5 (0x50020000)
[    0.445776] probe of c440000.qcom,spmi with driver spmi_pmic_arb returned 0 after 17981 usecs
[    0.451487] probe of a6f8800.usb-ml with driver dwc3-qcom-legacy returned 0 after 3780 usecs
[    0.611194] probe of c440000.qcom,spmi:qcom,pmk8350@0:sdam@7100 with driver qcom,spmi-sdam returned 0 after 236 usecs
[    1.044212] probe of f100000.pinctrl with driver sm8350-tlmm returned 0 after 166384 usecs
[    1.046351] probe of 88e3000.phy-ml with driver qcom-snps-hs-femto-v2-phy returned 0 after 451 usecs
[    1.113111] probe of a600000.usb with driver dwc3 returned 0 after 61999 usecs
[    1.114104] probe of soc:reboot_reason with driver nvmem-reboot-mode returned 0 after 130 usecs
[    2.061306] Freeing unused kernel memory: 896K
[    2.063667] Run /init as init process
[    2.110673] initramfs: mounted /proc /sys /dev /dev/pts
[    2.117669] initramfs: arming userspace fastboot watchdog (30s; touch /run/boot-ok to disarm)
[    2.220806] probe of gadget.0 with driver configfs-gadget.lemonadep returned 0 after 62776 usecs
[    2.241941] initramfs: usb gadget bound OK
[    2.257290] initramfs: dropbear started on 172.16.42.1:22
[    2.260786] initramfs: starting shell on /dev/ttyGS0
```

## Hardware Bring-Up Matrix (`OnePlus 9 Pro 5G LE2123`, `7.3.8-g699c33af851f`, `2026-12-11`)

Tracked in issue `#5` bring-up order:

| Hardware block | Status | Measured evidence (`LE2123`, `7.3.8-g699c33af851f`, `2026-12-11`) |
|---|---|---|
| Core SoC (GCC, RPMh clk/regulators, PDC, TLMM, SMMU, SPMI/PMK8350 SDAM, `nvmem-reboot-mode`, `ramoops`, `#18`) | Working | All probe `0`; `reboot_reason` fastboot return and `pstore/ramoops` verified; default cmdline cleaned (`loglevel=7`, removed `initcall_debug`/`ignore_loglevel`): `0` `gpiolib_shared` entries in `/sys/kernel/debug/devices_deferred` (all 146/146 transient proxies resolve once `sm8350-tlmm` probes), `612` clean-boot `dmesg` lines (`0` `initcall` / `gpiolib_shared` lines), initramfs shell + Dropbear SSH ready in `0.90 s` kernel uptime (`LE2123`, `7.3.8-g699c33af851f`, `2026-12-11`) |
| UFS storage (`ufshc@1d84000`, `ufsphy_mem@1d87000`, `#6`) | Working | `1d87000.ufsphy-ml` (`qcom-qmp-ufs-phy`) & `1d84000.ufshc-ml` (`ufshcd-qcom`, IOMMU group 1, 0 SMMU faults) probe `0`; SKhynix `HN8T15BZGKX016` enumerates all 6 LUNs (`sda` 232 GiB, `sdb`/`sdc` 8 MiB, `sdd`/`sdf` 32 MiB, `sde` 6 GiB) + RPMB (`0:0:0:49476`); GPT partitions (`super`, `userdata`, `persist`, `boot_b`, `vendor_boot_b`, `dtbo_b`, `vbmeta_b`) visible; full 201,326,592 B read-only SHA-256 of `/dev/sde55` (`vendor_boot_b`) matches host image `c63ebd71...` (`LE2123`, `7.3.8-g699c33af851f`, `2026-12-11`) |
| USB (`a6f8800.usb-ml`, `a600000.usb`, `88e3000.phy-ml`, `88e8000.phy-ml`, `#7`) | Partial (QMP SuperSpeed PHY, 125 MHz PIPE clk, DWC3 DRD/host xHCI & sysfs role-switch working; USB-PD/UCSI pending ADSP `#13`/`#17`, 5 Gbps wire speed untested on attached USB 2.0-only cable) | `88e8000.phy-ml` (`qcom-qmp-combo-phy`), `88e3000.phy-ml` (`qcom-snps-hs-femto-v2-phy`), `a6f8800.usb-ml` (`dwc3-qcom-legacy`), and `a600000.usb` (`dwc3`, IOMMU group 14, `reg = 0xe000` fixing DWC31 `DWC3_LLUCTL` `0xd024` fault) all probe `0` with `0` SMMU faults without `qcom,select-utmi-as-pipe-clk`; `88e8000.phy-ml::pipe_clk` runs at `125 MHz`, `udc/maximum_speed=super-speed`, `/sys/class/typec_mux/88e8000.phy-ml-{mux,switch}` registered; live `device -> host -> device` via `/sys/class/usb_role/a600000.usb-role-switch/role` verified (`xhci-hcd.1.auto` probes `0` with `usb1` `480M` + `usb2` `10000M` USB 3.10 root hubs, then re-enumerates `1d6b:0104` gadget + SSH); attached test cable carries USB 2.0 lines only (confirmed `480M` / `usb4-port1: not attached` in stock OOS14 and both QMP normal/reverse lane orientations) (`LE2123`, `7.3.8-g699c33af851f`, `2026-12-11`) |
| Display panel & backlight (`ae01000.display-controller`, `ae94000.dsi`, `panel-samsung-s6e3hc3`, `#8`) | Working (`1080x2412@120Hz` DSC 1.1 native `msm` DRM + MIPI DCS backlight; Pixelworks Iris kept powered in bootloader Analog Bypass via `vreg_l8c_1p8`) | `msm` 1.13.0 (`dpu` rev `0x70000000`) binds `ae94000.dsi` + `samsung,s6e3hc3-amb670yf01` (`card1-DSI-1`: `connected`, `enabled`, `1080x2412`; `fb0`: `msmdrmfb` `1080x2412` replacing `simpledrm`); live MIPI DCS hardware readback (`panel_state`): `rddpm=0x9f(1)`, `rdctrld=0x28(1)`, backlight `/sys/class/backlight/ae94000.dsi.0` (`0..4095`) verified `1024 -> 0x0400`, `2048 -> 0x0800`, `512 -> 0x0200`, `1024 -> 0x0400`; MDSS IRQs advance across frame commits (`msm` `214 -> 270`, `dsi_isr` `136 -> 142`) with `0` post-takeover DPU/TE/SMMU errors (`LE2123`, `7.3.8-g15ef652a73b0`, commit `15ef652a73b0`, `2026-12-11`) |
| Touch (`900000.dma-controller-ml`, `990000.i2c-ml`, `synaptics-tcm 5-004b`, `#9`) | Working (probe, live `REPORT_DELTA` sensor frame, `/dev/input/event0` `ABS_MT_*` & `REPORT_TOUCH` enable verified; physical finger tap capture not performed on remote bench) | `gpi_dma0`, `i2c4` (`0x990000`, 400 kHz), and `synaptics-tcm` (`syna,s3908` at `0x4b`, `vreg_l3c_3p0` 3.008 V + `touch_vcc_1p8` GPIO 197 + enable GPIO 31 + reset GPIO 22 + IRQ GPIO 23, with SM8350 TLMM EGPIO ownership fix in `pinctrl-sm8350.c`) probe `0` on cold boot with `0` deferred entries; identifies `Synaptics TCM s3908-15.0.0 v1 mode 1`, `App fw v1.0 (EE003022) status 0 max 1439x3215 objs=10`; parses 16-bit report config (`pre=56 obj=96 x=8:16 y=24:16`); live `REPORT_DELTA` hardware frame read (`code=0x12 len=1402`, `wait=61`, `dis=0`) and synthetic 16-bit decode (`zero_len=7 active=0; ref_active=1 idx=0 cls=1 x=720 y=1608 wx=10 wy=6 in_range=1`); registers `/dev/input/event0` (`Synaptics TCM Oncell Touchscreen`, `PROP=2`, `EV=b`, `KEY=400`, `ABS=663800001000003`); opening `/dev/input/event0` returns `enable REPORT_TOUCH -> 0` (`gpi-dma` 33 IRQs, `synaptics_tcm_report` 21 IRQs) (`LE2123`, `7.3.8-ge2dc1827ee1a`, commit `e2dc1827ee1a`, `2026-12-11`) |
| Battery / charger / fuel gauge (`988000.i2c-ml`, `bq28z610-0`, `pmk8350_vadc`, `qcom-battmgr`, `#10`) | Working (`bq28z610` fuel gauge & `pmk8350_vadc` working; `qcom-battmgr` VADC fallback working while ADSP `charger_pd` deferred `#13`/`#17`) | TI `bq28z610` dual-cell fuel gauge on `i2c2` (`0x988000`, 100 kHz, addr `0x55`) probes `0` on cold boot (`/sys/class/power_supply/bq28z610-0`: `present=1`, `status=Full`, `capacity=100`, `voltage_now=8685000` uV, `current_now=7000` uA, `temp=271` d°C, `charge_now=814000` uAh, `charge_full=814000` uAh, `charge_full_design=2220000` uAh, `health=Good`, `technology=Li-ion`, `uevent` 24 lines, `0` errors); `pmk8350_vadc` (`adc-ml@3100`, `iio:device0`) exposes live `pm8350b_vbat_sns=4342731` uV, `pm8350b_usb_in_v_div_16=5071968` uV, `pm8350b_vph_pwr=4348572` uV, `pm8350_vph_pwr=4352463` uV, and PMK8350/PM8350/PM8350B die temps (`28.4`–`29.7` °C); loading `pmic_glink` + `qcom_battmgr` exposes `qcom-battmgr-bat` (`present=1`, `voltage_now=4343511` uV), `qcom-battmgr-usb` (`online=1`, `voltage_now=5080272` uV), and `qcom-battmgr-wls` with clean `-ENODATA` and valid `uevent` while ADSP `charger_pd` is offline (`0` deferred entries) (`LE2123`, `7.3.8-g434cf1efb9b5`, commit `434cf1efb9b5`, `2026-12-11`) |
| Thermal (`tsens0`, `tsens1`, `cpufreq-hw`, `pm8350`/`pm8350b` temp-alarm, `#11`) | Working | `tsens0` (15 sensors, `0xc263000`), `tsens1` (14 sensors, `0xc265000`), `qcom,sm8350-cpufreq-epss` (`0x18591000`, `policy0` `300`–`1804.8 MHz`, `policy4` `710.4`–`2419.2 MHz`, `policy7` `844.8`–`2841.6 MHz`), and `pm8350`/`pm8350b` `temp-alarm` (backed by `pmk8350_vadc` die temp channels) probe `0` (`0` deferred); 32 `/sys/class/thermal/thermal_zone*` registered (`29` TSENS + `bq28z610-0` + `pm8350-thermal` + `pm8350b-thermal`) and 3 CPUfreq cooling devices (`cpufreq-cpu0` max 15, `cpufreq-cpu4` max 15, `cpufreq-cpu7` max 18) bound (`cdevs=3` on all 12 CPU zones); idle temps `28.2`–`33.0 °C` (`cpu0` `32.4 °C`, `cpu7-top` `31.1 °C`, `gpu-top` `31.2 °C`, `pm8350` `28.5 °C`, `pm8350b` `29.8 °C`, `bq28z610-0` `28.2 °C`); 6 s 8-thread CPU burn raised temps to `cpu5-bottom`/`cpu7-top` `92.6 °C`, `pm8350` `45.4 °C` and triggered active passive-trip (`90 °C`) throttling (`policy4` throttled to `710.4 MHz`, `policy7` to `2592.0 MHz`) (`LE2123`, `7.3.8-g434cf1efb9b5`, commit `3a26e4111d4b`, `2026-12-11`) |
| WLAN / BT (`1c00000.pcie-ml`, `wcn6855-pmu`, `ath11k_pci`, `890000.serial`, `hci_uart`, `#12`) | Working (dual-band WLAN scan & BT `hci0` `UP RUNNING` + BLE scan verified; WLAN AP association not run on headless bench without provisioned test AP) | `wcn6855-pmu` (GPIOs `64`/`65`/`153`, SMPS floors `s2e`/`s11b` `0.952 V`, `s12b` `1.352 V`, `s1c` `1.888 V`, `pmr735a_l7` RF antenna switch `2.8 V`), `1c06000.phy-ml` (`qcom-qmp-pcie-phy`), and `1c00000.pcie-ml` (`qcom-pcie`, PCIe Gen.2 x1 `5.0 GT/s` link up, `0000:01:00.0` `17cb:1103`) probe `0` (`0` SMMU faults, `0` deferred WLAN/BT devices); `ath11k_pci` (`wcn6855 hw1.1`, `ATH11K_HW_WCN6855_HW11`, `num_vdevs=3`, `soc_id 0x400c0110`, `MSI vectors: 32`, stock `amss.bin` `WLAN.HSP.1.1-01737-QCAHSPSWPL_V1_V2_SILICONZ-1.499991.13.512711.3` + `m3.bin` + on-device `bdwlan.elf`/`regdb.bin`) registers `phy0` + `wlan0` (`mhi`/`ce`/`DP_EXT_IRQ` active) and `NL80211_CMD_TRIGGER_SCAN` returns `55` nearby BSSs (`37` on 2.4 GHz + `18` on 5 GHz, `-89` to `-67 dBm`); `890000.serial` (`ttyHS1`, 4-wire `qup18` GPIOs `68`–`71`) + `hci_uart` (`qcom,wcn6855-bt`, `Product ID 0x13`, `SOC 0x400c0110`, `ROM 0x100`, stock `hpbtfw10.tlv` + `hpnv10.bin` `BTFM.HSP.1.0.0-00810-QCAHSPROMZ-1.515800.1.555077.1`) brings `hci0` `UP RUNNING` (`flags=0x5`, BT 5.2 `hci_ver=0xb`) after locally-administered public BD address config and discovers `45` BLE events (`-109` to `-52 dBm`) (`LE2123`, `7.3.8-g96b9020a2873`, commit `96b9020a2873`, `2026-12-11`) |
| Audio (`adsp`, `qcom_pd_mapper`, `q6core`/`q6afe`/`q6asm`/`q6adm`, `lpass_audiocc`, `lpass_tlmm`, Bolero `rx`/`tx`/`va` macros, `swr1`/`swr2`, `wcd9385`, `tfa9874@34`/`35`, `snd-sm8250`, `#13`) | Working (ADSP remoteproc, APR, Bolero/SoundWire, WCD9385, dual TFA9874 speaker amps, ALSA card `0 [Pro]: sm8250 - OnePlus 9 Pro`, `1379` controls, `TERT_MI2S_RX` speaker playback & `RX_CODEC_DMA_RX_0` WCD playback verified; full UCM2 routing/acoustic & mic capture profiles pending) | `remoteproc0` (`3000000.remoteproc-ml`, stock `adsp.mdt` `8,628` B + `adsp.b00..b25` from `modem_b` `/dev/sde36`, `aoss_qmp@c300000`, `ipcc@408000`, `smp2p-adsp`) boots to `state=running`; `qrtr-smd` + `qcom_pd_mapper` (`qcom,lahaina` -> `sm8350_domains`) delivers `PDR: msm/adsp/audio_pd state=0x1fffffff`; APR probes `q6core` (`4:3`), `q6afe` (`4:4`, `TERTIARY_MI2S_RX` `sd-lines=<1>`, `TERTIARY_MI2S_TX` `sd-lines=<0>`), `q6asm` (`4:7`), `q6adm` (`4:8`); `lpass_audiocc` (`0x32a90a0`/`0x32a90a8` CGCR resets), `lpass_tlmm@33c0000`, `va_macro@3370000`, `rx_macro@3200000`, `tx_macro@3220000`, `swr1@3210000` (`1` din / `6` dout, SPI 155), `swr2@3230000` (`4` din / `0` dout, SPI 166 + PDC 130), `wcd938x` (`sdw:2:0:0217:010d:00:4` RX + `sdw:3:0:0217:010d:00:3` TX, TLMM GPIO 88 reset, `vreg_s10b_1p8` + `vreg_bob`), and dual NXP `tfa987x` (`7-0034` & `7-0035` on `i2c19` `0x894000`, `Chip revision: 0x0c74`, TLMM GPIOs 15/42 reset, `vreg_s10b_1p8`) all probe `0` with `0` deferred audio devices; `snd-sm8250` registers ALSA card `0 [Pro]: sm8250 - OnePlus 9 Pro` (`controlC0`, `pcmC0D0p/c`, `pcmC0D1p/c`, `pcmC0D2p/c`, `1379` mixer controls, `OnePlus 9 Pro Headset Jack` `input2`); direct `<sound/asound.h>` ioctl verification (`48 kHz`, `S16_LE`, 2 ch) streamed `4800` frames + `drain=0` on `pcmC0D0p` (`TERT_MI2S_RX Audio Mixer MultiMedia1=1` -> dual TFA9874) and `4800` frames on `pcmC0D1p` (`RX_CODEC_DMA_RX_0 Audio Mixer MultiMedia2=1` -> WCD9385; `drain=-1` and `pcmC0D2c` `xfer[0] err=5` without UCM2 DAPM output/mic switches enabled); note: booting stock ADSP resets PM8350B Type-C PHY and drops active USB-C gadget `usb0` ~1.5 s after ADSP up (tracked in `#24`) (`LE2123`, `7.3.8-g0a18ebe6983b`, commits `0a18ebe6983b` + `0e49ba72f`, `2026-12-11`) |
| Modem / WWAN (`#14`) | Working (MPSS `running`, IPA `rmnet_ipa0` `UP`, 50 QRTR services, QMI DMS/NAS verified; no SIM / data call untested) | Measured on `LE2123` (`7.3.8-g0a18ebe6983b`, DT commit `c8b3ae65917e`, `2026-12-11`): fixed SM8350 `ipa@1e40000` off-by-one IRQ (`GIC_SPI 655` -> `654`, matching stock `0x28e`); `ipa 1e40000.ipa-ml` probes `0` with stock `ipa_fws.mdt` (`6,868` B + `.b00..b04`), fires `GICv3 686 Edge ipa` (`1`) and `GICv3 464 Level gsi` (`18`), registers `rmnet_ipa0` (`<UP,LOWER_UP>`, MTU `1500`), zero SMMU faults; `remoteproc1` (`4080000.remoteproc-ml`) boots `modem.mdt` (`8,788` B + `.b00..b25`) to `running` with `/dev/qcom_rmtfs_mem1` (`0x9b800000`, `0x280000`) + RAM-only read-only RMTFS + QRTR TFTP (`svc=4096`) + `qcom_pd_mapper`; `50` QRTR services up (`WDS`, `DMS`, `NAS`, `UIM`, `VOICE`, `LOC`, `DPM`, `IPA`); QMI `DMS` (`GET_CAPS`, `GET_MFR='QUALCOMM INCORPORATED'`, `GET_REV='Q_V1_P14'`, `SET_OP_MODE=ONLINE` `result=0 err=0`) and `NAS` (`GET_SERVING_SYS` `result=0 err=0`, emergency/limited camp without SIM) verified; no cellular data call tested without SIM |
| GPS (`#15`) | Working (QMI LOC GNSS engine unlocked, 1 Hz NMEA + SV + position indications verified indoors; outdoor sky fix untested) | Measured on `LE2123` (`7.3.8-g0a18ebe6983b`, DT commit `c8b3ae65917e`, `2026-12-11`): no separate board GNSS/eLNA DT nodes in stock `live_fdt` (RF/LNA managed by MPSS); QRTR `QMI_LOC` (`svc=0x10`, `node=0 port=98`) responds to `GET_OP_MODE` (`0x004b`), `SET_OP_MODE` (`0x004a` -> standalone), `SET_NMEA_TYPES` (`0x003e`), `SET_ENGINE_LOCK` (`0x003a` -> `NONE`, `result=0 err=0`), `REG_EVENTS` (`0x0021`, `0x47`), `START` (`0x0022`, `result=0 err=0`), and `STOP` (`0x0023`, `result=0 err=0`); streams 1 Hz `POSITION_REPORT_IND` (`0x0024`, `IN_PROGRESS`), `GNSS_SV_INFO_IND` (`0x0025`), and `NMEA_IND` (`0x0026`, `$GPGSV,1,1,0,1*54` indoors on bench; outdoor satellite lock untested) |
| Cameras (`#16`) | not measured | — |
| Sensors (SLPI / ADSP, `#17`) | Working (SLPI `running`, `oplus-sensor-devinfo` SMEM 130 `6792` B, `/dev/fastrpc-sdsp`, QRTR `svc=400`, live accel/gyro/ALS/RGB/proximity/mag/gravity/rotv streaming verified) | Measured on `LE2123` (mainline `7.3.8`, commit `fbc7cf42ae24`, `2026-12-11`): `oplus-sensor-devinfo` (`soc:oplus_sensor`) probes `0` and populates SMEM `130` (`6792` B, SM8350 layout `OPLUS_HW_CONFIG_MAX=3`, `OPLUS_MAX_VIRT_SENSORS=8`: `als(name=8 bus=0 irq=0) ps(name=1 bus=5 irq=89) cct_rear(name=1 bus=1 pub=7)`); `remoteproc2` (`5c00000.remoteproc-ml`, stock `slpi.mdt` `8,468` B + `.b*` from `modem_b`) boots to `state=running` (`0` SMMU faults); `fastrpc` registers `/dev/fastrpc-sdsp` (`compute-cb@1..3`, IOMMU groups `17..19`); with `hexagonrpcd -f /dev/fastrpc-sdsp -d sdsp -s` serving `socinfo` (`soc_id=415`, `MTP`) + read-only `persist` sensor registry, QRTR `svc=400` (`node=9 port=13`, Snapdragon Sensor Core) enumerates and streams live samples: `accel` (`icm4x6xx`: `0.072, 0.187, 9.774 m/s²`), `gyro` (`icm4x6xx`: `0.005, -0.003, 0.002 rad/s`), `ambient_light` (`amsTCS37`: `0.793 Lux`, raw `2204`), `rgb` (`2403.903`), `proximity` (`FAR`, raw `12`), `mag` (`ak0991x`), `gravity` (`0.069, 0.186, 9.804 m/s²`), `rotv` (`0.008, -0.006, -0.281, 0.959`), `game_rv`, and `sar` (`aw9610x` SUID registered) |
