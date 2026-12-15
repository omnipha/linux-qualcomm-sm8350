<div align="center">

# 📱 Xiaomi Mi 11 · `venus`

![Model](https://img.shields.io/badge/model-M2011K2G-FF6900)
![SoC](https://img.shields.io/badge/SoC-Snapdragon%20888%20(SM8350)-325EA8)
![State](https://img.shields.io/badge/state-first%20boot-yellowgreen)
![Units](https://img.shields.io/badge/measured%20on-1%20unit-lightgrey)

[⬅ Back to overview](../../README.md) · [🔬 Full measurements](status-details.md) · [🧪 Flash & measure](MEASURE.md) · [🔀 Merge plan](MERGE-PLAN.md) · [🛠️ Build](BUILD.md) · [💿 Debian rootfs](ROOTFS.md) · [🧭 Bring-up plan](BRINGUP.md) · [🔬 OnePlus 9 Pro status](../oneplus-lemonadep/STATUS.md)

</div>

✅ works · 🟡 partial · ⚪ not measured · 🔴 blocked

Measured on `M2011K2G` (`1` unit, `VMWARE006`), kernel `7.3.8-gd53cfe8a396f` (commit `d53cfe8a3`, `2026-12-13`) through `7.3.8-gb8a6666417cd` (commit `b8a666641`, `2026-12-14`). Results do not transfer to other units or models.

## 🧱 Core

| | Area | State | Open |
|---|---|---|---|
| ✅ | Boot, storage | UFS 3.1 `HS_GEAR4` 2L (`1033.0 MiB/s` QD4 read, `38.4k` IOPS), ICE `1056.4 MiB/s`, QSEECOM `0x1402000`, ADSP PAS `running` (`0` SMMU/reloc faults, `7.3.8-g1b13d737dcde`, `2026-12-14`) | QCE `BROKEN` upstream |
| ✅ | Persistent rootfs | Debian 13 (`trixie`) ext4 on `userdata` (`/dev/sda34`, `221G`), `deck`/`keel`/`rudder`, reboot `boot_id` verified (`7.3.8-g0f18caa5537d`, `2026-12-13`) | |
| ✅ | Fastboot return | `601.25 s` watchdog return to `18d1:d00d` via `nvmem-reboot-mode` (`7.3.8-gd53cfe8a396f`, `2026-12-13`) | TZ-owned WDT; panic reset untested |
| ✅ | Thermal, cpufreq | 33 zones (29 TSENS + 4 PMIC), 3 cpufreq policies (`0.30–1.80`, `0.71–2.42`, `0.84–2.84 GHz`), LMh DCVSH + `90 °C` trip (`7.3.8-g2dcbfd4b1cae`, `2026-12-13`) | `PMR735B` unpopulated on SID 5 |

## 🖥️ Display and input

| | Area | State | Open |
|---|---|---|---|
| ✅ | Display, backlight | Native `msm` DPU/DSI (`card1-DSI-1`, `38_08_0a`, `1440×3200 @ 120 Hz` DSC 1.1, upright `keel`/`deck`, `0` SMMU/underrun errs) & `ae94000.dsi.0` DBV `0..2047` (`7.3.8-g75d66d1538fd`, `2026-12-13`) | `60 Hz` / `90 Hz` mode switching & panel power-off/suspend untested |
| 🟡 | Keys | `pmic_pwrkey`, `pmic_resin`, `gpio-keys` registered (`7.3.8-gd53cfe8a396f`, `2026-12-13`) | Physical keypress events untested |
| ✅ | Touch | `stmfts_spi` `spi0.0`/`spi1.0` (`chip_id 0x3639`, `fw 0x0083`, `cfg 0x0047`, `7 MHz`), `event2` `0..1439×0..3199`, `771` IRQ `174` interrupts, `ABS_X=1419`, `ABS_Y=2444`; owner confirmed working in desktop use (`7.3.8-g1b13d737dcde`, `2026-12-14`) | Optional instrumented `evtest` capture ([issue #65](https://github.com/omnipha/linux-qualcomm-sm8350/issues/65)) |
| ✅ | GPU | Adreno 660, GMU `v3.1.8`, `freedreno` `FD660` GLES 3.2 (`909.4 FPS` Julia / `99.9 FPS` `es2gears_wayland`, `keel`), Turnip Vulkan `1.3.305` (`vkcube --wsi wayland --c 30` `RC=0`), devfreq `315–840 MHz` (`7.3.8-gb8a6666417cd`, `2026-12-14`) | |

## 📡 Connectivity

| | Area | State | Open |
|---|---|---|---|
| ✅ | Wi-Fi, Bluetooth | `pcie0` Gen.2 x1 (`17cb:1103`), `ath11k_pci` (`wcn6855 hw1.1`, `ETHTOOL_GPERMADDR` `00:00:00:00:00:00`, `venus-wifi-init` `02:00:xx:xx:xx:xx` `addr_assign_type=3`, `20-venus-wifi.conf` `scan-rand-mac-address=no`, `31` BSS scan, WPA/RSN `nmcli connection up` + DHCPv4/v6 + WLAN SSH `HE-MCS 4/9`, `0` `failure 99`, `iperf3` TCP `98.2` Mbps DL / `47.9` Mbps UL `0` retr); `hci0` `Powered: yes`, `100` scan lines (`7.3.8-ga4092b5a759b`, PR `#104` [`2ba9111c3`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/2ba9111c3), `2026-12-15`) | Optional desktop UI indicator / BT audio profile untested |
| 🟡 | USB | DWC3 DRD/OTG (`usb1` `480M` + `usb2` `10000M` xHCI, gadget `bcdUSB 2.10` / 5 Gbps BOS, negotiated `480M`), `88e8000` QMP PHY (`125 MHz` pipe), Type-C `ucsi_glink` PD 3.0 (`port0` `reverse`), `fsa4480` (`0-0042`), survives `adsp` startup (`7.3.8-g5c44e84012cd`, `2026-12-14`) | USB 5 Gbps wire (`usb4-port2` `not attached`, stock DTBO `high-speed`), normal-orientation flip, external host peripheral untested |
| 🟡 | Modem, GPS | Modem (`4080000` `running`), IPA `rmnet_ipa0` `<UP,LOWER_UP>`, `qmicli` DMS/NAS/UIM & `QMI_LOC` (`standalone`) (`7.3.8-g1b13d737dcde`, `2026-12-14`) | SIM steps / `online` mode ([issue #72](https://github.com/omnipha/linux-qualcomm-sm8350/issues/72)); NMEA frames / `gnss-share` ([issue #73](https://github.com/omnipha/linux-qualcomm-sm8350/issues/73)) |
| ✅ | NFC | `nxp-nci_i2c` `3-0028` (`884000.i2c-ml`), `/sys/class/nfc/nfc0`, `NETLINK_GENERIC` `DEV_UP`/`GET_DEVICE`/`DEV_DOWN` OK, IRQ `87` `0 -> 6` (`7.3.8-g1b13d737dcde`, `2026-12-14`) | Physical NFC tag polling untested ([issue #74](https://github.com/omnipha/linux-qualcomm-sm8350/issues/74)) |

## 🔊 Media and sensors

| | Area | State | Open |
|---|---|---|---|
| ✅ | Audio | ADSP `running`, APR, Bolero/SWR, WCD9385, dual CS35L41 (`0x42` Top / `0x40` Bottom `1 kHz` loopback isolated), ALSA `card 0 [X11]`, UCM2 `Mic1` (`ADC1`/`AMIC1` `10800.9` + `ADC2`/`AMIC3` `1206.7`), `TX_MACRO` `088=0x01`/`0d0=0x0c`/`0d4=0x0c`, `Headphones` `hw:0,1` drain OK (`7.3.8-g468bd714319e`, `2026-12-14`) | Physical USB-C analog headset plug-in untested ([issue #69](https://github.com/omnipha/linux-qualcomm-sm8350/issues/69), [#96](https://github.com/omnipha/linux-qualcomm-sm8350/issues/96)) |
| ✅ | Cameras | `camcc`, `pm8008i_l1..l7`, `cci0/1` (`i2c-4..7`), `camss` (`/dev/media0`, `video0..16`), `ov13b10 7-0036` 5 raw `4208×3120` `pgAA` frames captured (`7.3.8-g1b13d737dcde`, `2026-12-14`) | `leds-qcom-flash` `/sys/class/leds/` absent; `S5KHMX`/`S5K5E9`/`S5K3T2` deferred ([issue #71](https://github.com/omnipha/linux-qualcomm-sm8350/issues/71)) |
| ✅ | Sensors, fingerprint | SLPI `running`, `/dev/fastrpc-sdsp`, QRTR `svc=400`; `aw8695-haptics` `FF_RUMBLE` (`998000.i2c-ml` IRQ `711 -> 823`); `/dev/goodix_fp` (`irq=194`); `ir-spi` `rc0` `/dev/lirc0` (`ir-ctl` TX OK) (`7.3.8-g1b13d737dcde`, `2026-12-14`) | `hexagonrpcd` `0.3.2-2` + `iio-sensor-proxy` `3.7-3` on-device ([#101](https://github.com/omnipha/linux-qualcomm-sm8350/issues/101)): blocked on missing `/var/lib/venus/sensors/` blobs (`sns_reg_config` -> SLPI `SNS_REG_TASK` crash) & `trixie` `iio-sensor-proxy` lacking `libssc`; IMU/ALS streaming & physical feel/finger auth untested ([#70](https://github.com/omnipha/linux-qualcomm-sm8350/issues/70)) |
| ✅ | Battery, charger | `qcom-battmgr-{bat,usb,wls}` (`4.422 V`, `100%`, `fully-charged`), `ucsi-source-psy`, `pmk8350` VADC (`18` channels), `upower` (`7.3.8-g1b13d737dcde`, `2026-12-14`) | `time_to_full_avg` `-110` / `0x13` len `132`, `upower` temp scaling, Qi pad / `idt9412.bin` ([issue #63](https://github.com/omnipha/linux-qualcomm-sm8350/issues/63)) |

## 🔗 Evidence

[Full measurements](status-details.md) · [Flash & measure runbook](MEASURE.md) · [USB recovery](USB-RECOVERY.md) · [PR merge plan](MERGE-PLAN.md) · [Debian rootfs](ROOTFS.md) · [Bring-up plan](BRINGUP.md) · [First boot panel photo](images/first-boot-display-2026-12-13.jpg) · [Open issues](https://github.com/omnipha/linux-qualcomm-sm8350/issues)

Stock facts, measured 2026-12-13 after the unlock: Android 12, MIUI 13 `V13.0.8.0.SKBEUXM`, kernel `5.4.147-qgki`, A/B slots, active slot `_b`, display 1440×3200, bootloader unlocked (`fastboot getvar unlocked` = `yes`). Stock live device tree and 57 verified partition dumps are archived privately on the build host. Mainline `sm8350-xiaomi-venus.dts`, [`build-venus.sh`](../../build-venus.sh) (`--hybrid-dtb` via [`tools/venus_hybrid_dtb.py`](../../tools/venus_hybrid_dtb.py)), USB gadget console/SSH (`1d6b:0104`), automatic `600 s` fastboot return, UFS 3.1 / ICE / QSEECOM (`7.3.8-g5ce4b60a9b4e`), and persistent Debian 13 (`trixie`) rootfs on `userdata` with `deck`/`keel`/`rudder` (`7.3.8-g0f18caa5537d`) are verified on hardware. Issues: [#50](https://github.com/omnipha/linux-qualcomm-sm8350/issues/50) build, [#51](https://github.com/omnipha/linux-qualcomm-sm8350/issues/51) first boot, [#52](https://github.com/omnipha/linux-qualcomm-sm8350/issues/52) rootfs, [#53](https://github.com/omnipha/linux-qualcomm-sm8350/issues/53) bring-up plan ([#61](https://github.com/omnipha/linux-qualcomm-sm8350/issues/61)–[#74](https://github.com/omnipha/linux-qualcomm-sm8350/issues/74); [#61](https://github.com/omnipha/linux-qualcomm-sm8350/issues/61), [#62](https://github.com/omnipha/linux-qualcomm-sm8350/issues/62), [#63](https://github.com/omnipha/linux-qualcomm-sm8350/issues/63), [#64](https://github.com/omnipha/linux-qualcomm-sm8350/issues/64), [#65](https://github.com/omnipha/linux-qualcomm-sm8350/issues/65), [#66](https://github.com/omnipha/linux-qualcomm-sm8350/issues/66), [#67](https://github.com/omnipha/linux-qualcomm-sm8350/issues/67), [#68](https://github.com/omnipha/linux-qualcomm-sm8350/issues/68), [#70](https://github.com/omnipha/linux-qualcomm-sm8350/issues/70), [#71](https://github.com/omnipha/linux-qualcomm-sm8350/issues/71), [#74](https://github.com/omnipha/linux-qualcomm-sm8350/issues/74) verified), [#86](https://github.com/omnipha/linux-qualcomm-sm8350/issues/86) ADSP relocation (verified), [#93](https://github.com/omnipha/linux-qualcomm-sm8350/issues/93) flash & measure runbook, [#95](https://github.com/omnipha/linux-qualcomm-sm8350/issues/95) PR merge plan.
