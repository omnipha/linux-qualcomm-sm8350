<div align="center">

# 📱 Xiaomi Mi 11 · `venus`

![Model](https://img.shields.io/badge/model-M2011K2G-FF6900)
![SoC](https://img.shields.io/badge/SoC-Snapdragon%20888%20(SM8350)-325EA8)
![State](https://img.shields.io/badge/state-Linux%20booting-yellowgreen)
![Units](https://img.shields.io/badge/tested%20devices-1-lightgrey)

[⬅ Overview](../../README.md) · [Measurements](status-details.md) · [Build](BUILD.md) · [Rootfs](ROOTFS.md) · [Open issues](https://github.com/omnipha/linux-qualcomm-sm8350/issues?q=is%3Aissue+is%3Aopen+label%3Adevice%3Avenus)

</div>

✅ works · 🟡 partial · ⚪ untested · 🔴 not working

## 🧱 System

| | Function | Status | Open |
|---|---|---|---|
| ✅ | Linux boot | Debian 13 boots from internal storage | |
| ✅ | Desktop | `deck`, `keel` and `rudder` start; desktop visible | |
| ✅ | Internal storage | Persistent root filesystem; 1033 MiB/s read measured | |
| ✅ | Graphics: OpenGL | Adreno 660 / Freedreno accelerated rendering | |
| ✅ | Graphics: Vulkan | Turnip; `vkcube` rendered successfully | |
| ✅ | CPU and thermals | CPU frequency scaling and thermal zones active | |
| ✅ | Recovery | Automatic fastboot return tested | |
| 🟡 | Sensor software | Sensor readings work on the device | Rootfs changes [#117](https://github.com/omnipha/linux-qualcomm-sm8350/pull/117) not merged yet |

## 🖥️ Display and controls

| | Function | Status | Open |
|---|---|---|---|
| ✅ | Display | 1440 × 3200 AMOLED; 120 Hz scanout | |
| ✅ | Display brightness | Backlight can be adjusted | |
| ✅ | Touchscreen | Touch works in the desktop | |
| 🟡 | Screen blanking | Five-minute timeout persists; blanking tested with 15-second timeout | Five-minute end-to-end test and power-button wake unverified |
| ⚪ | Display refresh rates | 60 Hz and 90 Hz not tested | |
| ⚪ | Suspend and resume | Not tested | |
| 🟡 | Power button | Input device registered | Press and wake events not verified |
| 🟡 | Volume buttons | Input devices registered | Press events not verified |

## 📷 Cameras

| | Function | Status | Open |
|---|---|---|---|
| 🔴 | Main camera · 108 MP | Sensor not enabled | [#118](https://github.com/omnipha/linux-qualcomm-sm8350/issues/118) |
| 🟡 | Ultrawide · 13 MP | Five raw frames captured | Preview and photos: [#121](https://github.com/omnipha/linux-qualcomm-sm8350/issues/121) |
| 🔴 | Macro · 5 MP | Sensor not enabled | [#119](https://github.com/omnipha/linux-qualcomm-sm8350/issues/119) |
| 🔴 | Front camera · 20 MP | Sensor not enabled | [#120](https://github.com/omnipha/linux-qualcomm-sm8350/issues/120) |
| 🔴 | Camera flash / torch | Flash LED did not probe | [#122](https://github.com/omnipha/linux-qualcomm-sm8350/issues/122) |
| ⚪ | Autofocus and stabilisation | Not tested | |

## 🧭 Sensors and feedback

| | Function | Status | Open |
|---|---|---|---|
| ✅ | Accelerometer | Live acceleration samples | |
| ✅ | Orientation and tilt | Orientation and tilt reported | Automatic rotation: [#128](https://github.com/omnipha/linux-qualcomm-sm8350/issues/128) |
| ✅ | Gyroscope | Live rotation-rate samples | |
| ✅ | Ambient-light sensor | Live light readings, including 89 lux | Automatic brightness: [#128](https://github.com/omnipha/linux-qualcomm-sm8350/issues/128) |
| ✅ | Compass / magnetometer | Live readings and compass heading | |
| ✅ | Barometer | Live pressure reading, about 1011 hPa | |
| 🔴 | Proximity sensor | No proximity sensor exposed to applications | [#123](https://github.com/omnipha/linux-qualcomm-sm8350/issues/123) |
| 🟡 | Fingerprint reader | Reader and trusted execution device detected | Enrolment and unlock: [#124](https://github.com/omnipha/linux-qualcomm-sm8350/issues/124) |
| 🟡 | Vibration | Haptic command and interrupts work | Physical vibration not confirmed |
| 🟡 | Infrared remote | Transmit command accepted | Reception by an appliance not tested |

## 📡 Connectivity

| | Function | Status | Open |
|---|---|---|---|
| ✅ | Wi-Fi | Connected; SSH and data transfer work | |
| 🟡 | Bluetooth | Adapter, pairable mode, and discovery work | BR/EDR A2DP accessory pairing and playback: [#129](https://github.com/omnipha/linux-qualcomm-sm8350/issues/129) |
| 🟡 | Mobile modem | Modem and control interface start | SIM and network registration: [#72](https://github.com/omnipha/linux-qualcomm-sm8350/issues/72) |
| ⚪ | Mobile calls and data | Not tested | [#72](https://github.com/omnipha/linux-qualcomm-sm8350/issues/72) |
| 🟡 | GPS / GNSS | Location service starts | No satellite fix yet: [#73](https://github.com/omnipha/linux-qualcomm-sm8350/issues/73) |
| 🟡 | NFC | NFC controller responds | Reading a tag not tested |
| 🟡 | USB connection to computer | USB networking and SSH worked | Connection drops: [#126](https://github.com/omnipha/linux-qualcomm-sm8350/issues/126) |
| 🟡 | USB host / OTG | Host mode switches on | Accessory test: [#127](https://github.com/omnipha/linux-qualcomm-sm8350/issues/127) |
| 🟡 | USB speed | 480 Mbit/s measured | SuperSpeed: [#127](https://github.com/omnipha/linux-qualcomm-sm8350/issues/127) |
| ⚪ | USB-C video output | Not tested | |

## 🔊 Sound

| | Function | Status | Open |
|---|---|---|---|
| ✅ | Top speaker | Sound detected in acoustic loopback | |
| ✅ | Bottom speaker | Sound detected in acoustic loopback | |
| ✅ | Top microphone | Acoustic loopback captured | |
| ✅ | Bottom microphone | Acoustic loopback captured | |
| ⚪ | USB-C analogue headset | Playback path opened | Headset playback and microphone not tested |
| 🟡 | Bluetooth audio | PipeWire/WirePlumber and BlueZ Media1 active | UINPUT kernel boot, BR/EDR A2DP pairing, and playback: [#129](https://github.com/omnipha/linux-qualcomm-sm8350/issues/129) |

## 🔋 Power

| | Function | Status | Open |
|---|---|---|---|
| ✅ | Battery level | Charge percentage reported | |
| 🟡 | Battery temperature | Reading available | Scaling: [#125](https://github.com/omnipha/linux-qualcomm-sm8350/issues/125) |
| 🟡 | Charge-time estimate | No data returned | [#125](https://github.com/omnipha/linux-qualcomm-sm8350/issues/125) |
| 🟡 | USB-C charging | USB power detected | Charging behaviour not separately verified |
| ⚪ | Wireless charging | Not tested | |
