<div align="center">

# 📱 OnePlus 9 Pro 5G · `lemonadep`

![Model](https://img.shields.io/badge/model-LE2123-EB001B)
![SoC](https://img.shields.io/badge/SoC-Snapdragon%20888%20(SM8350)-325EA8)
![State](https://img.shields.io/badge/state-mostly%20working-brightgreen)
![Units](https://img.shields.io/badge/measured%20on-1%20unit-lightgrey)

[⬅ Back to overview](../../README.md) · [🔬 Full measurements](status-details.md) · [🛠️ Build](BUILD.md) · [💿 Debian rootfs](ROOTFS.md)

</div>

✅ works · 🟡 partial · ⚪ not measured · 🔴 blocked

Measured on `LE2123` (1 unit), kernel `7.3.8-g699c33af851f` (`2026-12-11`) through `7.3.8-gb226179cb49c` (commit `b226179cb`, `2026-12-16`) and rescue kernel `7.3.8-gaf05b3059b69` (commit `af05b3059`, `2026-12-17`). Results do not transfer to other units or models.

## 🧱 Core

| | Area | State | Open |
|---|---|---|---|
| ✅ | Boot, storage | Slot `_b` (`boot_b` `ac04b3ad41be` `10346496` B, `vendor_boot_b` `4daeff60229a` `201326592` B for `7.3.8-g9329892aec1f` flashed & readback-verified; running rescue `7.3.8-gaf05b3059b69` until reboot), `lemonadep-kernel-update --verify` & `lemonadep_cmdline_gate.py` pass, UFS 6 LUNs (`9329892ae`, `2026-12-17`) | `qbootctl` lacks cmdline `slot_suffix` (resolved via `vbmeta.device` PARTUUID); reboot into `7.3.8-g9329892aec1f` pending |
| ✅ | Fastboot return | Automatic: panic (`8.1 s`), watchdog (`42.2 s`), broken boot (`15.1 s`, `699c33af851f`, `2026-12-11`) | Hardware watchdog not exposed (TZ-owned) |
| ✅ | Thermal, cpufreq | 35 zones, 3 policies; 180 s NEON burn peak `93.6 °C` (`cpu7-bottom`), `step_wise` `90 °C` cap `policy4`/`7` state `3`, `0` warnings (`7.3.8-g4a18492a8a8d`, `4a18492a8`, `2026-12-16`) | `pm8350c-thermal` stage-alarm only (`37.0 °C` default); EPSS caps 8-core Prime at `2688 MHz` & couples Gold HW floor to Prime |
| ✅ | Stability | `3.34 h` active soak (`21` cycles `0..20`, `3.87 h` uptime on `7.3.8-gb226179cb49c`, `b226179cb`, `2026-12-16`) + `4.5 h` earlier uptime (`411b3e933`); `0` resets, `devices_deferred` empty, `0` failed units, taint `0`, `0` softlockup/hung-task/WARNINGs | Stopped at `21/37` cycles (`3.34 h` of `6 h`) by owner order; [#37](https://github.com/omnipha/linux-qualcomm-sm8350/issues/37) historical 2026-12-12 reset cause unknown |
| ✅ | Persistent rootfs | Debian ext4 on `sda21`/`sda20`, `root=PARTLABEL=linux` cmdline verified, `deck`/`keel`/`rudder` (`7.3.8-g0f1db471d10a`, `0f1db471d`, `2026-12-14`) | |
| ⚪ | Suspend, wake, idle power | Not measured | [#168](https://github.com/omnipha/linux-qualcomm-sm8350/issues/168) |

## 🖥️ Display and input

| | Area | State | Open |
|---|---|---|---|
| ✅ | Display | 1080×2412 @ 120 Hz, `msm` DRM/DPU/DSI/vblank, MIPI DCS (`rddisbv` `16..4095`), `deck` `grim` capture (`a19083cba`); `0` `no encoder found for crtc`, `crtc-0/state` `0` `WARN_ON` (`7.3.8-g4a18492a8a8d`, `4a18492a8`, `2026-12-16`) | Compositor capture and panel state; no camera on the panel |
| 🟡 | Touch | Synaptics TCM `s3908`: fw `EE003022`, `1439x3215`, `7/7` selftest, `evdev`/`libinput`/`keel` `event2`, IRQ `158` clean (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#149](https://github.com/omnipha/linux-qualcomm-sm8350/issues/149) no physical finger input performed; no real touch coordinate trace |
| ✅ | GPU | Adreno 660, `freedreno` GLES 3.2 (`115.4 FPS`), devfreq `315–840 MHz` (`2181d8cd1`, `2026-12-11`) | |
| ✅ | Haptics | AW8697 `/dev/input/event5` (`2026-12-13`); `FF_RUMBLE` ioctl (`9fc283da1`, `2026-12-12`) | |
| 🟡 | Keys | `pmic_pwrkey` (`event0` `KEY_POWER`), `pmic_resin` (`event1` `KEY_VOLUMEUP`), `gpio-keys` (`event3` `KEY_VOLUMEDOWN`, PM8350 `gpio6` active-low/`15 ms`); `EVIOCGKEY` idle, `libinput`/`keel`/`logind`, IRQs `135`/`136`/`176` `0` spurious (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#150](https://github.com/omnipha/linux-qualcomm-sm8350/issues/150) no physical press of power, volume up or volume down was performed, so no live key-event trace exists |

## 📡 Connectivity

| | Area | State | Open |
|---|---|---|---|
| ✅ | Wi-Fi | WCN6855 5 GHz Wi-Fi 6 (`-67 dBm`, `576/1153 Mbps`), DHCP, `deck` `nl80211` (`7.3.8-gf967916dca32-dirty`, `411b3e933`, `2026-12-13`); concurrent `AP` vif (`ap0`) OK (`7.3.8-gb226179cb49c`, `b226179cb`, `2026-12-16`) | [#166](https://github.com/omnipha/linux-qualcomm-sm8350/issues/166) hotspot (`NF_NAT`/`NF_TABLES` off, `hostapd`/`dnsmasq` absent, no client peer) |
| ✅ | Bluetooth | `hci0` `UP RUNNING`, BT `5.2`, `wcnhpbtfw10.tlv`/`wcnhpnv10.bin` (`BTFM.HSP.1.0.0-00978-QCAHSPROMZ-2`), `19` A2DP endpoints, `61`-device scan (`7.3.8-g48437573b218`, `87c5ed1c1`, `2026-12-16`) | [#151](https://github.com/omnipha/linux-qualcomm-sm8350/issues/151) pairing, A2DP playback (no authorized peer) |
| 🟡 | USB | DWC3 `otg` (`xhci` `usb1` `480M` / `usb2` `10000M`, UDC `maximum_speed=super-speed`, `lemonadep` `rndis.usb0`+`acm.usb0`), QMP `pipe_clk` `125 MHz`, Type-C `port0` `usb3` PD `3.0`, role switch `device->host->device` completes, one DWC3 `not queued to ep3in` warning (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#152](https://github.com/omnipha/linux-qualcomm-sm8350/issues/152) no USB 3 SuperSpeed cable or SuperSpeed peer attached, so 5 Gbps link negotiation and throughput remain untested |
| 🟡 | Modem | MPSS `running`, `rmnet_ipa0` `UP`, `oem_stanvbk`/`oem_dycnvbk`+`modem_pr` staged, DMS `shutting-down`->`online`, NAS limited camp (`gsm-900-extended`, `-76 dBm`), UIM 2 slots `absent`, WDS `5` profiles/`disconnected` (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#153](https://github.com/omnipha/linux-qualcomm-sm8350/issues/153) no physical SIM card is inserted in either slot, so SIM registration, WDS data call and cellular data transfer remain untested; [#165](https://github.com/omnipha/linux-qualcomm-sm8350/issues/165) voice call, SMS |
| 🟡 | GPS | QMI LOC `standalone`, engine lock `none`, NMEA `all`, XTRA `xtra3Mgrbeji.bin` (`2026-11-29`, `168 h`, expired), `240 s` indoors: `1.000 Hz` `POSITION_REPORT_IND` (`IN_PROGRESS`), `0` SVs/C/N0/fix (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#154](https://github.com/omnipha/linux-qualcomm-sm8350/issues/154) no open-sky fix possible: unit is indoors and unattended |
| 🟡 | NFC | SN100T `nfc0` (`nxp-nci_i2c 8-0028`, `rfkill1` `soft=0 hard=0`, `protos=0xfe`), genetlink `GET_DEVICE`/`DEV_UP`/`START_POLL`/`GET_TARGET`/`STOP_POLL`/`DEV_DOWN` `0`, NCI `2.0` (`CORE_RESET`..`RF_DISCOVER`..`RF_DEACTIVATE` `status=0x00`), `5.0 s` poll `0` NTFs/targets, `10` IRQs (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#155](https://github.com/omnipha/linux-qualcomm-sm8350/issues/155) no physical NFC tag on the bench; tag detection and readback remain untested |

## 🔊 Media and sensors

| | Area | State | Open |
|---|---|---|---|
| 🟡 | Audio | ALSA `card 0`, dual TFA9874 `Speaker`/`Earpiece` UCM2 split + `DMIC1`/`3` loopback (`7.3.8-gb226179cb49c`, `b226179cb`, `2026-12-16`); WCD9385 `Headphones` `hw:0,1` & `Headset` `hw:0,2` `rc=0` with matching UCM2 (installed `b226179cb` UCM2 fails on rescue `tfa987x`), `fsa4480` `0x42` unattached & MBHC phantom jack-on (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#156](https://github.com/omnipha/linux-qualcomm-sm8350/issues/156) no USB-C analog headset on bench; `fsa4480` DT + `wcd938x` `typec_analog_mux` pending |
| ✅ | Rear main camera | Sony IMX789 48 MP: `4000x3008` and `2176x1224` raw capture at `30 fps`, autofocus sweep (`10b71d0a4`, `2026-12-12`) | OIS `LC898128` closed FW [#161](https://github.com/omnipha/linux-qualcomm-sm8350/issues/161) |
| ✅ | Rear ultrawide camera | Sony IMX766 50 MP: `4096x3072` raw capture at `30 fps`, autofocus sweep (`10b71d0a4`, `2026-12-12`) | |
| ✅ | Rear telephoto camera | OmniVision OV08A10 8 MP: `3264x2448` raw capture at `30 fps`, autofocus sweep (`10b71d0a4`, `2026-12-12`) | OIS `LC898124` closed FW [#161](https://github.com/omnipha/linux-qualcomm-sm8350/issues/161) |
| ✅ | Rear monochrome camera | GalaxyCore GC02M1B 2 MP: `1600x1200` raw capture (`10b71d0a4`, `2026-12-12`) | |
| ✅ | Front camera | Sony IMX471 16 MP: `1928x1088` raw capture (`10b71d0a4`, `2026-12-12`) | |
| ✅ | Photo capture (camera app stack) | `libcamera 0.8.0` (`simple` + `FD660` `SoftwareIsp` via `system_heap`), PipeWire `libspa-0.2-libcamera` (`5` cameras), GStreamer `libcamerasrc` -> JPEG (`imx471` `1920x1080`, `imx789` `2176x1224`) (`7.3.8-gb226179cb49c`, `b226179cb`, `2026-12-16`) | Uncalibrated `softisp` AWB/tuning; `imx471` missing V4L2 crop selection ioctl (`WARN` only) |
| 🔴 | Camera OIS | `LC898128` (`IMX789`, `cci0_i2c1`) & `LC898124` (`OV08A10`, `cci1_i2c1`, GPIO `178`) power/CCI/SLPI constraints documented (`7.3.8-gb226179cb49c`, `b226179cb`, `2026-12-16`) | Closed DSP FW + CamX/SLPI OIS servo; not implementable in mainline [#161](https://github.com/omnipha/linux-qualcomm-sm8350/issues/161) |
| ✅ | Flash, torch | PM8350C `0xee00` (`white:flash-0`/`1`), `lemonadep-torch`, `500 mA`/ch regmap, USB `+656 mA`, IMX789 `+6.4 DN` (`7.3.8-g48437573b218`, `48437573b`, `2026-12-16`) | Flash strobe & `v4l2-flash` sensor link untested |
| 🟡 | Sensors | SLPI `running`, `81-lemonadep-iio-sensor-proxy.rules`, `ssccli` `icm4x6xx` accel (`|a|=9.83 m/s²`, `X=-0.35 Y=9.53 Z=2.37`), `tcs3701` (`1.47..2.49 Lux`), `stk33502` (`FAR`, `raw_adc=41`, `status=3`), `rotv` compass (`176.0°->112.8°`, `status=1`) + `icm4x6xx` gyro (`0.0065,-0.0019,-0.0019 rad/s`); `iio-sensor-proxy` `HasAccelerometer`/`HasAmbientLight`/`HasProximity` (`ProximityNear=false`, `ClaimProximity`/`ReleaseProximity` clean)/`HasCompass` (`bottom-up`/`vertical`), `mmc56x3x` mag `COM`/`HW` selftest pass (`test_passed=1`) but stream `0.000000 μT` (`status=3`) pending SMEM `soft-mag-parameter` kernel boot (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#163](https://github.com/omnipha/linux-qualcomm-sm8350/issues/163) no physical movement on the bench, so dynamic traces and axis signs under movement remain untested (zero firmware `placement` / identity fallback); [#164](https://github.com/omnipha/linux-qualcomm-sm8350/issues/164) no person on the bench to cover the sensor, so `FAR`/`NEAR` transitions remain untested; [#171](https://github.com/omnipha/linux-qualcomm-sm8350/issues/171) `oplus_sensor_devinfo.c` SMEM `130` `soft-mag-parameter` fix pending kernel build/flash |
| 🟡 | Fingerprint | `/dev/goodix_fp`, `/dev/tee0`/`teepriv0` (`impl_id=5`), `goodixfp` TA (`chip_type=0x9` `224x192` `rev=0x1231`), `sensor_capture_img` + `PT cmd=17` empty baseline (`86,016` B, HBM `mean=333.04` `stddev=23.67` `287..502`), `sensor_sleep`, `event4` (`KEY_CAMERA`), `rddisbv` `160->3839->160`; `fprintd`/`libfprint` (`goodixmoc` only, no G3S) absent (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#158](https://github.com/omnipha/linux-qualcomm-sm8350/issues/158) no human finger on bench; physical enrollment, match, and rejection remain untested |
| 🟡 | Hall sensors | IST8801 `hall-up` `8-0019` (`168`, `scale=0.001000`) / `hall-down` `8-0018` (`438..439`, `scale=0.001000`), rising & falling threshold windows fire hardware IRQs & IIO events `0x0000000500000000` (active rescue DTB has `gpio50`/`gpio51` swapped between `0x19` and `0x18`, fixed in DTS/hybrid-DTB pending DTB boot; `[-2000,2000]` restored) (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#159](https://github.com/omnipha/linux-qualcomm-sm8350/issues/159) no physical slider movement on bench, so readings for the three physical positions remain untested; swapped DT IRQ fix pending DTB boot |
| ✅ | Battery, charger | `bq28z610-0` (`100%`, `8.714 V` on `b226179cb`, `2026-12-16`; re-measured `Discharging`, `53%`, `7.652 V`, `-269 mA`, `31.7 °C`), `qcom-battmgr-usb` (`online=0`), `qcom-battmgr-wls` (`online=0`, `0` V / `0` mA across 5 reads), `ucsi-source-psy` (`online=0`), UPower `DisplayDevice` `53%` (`7.3.8-gaf05b3059b69`, `af05b3059`, `2026-12-17`) | [#160](https://github.com/omnipha/linux-qualcomm-sm8350/issues/160) no Qi pad on bench, so live wireless charging remains untested; `qcom-battmgr-wls` has no bound receiver (`980000.i2c` / `oplus,p9415@3b` unbound, no mainline driver) |

## 🔗 Evidence

[Full measurements](status-details.md) · [Build](BUILD.md) · [Debian rootfs](ROOTFS.md) · [Open issues](https://github.com/omnipha/linux-qualcomm-sm8350/issues)

Firmware comes from the device's own partitions and the Linux firmware archive. Not an installer: flashing can brick the phone or erase data.
