<div align="center">

# 📱 Xiaomi Mi 11 · `venus`

![Model](https://img.shields.io/badge/model-M2011K2G-FF6900)
![SoC](https://img.shields.io/badge/SoC-Snapdragon%20888%20(SM8350)-325EA8)
![State](https://img.shields.io/badge/state-first%20boot-yellowgreen)
![Units](https://img.shields.io/badge/measured%20on-1%20unit-lightgrey)

[⬅ Back to overview](../../README.md) · [🔬 Full measurements](status-details.md) · [🛠️ Build](BUILD.md) · [🔬 OnePlus 9 Pro status](../oneplus-lemonadep/STATUS.md)

</div>

✅ works · 🟡 partial · ⚪ not measured · 🔴 blocked

Measured on `M2011K2G` (`1` unit, `VMWARE006`), kernel `7.3.8-gd53cfe8a396f` (commit `d53cfe8a3`, `2026-12-13`). Results do not transfer to other units or models.

## 🧱 Core

| | Area | State | Open |
|---|---|---|---|
| ✅ | Boot, storage | Flashed `boot_b` + hybrid `vendor_boot_b`, UFS 6 LUNs (`sda1..sda34`) (`7.3.8-gd53cfe8a396f`, `2026-12-13`) | Persistent rootfs ([#52](https://github.com/omnipha/linux-qualcomm-sm8350/issues/52)) |
| ✅ | Fastboot return | `601.25 s` watchdog return to `18d1:d00d` via `nvmem-reboot-mode` (`7.3.8-gd53cfe8a396f`, `2026-12-13`) | TZ-owned WDT; panic reset untested |
| 🟡 | Thermal, cpufreq | 33 thermal zones registered; `cpufreq-cpu4/7` trip bind `-22` (`7.3.8-gd53cfe8a396f`, `2026-12-13`) | Cpufreq scaling & thermal burn ([#53](https://github.com/omnipha/linux-qualcomm-sm8350/issues/53)) |

## 🖥️ Display and input

| | Area | State | Open |
|---|---|---|---|
| 🟡 | Display | Early `simpledrm` `1440×3200` boot log & `/ #` prompt visible ([photo](images/first-boot-display-2026-12-13.jpg), `2026-12-13`) | Framebuffer rotated; native `msm` DRM untested ([#53](https://github.com/omnipha/linux-qualcomm-sm8350/issues/53)) |
| 🟡 | Keys | `pmic_pwrkey`, `pmic_resin`, `gpio-keys` registered (`7.3.8-gd53cfe8a396f`, `2026-12-13`) | Physical keypress events untested |
| ⚪ | Touch | Not measured | |
| ⚪ | GPU | Not measured | |

## 📡 Connectivity

| | Area | State | Open |
|---|---|---|---|
| ⚪ | Wi-Fi, Bluetooth | Not measured | |
| 🟡 | USB | USB 2.0 gadget `1d6b:0104` (`ttyGS0`, `rndis usb0`, key-only SSH, `sudo -n id`) at `t=8 s` (`2026-12-13`) | USB host/UCSI untested ([#53](https://github.com/omnipha/linux-qualcomm-sm8350/issues/53)) |
| ⚪ | Modem, GPS, NFC | Not measured | |

## 🔊 Media and sensors

| | Area | State | Open |
|---|---|---|---|
| ⚪ | Audio | Not measured | |
| ⚪ | Cameras | Not measured | |
| ⚪ | Sensors, fingerprint | Not measured | |
| ⚪ | Battery, charger | Not measured | |

## 🔗 Evidence

[Full measurements](status-details.md) · [First boot panel photo](images/first-boot-display-2026-12-13.jpg) · [Open issues](https://github.com/omnipha/linux-qualcomm-sm8350/issues)

Stock facts, measured 2026-12-13 after the unlock: Android 12, MIUI 13 `V13.0.8.0.SKBEUXM`, kernel `5.4.147-qgki`, A/B slots, active slot `_b`, display 1440×3200, bootloader unlocked (`fastboot getvar unlocked` = `yes`). Stock live device tree and 57 verified partition dumps are archived privately on the build host. Mainline `sm8350-xiaomi-venus.dts`, [`build-venus.sh`](../../build-venus.sh) (`--hybrid-dtb` via [`tools/venus_hybrid_dtb.py`](../../tools/venus_hybrid_dtb.py)), USB gadget console/SSH (`1d6b:0104`), and automatic `600 s` fastboot return are verified on hardware (`7.3.8-gd53cfe8a396f`). Issues: [#50](https://github.com/omnipha/linux-qualcomm-sm8350/issues/50) build, [#51](https://github.com/omnipha/linux-qualcomm-sm8350/issues/51) first boot, [#52](https://github.com/omnipha/linux-qualcomm-sm8350/issues/52) rootfs, [#53](https://github.com/omnipha/linux-qualcomm-sm8350/issues/53) bring-up order.
